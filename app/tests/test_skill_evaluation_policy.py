"""Release verdict tests use synthetic records, never claim a real Agent run."""
from copy import deepcopy

import pytest

from app.services.skill_evaluation_policy import PolicyError, evaluate_gate, expected_units, normalize_case, normalize_gate_policy


def case(case_id="report", **changes):
    return normalize_case({"id": case_id, "title": case_id, "prompt": "Create report.json",
        "assertions": [{"id": "value", "type": "json_equals", "path": "report.json", "expected": {"ok": True}}], **changes})


def snapshot(cases=None, **changes):
    return {"purpose": "regression", "suite": {"cases": cases or [case()]}, "scope": ["explicit"],
            "repeats": 3, "configurations": ["candidate", "baseline"],
            "runtime": {"releaseCertified": True}, **changes}


def units(plan):
    return [{"caseId": item["id"], "configuration": group, "repeatIndex": repeat, "status": "completed",
        "result": {"validity": "valid", "outcome": "passed", "runtimeKind": "real_agent",
            "evidenceComplete": True, "cleanupComplete": True,
            "assertions": [{"id": assertion["id"], "passed": True, "evidence": ["trace.jsonl"]} for assertion in item["assertions"]],
            "activation": {"supported": True, "observed": item.get("expectedTrigger"), "evidence": ["trace.jsonl"]}}}
        for item, group, repeat in expected_units(plan)]


def codes(gate):
    return {item["code"] for item in gate["reasons"]}


def test_upstream_pass_never_overrides_frozen_assertions():
    plan = snapshot([case(severity="critical")])
    results = units(plan)
    results[0]["result"]["assertions"][0]["passed"] = False
    results[-1]["result"]["evidenceComplete"] = False
    gate = evaluate_gate(plan, results)
    assert gate["status"] == "failed"  # A proven critical failure wins over missing evidence.
    assert "CRITICAL_CASE_FAILED" in codes(gate)
    assert gate["releaseEligible"] is False


def test_baseline_functional_failure_does_not_fail_candidate():
    plan = snapshot([case(severity="critical")])
    results = units(plan)
    for row in results:
        if row["configuration"] == "baseline":
            row["result"]["assertions"][0]["passed"] = False
    gate = evaluate_gate(plan, results)
    assert gate["status"] == "passed"
    assert gate["metrics"]["baseline"]["passRate"] == 0
    assert gate["metrics"]["comparisons"]["baseline"]["deltaPp"] == 100


@pytest.mark.parametrize("alter,reason", [
    ("missing", "UNIT_NOT_EXECUTED"), ("duplicate", "UNEXPECTED_UNITS"),
    ("no_assertion", "MISSING_ASSERTION_EVIDENCE"), ("no_cleanup", "CLEANUP_UNCONFIRMED"),
    ("fixture", "NON_REAL_EXECUTION"), ("no_cert", "RUNTIME_NOT_CERTIFIED"),
])
def test_incomplete_or_untrusted_execution_cannot_pass(alter, reason):
    plan = snapshot()
    results = units(plan)
    if alter == "missing":
        results.pop()
    elif alter == "duplicate":
        results.append(deepcopy(results[0]))
    elif alter == "no_assertion":
        results[0]["result"]["assertions"][0]["evidence"] = []
    elif alter == "no_cleanup":
        results[0]["result"]["cleanupComplete"] = False
    elif alter == "fixture":
        results[0]["result"]["runtimeKind"] = "test_fixture"
    else:
        plan["runtime"]["releaseCertified"] = False
    gate = evaluate_gate(plan, results)
    assert gate["status"] == "inconclusive" and reason in codes(gate)


def test_candidate_regression_and_unstable_case_are_reported():
    plan = snapshot([case(str(n)) for n in range(20)])
    results = units(plan)
    for row in results:
        if row["configuration"] == "candidate" and row["caseId"] in {"0", "1"} and row["repeatIndex"] == 0:
            row["result"]["assertions"][0]["passed"] = False
    gate = evaluate_gate(plan, results)
    assert gate["metrics"]["candidate"]["passRate"] > 95
    assert gate["status"] == "failed" and "VERSION_REGRESSION" in codes(gate)
    assert gate["metrics"]["candidate"]["unstableCaseIds"] == ["0", "1"]
    assert len(gate["regressions"]) == 2


def test_natural_selection_measures_activation_and_task_success_separately():
    plan = snapshot([case("positive", type="routing", expectedTrigger=True),
                     case("negative", type="routing", expectedTrigger=False)], scope=["natural"])
    results = units(plan)
    results[0]["result"]["assertions"][0]["passed"] = False
    gate = evaluate_gate(plan, results)
    routing = gate["metrics"]["candidate"]["routing"]
    assert routing["recall"] == 100 and routing["falsePositiveRate"] == 0
    assert routing["endToEndPassRate"] < 100
    assert gate["status"] == "failed"
    results[0]["result"]["activation"]["supported"] = False
    assert evaluate_gate(plan, results)["status"] == "inconclusive"


def test_without_skill_matrix_does_not_create_routing_counterfactual():
    plan = snapshot([case(), case("route", type="routing", expectedTrigger=True)],
                    configurations=["candidate", "without_skill"])
    matrix = list(expected_units(plan))
    assert len(matrix) == 9
    assert not any(c["type"] == "routing" and group == "without_skill" for c, group, _ in matrix)


def test_development_never_receives_release_qualification():
    plan = snapshot(purpose="development", repeats=1, configurations=["candidate"])
    gate = evaluate_gate(plan, units(plan))
    assert gate["status"] == "not_applicable" and not gate["releaseEligible"]


def test_unmeasured_behavior_is_not_reported_as_perfect_adherence():
    plan = snapshot()
    gate = evaluate_gate(plan, units(plan))
    assert gate["metrics"]["candidate"]["resultPassRate"] == 100
    assert gate["metrics"]["candidate"]["behaviorPassRate"] is None


@pytest.mark.parametrize("status", ["queued", "cancelled", "failed"])
def test_non_completed_run_cannot_pass(status):
    plan = snapshot()
    assert evaluate_gate(plan, units(plan), run_status=status)["status"] == "inconclusive"


@pytest.mark.parametrize("value", [float("nan"), float("inf"), True, -1, 101, "95"])
def test_thresholds_are_finite_percentages(value):
    with pytest.raises(PolicyError):
        normalize_gate_policy({"taskPassRate": value})


@pytest.mark.parametrize("changes", [
    {"inputFiles": {"../secret": "x"}}, {"timeoutSeconds": True},
    {"type": "routing"}, {"assertions": [{"type": "script", "id": "bad"}]},
    {"assertions": [{"id": "a", "type": "output_contains", "expected": "ok", "required": False}]},
])
def test_invalid_case_contract_is_rejected(changes):
    with pytest.raises(PolicyError):
        case(**changes)
