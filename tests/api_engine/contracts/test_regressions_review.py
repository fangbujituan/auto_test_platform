"""Independent regression review: fake requests and explicit deterministic clocks."""
from copy import deepcopy
import json
from urllib.parse import urlsplit

import pytest

from app.engine.api_engine import ApiEngine
from app.engine.api_engine.assertions import AssertionRegistry, BaseAssertion
from app.engine.api_engine.context import ExecutionContext
from app.engine.api_engine.extractors import BaseExtractor, ExtractorRegistry
from app.engine.api_engine.results import AssertionOutcome, ExtractOutcome, RequestRecord, ResponseRecord, aggregate
from app.engine.api_engine.runtime import RunControl


class ReviewTransport:
    def __init__(self, responses=None):
        self.responses = responses or [(200, {})]
        self.sent = []

    def send(self, request):
        self.sent.append(deepcopy(request))
        status, body = self.responses[min(len(self.sent) - 1, len(self.responses) - 1)]
        return (RequestRecord(request.method, request.url, request.headers, request.params, request.body, request.body_type),
                ResponseRecord(status, "response", {}, body, json.dumps(body), 0, "utf-8", 0), None, None)

    def close(self):
        pass


class ReviewClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class MissingCapabilityAssertion(BaseAssertion):
    type_name = "review_missing_capability"
    required_capabilities = ("review_unavailable_storage",)

    def check(self, response, config, ctx):
        return AssertionOutcome(self.type_name, "missing capability", True, "should not run")


class MalformedOutcomeAssertion(BaseAssertion):
    type_name = "review_malformed_assertion"

    def check(self, response, config, ctx):
        if config["case"] == "raw":
            return True
        return AssertionOutcome(self.type_name, "malformed boolean", "false", "invalid outcome")


class MalformedOutcomeExtractor(BaseExtractor):
    type_name = "review_malformed_extractor"

    def extract(self, response, name, expression, default):
        if expression == "raw":
            return {}
        return ExtractOutcome(name, self.type_name, expression, "must-not-propagate", "false")


class CancelDuringFinalReport:
    required = True
    bounded_host = True

    def on_collection_finished(self, result, ctx):
        # Deterministic ordering: cancellation is accepted while the mandatory
        # final report has not acknowledged completion yet.
        ctx.control.cancel()


class AdvanceClockAfterAttempt:
    required = True
    bounded_host = True

    def on_event(self, event, ctx):
        if event.get("type") == "attempt_finished":
            ctx.control.clock.advance(11 if event["step_id"].startswith("cleanup_") else 0.01)


class RejectAttemptStartReport:
    required = True
    bounded_host = True

    def on_event(self, event, ctx):
        if event.get("type") == "attempt_started":
            raise RuntimeError("attempt start persistence failed")


def request(step_id="main", **changes):
    return {"step_id": step_id, "method": "GET", "url": "https://unit.invalid/read",
            "assertions": [{"type": "status_code", "config": {"expected": 200}}], **changes}


def run(requests, *, transport=None, **options):
    transport = transport or ReviewTransport()
    return ApiEngine(http_client=transport, default_reporters=[]).run({"requests": requests, **options}), transport


def test_cleanup_declared_budget_prevents_additional_cleanup_request():
    clock = ReviewClock()
    control = RunControl(timeout=60, clock=clock, sleep=clock.advance)
    transport = ReviewTransport()
    # Give process startup a realistic wall budget; the explicit clock jump,
    # rather than scheduler speed, crosses the declared cleanup limit.
    payload = {"limits": {"timeout": 60, "cleanup_timeout": 10}, "requests": [
        request(),
        request("cleanup_one", role="cleanup", assertions=[], action_statuses=[200]),
        request("cleanup_two", role="cleanup", assertions=[], action_statuses=[200]),
    ]}
    result = ApiEngine(http_client=transport, default_reporters=[]).run(payload, control=control,
        reporters=[AdvanceClockAfterAttempt()])
    assert [item.step_id for item in transport.sent] == ["main", "cleanup_one"]
    assert result.gate == "blocked"


@pytest.mark.parametrize("changes", [
    {"role": "cleanup", "cleanup_on_cancel": "false", "action_statuses": [200]},
    {"retry": {"statuses": "503"}},
    {"verify_tls": "false"},
    {"allow_redirects": "false"},
])
def test_invalid_control_types_are_rejected_before_requests(changes):
    transport = ReviewTransport()
    engine = ApiEngine(http_client=transport, default_reporters=[])
    preview = engine.preview({"requests": [request(), request("second", **changes)]})
    assert not preview["valid"], preview
    assert not transport.sent


def test_missing_declared_plugin_capability_is_rejected_before_http(monkeypatch):
    monkeypatch.setattr(AssertionRegistry, "_registry", dict(AssertionRegistry._registry))
    AssertionRegistry.register(MissingCapabilityAssertion())
    preview = ApiEngine(default_reporters=[]).preview({"requests": [request(assertions=[
        {"type": MissingCapabilityAssertion.type_name, "config": {}},
    ])]}, context=ExecutionContext())
    assert not preview["valid"], preview


def test_evidence_budget_failure_cannot_claim_complete_report():
    result, transport = run([request()], limits={"max_evidence_bytes": 1})
    assert not transport.sent
    assert result.gate == "blocked"
    assert result.report_status == "failed"


def test_nonterminal_run_cannot_publish_passed_gate():
    result, _ = run([request()])
    assert result.gate == "passed"
    result.lifecycle = "running"
    aggregate(result)
    assert result.gate == "blocked"


