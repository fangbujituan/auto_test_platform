"""Offline queue/lease/evidence integration. Injected executors are test fixtures."""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json
from pathlib import Path

import pytest

from app.models.base import db
from app.models.skill_evaluation import SkillEvaluationPlan, SkillEvaluationRun, SkillExecutionUnit, SkillReleaseQualification, utcnow
from app.services.skill_evaluation_evidence import canonical_digest, file_manifest, verify_run_evidence
from app.services.skill_evaluation_worker import claim_next, recover_expired, run_claimed, run_next, WorkerCancelled
from app.tests.test_skill_evaluation_api import app, client, plan_data, req, runtime_ready


def queued_run(app, client, monkeypatch, *, repeats=1, budget=None, key="worker-run-001"):
    runtime_ready(monkeypatch)
    data = {**plan_data(app, client), "repeats": repeats}
    if budget:
        data["budget"] = budget
    response = req(app, client, "post", "/plans", data)
    assert response.status_code == 201, response.get_json()
    plan = response.get_json()["data"]
    response = req(app, client, "post", f"/plans/{plan['id']}/runs", {}, key=key)
    assert response.status_code == 202, response.get_json()
    return response.get_json()["data"]["id"]


def fixture_result(case, output, *, passed=True, tokens=9):
    # Tests exercise archival/queue mechanics, not Codex or model correctness.
    output = Path(output)
    (output / "trace.jsonl").write_text('{"fixture":true}\n{"fixture":"completed"}\n')
    (output / "verification.json").write_text(json.dumps({"passed": passed}))
    return {"validity": "valid", "outcome": "passed" if passed else "failed",
        "runtimeKind": "test_fixture", "evidenceComplete": True, "cleanupComplete": True,
        "assertions": [{"id": a["id"], "passed": passed, "evidence": ["trace.jsonl#L2"]} for a in case["assertions"]],
        "evidence": [file_manifest(path, output) for path in sorted(output.iterdir())],
        "usage": {"durationMs": 3, "tokens": tokens, "cost": None, "turns": 1, "toolCalls": 1}}


def execute_fixture(profile, case, packages, output, pulse):
    pulse()
    return fixture_result(case, output)


def test_worker_archives_real_files_and_never_certifies_test_fixture(app, client, monkeypatch):
    run_id = queued_run(app, client, monkeypatch)
    assert run_next(app, execute_fixture)
    with app.app_context():
        run = db.session.get(SkillEvaluationRun, run_id)
        assert run.status == "completed", run.error_message
        assert run.gate["status"] == "not_applicable"
        assert run.report["usage"]["tokens"] == 9 and run.report["usage"]["cost"] is None
        assert run.report["evidenceComplete"] is True
        assert verify_run_evidence(app.config, run)["complete"]
        unit = SkillExecutionUnit.query.filter_by(run_id=run_id).one()
        assert unit.result["assertions"][0]["evidence"] == [f"units/{unit.id}/attempt-1/trace.jsonl#L2"]
        assert SkillReleaseQualification.query.count() == 0
    assert not run_next(app, execute_fixture)


@pytest.mark.parametrize("mutation,reason", [("file", "EVIDENCE_INTEGRITY_FAILED"),
    ("result", "RESULT_TAMPERED"), ("result_and_digest", "ARCHIVED_REPORT_MISMATCH"),
    ("line", "INVALID_EVIDENCE_REFERENCE"), ("unarchived", "INVALID_EVIDENCE_REFERENCE"),
    ("snapshot", "SNAPSHOT_MISMATCH")])
