"""Checks integrated through the public engine with a non-network transport."""
import json

import pytest

from app.engine.api_engine import ApiEngine
from app.engine.api_engine.exceptions import InvalidRequestSpecError
from app.engine.api_engine.loaders.inline_request_loader import InlineRequestLoader
from app.engine.api_engine.checks import validate_assertion, validate_extractor
from app.engine.api_engine.results import RequestRecord, ResponseRecord


class DataTransport:
    def __init__(self, bodies):
        self.bodies = list(bodies)
        self.sent = []
        self.closed = False

    def send(self, request):
        body = self.bodies[len(self.sent)]
        self.sent.append(request)
        return (
            RequestRecord(request.method, request.url, request.headers, request.params, request.body, request.body_type),
            ResponseRecord(200, "OK", {}, body, json.dumps(body), 0, "utf-8", 0), None, None,
        )

    def close(self):
        self.closed = True


def request(step_id, **changes):
    return {"step_id": step_id, "method": "GET", "url": "https://unit.invalid/read",
            "assertions": [{"type": "status_code", "config": {"expected": 200}}], **changes}


@pytest.mark.parametrize("invalid_rule", [
    {"type": "json_path", "config": {"path": "$.value", "op": "regex", "value": "["}},
    {"type": "json_schema", "config": {"schema": {"type": "unknown_type"}}},
    {"type": "response_compare", "config": {"response_id": "future"}},
])
def test_invalid_later_rule_rejects_entire_collection_before_first_send(invalid_rule):
    transport = DataTransport([{}, {}])
    engine = ApiEngine(http_client=transport, default_reporters=[])
    payload = {"requests": [request("first"), request("second", assertions=[invalid_rule])]}
    preview = engine.preview(payload)
    assert not preview["valid"] and "requests[1].assertions[0]" in preview["errors"][0]["field_path"]
    with pytest.raises(InvalidRequestSpecError):
        engine.run(payload)
    assert transport.sent == []


def test_null_extraction_and_optional_null_default_commit_without_stale_values():
    transport = DataTransport([{"present": None}, {}])
    engine = ApiEngine(http_client=transport, default_reporters=[])
    payload = {"initial_variables": {"missing": "old"}, "requests": [
        request("first", extracts=[
            {"name": "present", "type": "json_path", "expression": "$.present"},
            {"name": "missing", "type": "json_path", "expression": "$.missing", "required": False, "default": None},
        ], assertions=[{"type": "json_path", "config": {"path": "$.present", "value": "{{present}}"}}]),
        request("second", body={"actual_null": "{{present}}", "default_null": "{{missing}}"}),
    ]}
    result = engine.run(payload)
    assert result.gate == "passed"
    assert result.steps[0].extracts[0].succeeded
    assert not result.steps[0].extracts[1].succeeded
    assert transport.sent[1].body == {"actual_null": None, "default_null": None}
    assert transport.closed


def test_all_mismatches_are_collected_and_typed_error_remains_distinct():
    transport = DataTransport([{"flag": True}])
    engine = ApiEngine(http_client=transport, default_reporters=[])
    result = engine.run({"requests": [request("first", assertions=[
        {"type": "json_path", "config": {"path": "$.flag", "value": 1}},
        {"type": "json_subset", "config": {"expected": {"absent": None}}},
    ])]})
    assert result.gate == "failed" and result.steps[0].status == "failed"
    assert len(result.steps[0].assertions) == 2
    assert all(not check.passed and check.error is None for check in result.steps[0].assertions)


def test_runtime_plugin_config_error_does_not_hide_other_checks():
    transport = DataTransport([{"pattern": "["}, {"value": "abc"}])
    engine = ApiEngine(http_client=transport, default_reporters=[])
    result = engine.run({"requests": [
        request("first", extracts=[{"name": "pattern", "type": "json_path", "expression": "$.pattern"}]),
        request("second", assertions=[
            {"type": "json_path", "config": {"path": "$.value", "op": "regex", "value": "{{pattern}}"}},
            {"type": "status_code", "config": {"expected": 200}},
        ]),
    ]})
    assert result.gate == "blocked" and result.steps[1].status == "error"
    checks = result.steps[1].assertions
    assert len(checks) == 2 and checks[0].error and checks[1].passed


def test_cross_response_schema_and_diff_share_public_execution_pipeline():
    transport = DataTransport([{"value": 1}, {"id": 1}])
    engine = ApiEngine(http_client=transport, default_reporters=[])
    result = engine.run({"requests": [request("first"), request("second", assertions=[
        {"type": "response_compare", "config": {"response_id": "first", "path": "$.id", "other_path": "$.value"}},
        {"type": "json_schema", "config": {"schema": {"type": "object", "required": ["id"], "properties": {"id": {"type": "integer"}}}}},
        {"type": "diff", "config": {"expected": {"id": 1}}},
    ])]})
    assert result.gate == "passed" and len(transport.sent) == 2
    assert len(result.steps[1].assertions) == 3


@pytest.mark.parametrize("rules", [
    {"assertions": [{"type": "status_code", "version": "2.0", "config": {"expected": 200}}]},
    {"extracts": [{"name": "value", "type": "json_path", "version": "2.0", "expression": "$.value"}]},
])
def test_requested_incompatible_plugin_version_rejects_before_any_http(rules):
    transport = DataTransport([{}, {}])
    engine = ApiEngine(http_client=transport, default_reporters=[])
    payload = {"requests": [request("first"), request("second", **rules)]}
    preview = engine.preview(payload)
    assert not preview["valid"]
    assert "版本不兼容" in preview["errors"][0]["message"]
    with pytest.raises(InvalidRequestSpecError):
        engine.run(payload)
    assert transport.sent == []


def test_legacy_inline_adapters_preserve_requested_plugin_version():
    assertion = InlineRequestLoader._build_assertion({"type": "status_code", "config": {"expected": 200}, "version": "2.0"})
    extractor = InlineRequestLoader._build_extract({"name": "v", "type": "json_path", "expression": "$", "version": "2.0"})
    assert assertion.version == extractor.version == "2.0"
    with pytest.raises(ValueError, match="版本不兼容"):
        validate_assertion(assertion)
    with pytest.raises(ValueError, match="版本不兼容"):
        validate_extractor(extractor)