def test_untriggered_conditional_cleanup_does_not_invalidate_success():
    result, transport = run([request(), request("failure_cleanup", role="cleanup", assertions=[],
        action_statuses=[200], cleanup_when="failure")])
    assert len(transport.sent) == 1
    assert result.steps[1].reason == "cleanup_condition_not_met"
    assert result.gate == "passed"


def test_instance_ids_remain_unique_when_declared_ids_contain_separators():
    payload = {"requests": [request("a/b"), request("a")],
               "data_rows": [{"id": "c", "values": {}}, {"id": "b/c", "values": {}}]}
    engine = ApiEngine(http_client=ReviewTransport(), default_reporters=[])
    # Rejecting unsafe identifier syntax is also a valid explicit contract.
    if not engine.preview(payload)["valid"]:
        return
    result = engine.run(payload)
    assert len({step.instance_id for step in result.steps}) == result.total


def test_explicit_target_base_urls_are_not_silently_ignored_for_absolute_input():
    payload = {"requests": [request()], "targets": [
        {"id": "base", "base_url": "https://base.unit.invalid"},
        {"id": "candidate", "base_url": "https://candidate.unit.invalid"},
    ]}
    transport = ReviewTransport()
    engine = ApiEngine(http_client=transport, default_reporters=[])
    # The engine may reject an ambiguous absolute URL, but must not silently
    # label two calls to the original origin as different configured targets.
    if not engine.preview(payload)["valid"]:
        return
    engine.run(payload)
    assert [urlsplit(item.url).hostname for item in transport.sent] == ["base.unit.invalid", "candidate.unit.invalid"]


def test_exhausted_status_retries_are_not_reported_as_recovered():
    transport = ReviewTransport([(503, {}), (503, {})])
    result, _ = run([request(retry={"max_attempts": 2, "statuses": [503], "authorized": True,
                                   "idempotent": True, "idempotency_key": "review-stable-key"})], transport=transport)
    assert len(transport.sent) == 2 and result.steps[0].status == "failed"
    assert not result.steps[0].recovered


def test_cancel_during_required_final_report_is_not_overwritten_by_completion():
    transport = ReviewTransport()
    result = ApiEngine(http_client=transport, default_reporters=[]).run(
        {"requests": [request()]}, reporters=[CancelDuringFinalReport()])
    assert len(transport.sent) == 1 and result.steps[0].status == "passed"
    assert result.lifecycle == "cancelled"
    assert result.gate == "blocked"


def test_failed_attempt_start_report_does_not_leave_a_running_attempt():
    transport = ReviewTransport()
    result = ApiEngine(http_client=transport, default_reporters=[]).run(
        {"requests": [request()]}, reporters=[RejectAttemptStartReport()])
    assert not transport.sent and result.report_status == "failed"
    assert result.gate == "blocked"
    assert all(attempt["status"] != "started" for step in result.steps for attempt in step.attempts)


def test_target_override_authorization_is_checked_before_first_request():
    payload = {"requests": [request()], "targets": [
        {"id": "base", "base_url": "https://base.unit.invalid"},
        {"id": "candidate", "base_url": "https://forbidden.unit.invalid"},
    ]}
    context = ExecutionContext(policy={"allowed_origins": ["https://unit.invalid", "https://base.unit.invalid"]})
    engine = ApiEngine(http_client=ReviewTransport(), default_reporters=[])
    preview = engine.preview(payload, context=context)
    assert not preview["valid"], "Target origin overrides must be applied during preflight too"


def test_local_response_name_cannot_overwrite_cross_target_reference():
    transport = ReviewTransport([(200, {"value": 1}), (200, {"value": 1}),
                                 (200, {"value": 2}), (200, {"value": 2})])
    engine = ApiEngine(http_client=transport, default_reporters=[])
    payload = {"targets": [{"id": "base"}, {"id": "candidate"}], "requests": [
        request("first", response_name="base:reference"),
        request("second", response_name="reference", assertions=[
            {"type": "status_code", "config": {"expected": 200}},
            {"type": "response_compare", "config": {"target_id": "base", "response_id": "reference"}},
        ]),
    ]}
    # A preflight ban on ambiguous names is valid; accepting them requires
    # collision-free separation between current and target-qualified responses.
    if not engine.preview(payload)["valid"]:
        return
    result = engine.run(payload)
    assert result.steps[-1].status == "failed"
    assert result.gate == "failed"


@pytest.mark.parametrize("kind,case", [("assertion", "raw"), ("assertion", "typed"), ("extractor", "raw"), ("extractor", "typed")])
def test_malformed_plugin_outcomes_cannot_pass_or_break_result_serialization(monkeypatch, kind, case):
    if kind == "assertion":
        monkeypatch.setattr(AssertionRegistry, "_registry", dict(AssertionRegistry._registry))
        AssertionRegistry.register(MalformedOutcomeAssertion())
        spec = request(assertions=[{"type": MalformedOutcomeAssertion.type_name, "config": {"case": case}}])
    else:
        monkeypatch.setattr(ExtractorRegistry, "_registry", dict(ExtractorRegistry._registry))
        ExtractorRegistry.register(MalformedOutcomeExtractor())
        spec = request(extracts=[{"name": "value", "type": MalformedOutcomeExtractor.type_name, "expression": case}])
    result, transport = run([spec])
    assert len(transport.sent) == 1
    assert result.steps[0].status == "error" and result.gate == "blocked"
    json.dumps(result.to_dict(), allow_nan=False)