def test_archived_evidence_detects_tampering(app, client, monkeypatch, mutation, reason):
    run_id = queued_run(app, client, monkeypatch)
    run_next(app, execute_fixture)
    with app.app_context():
        run = db.session.get(SkillEvaluationRun, run_id)
        unit = SkillExecutionUnit.query.filter_by(run_id=run_id).one()
        if mutation == "file":
            path = Path(app.config["SKILL_EVALUATION_RESULTS_DIR"]) / str(run_id) / unit.result["evidence"][0]["path"]
            path.write_text("tampered")
        elif mutation == "snapshot":
            plan = db.session.get(SkillEvaluationPlan, run.plan_id)
            plan.snapshot = {**plan.snapshot, "repeats": 2}
        else:
            result = deepcopy(unit.result)
            if mutation == "line":
                result["assertions"][0]["evidence"][0] = result["assertions"][0]["evidence"][0].replace("#L2", "#L900")
            elif mutation == "unarchived":
                result["assertions"][0]["evidence"] = ["elsewhere.json"]
            else:
                result["assertions"][0]["passed"] = False
            unit.result = result
            if mutation == "result_and_digest":
                report = deepcopy(run.report)
                report["resultDigests"][str(unit.id)] = canonical_digest(result)
                run.report = report
        db.session.commit()
        verified = verify_run_evidence(app.config, run)
        assert not verified["complete"] and reason in {issue["code"] for issue in verified["issues"]}


def test_retry_is_bounded_and_only_for_safe_infrastructure_failure(app, client, monkeypatch):
    run_id = queued_run(app, client, monkeypatch)
    calls = []
    def transient(profile, case, packages, output, pulse):
        calls.append(1)
        result = fixture_result(case, output)
        if len(calls) == 1:
            result.update(validity="invalid", outcome="inconclusive", safeToRetry=True,
                          error={"code": "MODEL_RATE_LIMIT", "message": "Fixture rate limit"})
        return result
    run_next(app, transient)
    with app.app_context():
        unit = SkillExecutionUnit.query.filter_by(run_id=run_id).one()
        assert len(calls) == 2 and len(unit.attempts) == 2
        run = db.session.get(SkillEvaluationRun, run_id)
        assert run.report["usage"]["tokens"] == 18
        assert verify_run_evidence(app.config, run)["complete"]


def test_business_failure_does_not_retry(app, client, monkeypatch):
    run_id = queued_run(app, client, monkeypatch)
    calls = []
    def failed(profile, case, packages, output, pulse):
        calls.append(1)
        return fixture_result(case, output, passed=False)
    run_next(app, failed)
    with app.app_context():
        assert calls == [1]
        unit = SkillExecutionUnit.query.filter_by(run_id=run_id).one()
        assert unit.result["outcome"] == "failed"


def test_cancel_preserves_partial_evidence_after_confirmed_cleanup(app, client, monkeypatch):
    run_id = queued_run(app, client, monkeypatch, repeats=2)
    calls = []
    def cancel(profile, case, packages, output, pulse):
        calls.append(1)
        partial = fixture_result(case, output)
        SkillEvaluationRun.query.filter_by(id=run_id).update({"cancel_requested": True})
        db.session.commit()
        error = WorkerCancelled("Synthetic concurrent cancellation")
        error.execution_result = partial
        raise error
    run_next(app, cancel)
    with app.app_context():
        run = db.session.get(SkillEvaluationRun, run_id)
        assert calls == [1] and run.status == "cancelled"
        assert run.report["cleanupComplete"] is True
        assert not run.report["evidenceComplete"]  # Required second unit never ran.
        assert run.report["usage"]["tokens"] == 9
        assert SkillReleaseQualification.query.count() == 0
        first = SkillExecutionUnit.query.filter_by(run_id=run_id).order_by(SkillExecutionUnit.id).first()
        assert first.result["evidence"] and first.result["cleanupComplete"]


def test_expired_lease_is_not_replayed_or_overwritten_by_old_worker(app, client, monkeypatch):
    run_id = queued_run(app, client, monkeypatch)
    with app.app_context():
        claimed = claim_next(app.config)
        assert claimed[0] == run_id
        SkillEvaluationRun.query.filter_by(id=run_id).update({"lease_expires_at": utcnow() - timedelta(seconds=1)})
        db.session.commit()
        assert recover_expired() == 1
    calls = []
    run_claimed(app, *claimed, execute=lambda *args: calls.append(1))
    with app.app_context():
        run = db.session.get(SkillEvaluationRun, run_id)
        assert run.status == "failed" and run.gate["status"] == "inconclusive"
        assert not calls and claim_next(app.config) is None


def test_plan_budget_stops_remaining_units_and_keeps_attempt_usage(app, client, monkeypatch):
    run_id = queued_run(app, client, monkeypatch, repeats=3, budget={"maxToolCalls": 1})
    run_next(app, execute_fixture)
    with app.app_context():
        run = db.session.get(SkillEvaluationRun, run_id)
        assert run.status == "failed"
        assert any(issue["code"] == "PLAN_BUDGET_EXCEEDED" for issue in run.gate["reasons"])
        assert run.report["usage"]["turns"] == 1
        assert SkillExecutionUnit.query.filter_by(run_id=run_id, status="completed").count() == 1


def test_unknown_usage_is_not_replaced_with_partial_total(app, client, monkeypatch):
    run_id = queued_run(app, client, monkeypatch, repeats=2)
    calls = []
    def mixed(profile, case, packages, output, pulse):
        calls.append(1)
        return fixture_result(case, output, tokens=None if len(calls) == 1 else 7)
    run_next(app, mixed)
    with app.app_context():
        report = db.session.get(SkillEvaluationRun, run_id).report
        assert report["usage"]["tokens"] is None and report["knownUsageSubtotal"]["tokens"] == 7


def test_two_workers_cannot_claim_same_run_or_exceed_project_quota(app, client, monkeypatch):
    first = queued_run(app, client, monkeypatch)
    with app.app_context():
        plan_id = db.session.get(SkillEvaluationRun, first).plan_id
    response = req(app, client, "post", f"/plans/{plan_id}/runs", {}, key="worker-second-run")
    assert response.status_code == 202
    app.config["SKILL_EVALUATION_PROJECT_CONCURRENCY"] = 1
    def claim():
        with app.app_context():
            return claim_next(app.config)
    with ThreadPoolExecutor(max_workers=2) as executor:
        claimed = list(executor.map(lambda _: claim(), range(2)))
    assert sum(value is not None for value in claimed) == 1
    assert next(value for value in claimed if value is not None)[0] == first
    with app.app_context():
        assert SkillEvaluationRun.query.filter_by(status="preparing").count() == 1
        assert SkillEvaluationRun.query.filter_by(status="queued").count() == 1


def test_running_worker_losing_lease_does_not_commit_late_result(app, client, monkeypatch):
    run_id = queued_run(app, client, monkeypatch)
    def expired(profile, case, packages, output, pulse):
        result = fixture_result(case, output)
        SkillEvaluationRun.query.filter_by(id=run_id).update({"lease_expires_at": utcnow() - timedelta(seconds=1)})
        db.session.commit()
        recover_expired()
        return result
    run_next(app, expired)
    with app.app_context():
        run = db.session.get(SkillEvaluationRun, run_id)
        assert run.status == "failed" and run.gate["reasons"][0]["code"] == "WORKER_LOST"
        unit = SkillExecutionUnit.query.filter_by(run_id=run_id).one()
        assert unit.status == "inconclusive" and unit.result["error"]["code"] == "WORKER_LOST"


def test_application_factory_registers_module_without_starting_worker(tmp_path):
    from app import create_app
    application = create_app("testing", start_background_services=False, config_overrides={
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'factory.sqlite'}",
        "AUTH_MODE": "local", "SECRET_KEY": "skill-test-only-secret-at-least-32-characters",
        "AUTH_COOKIE_SECURE": False, "AUTH_PUBLIC_BASE_URL": "http://localhost"})
    assert "/api/skill-evaluation/plans/preflight" in {str(rule) for rule in application.url_map.iter_rules()}
    assert "skill_evaluation_worker" not in application.extensions
    assert application.test_client().get("/api/skill-evaluation/overview?project_id=1").status_code == 401
    with application.app_context():
        db.session.remove()
        db.engine.dispose()
