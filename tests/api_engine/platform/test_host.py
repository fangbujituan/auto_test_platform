"""Real transactions/processes against explicit disposable SQLite, fake business IO."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import multiprocessing
import os
import sqlite3
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from cryptography.fernet import Fernet
from flask import Flask
from flask_smorest import Api as FlaskApi
import pytest

from app.models.base import db
from app.models.project import Project
from app.models.user import User
from app.models.role import Role, Permission
from app.models.project_member import ProjectMember
from app.models.api_engine_run import ApiEngineRun, ApiEngineHostState, ApiEngineStep, ApiEngineAttempt, utcnow
from app.models.env_variable import Environment, EnvironmentVariable, GlobalVariable
from app.migrations.api_engine_migration import migrate_api_engine_schema
from app.routes.api_engine import api_engine_blp, host_error
from app.services import api_engine_host as host
from app.engine.api_engine.runtime import RunControl, RunDeadlineExceeded, RunCancelled, OwnershipLost
from app.tests.auth_helpers import seed_session, session_headers


class DictResult:
    def __init__(self, value):
        self.value = value

    def to_dict(self):
        return deepcopy(self.value)


class FakeEngine:
    calls = 0

    def capabilities(self):
        return {"schema_version": "2.0"}

    def validate(self, payload, *, context=None):
        return {"valid": bool(payload.get("requests")), "errors": [], "effective_mode": payload.get("mode", "verify")}

    def preview(self, payload, *, context=None):
        return {"valid": True, "payload": context.redactor.sanitize(payload)}

    def run(self, payload, *, context, control, reporters):
        context.control = control
        for reporter in reporters:
            reporter.on_collection_started(payload, context)
        control.check()
        event = {"type": "attempt_started", "attempt_id": "attempt-1", "instance_id": "instance-1", "request": {"url": "https://example.test"}}
        for reporter in reporters:
            reporter.on_event(event, context)
        control.check()
        type(self).calls += 1
        event.update(type="attempt_finished", response={"status_code": 200})
        for reporter in reporters:
            reporter.on_event(event, context)
        step = DictResult({"instance_id": "instance-1", "step_index": 0, "step_id": "first", "name": "first",
                           "role": "main", "status": "passed", "response": {"status_code": 200, "body": False}})
        for reporter in reporters:
            reporter.on_step_completed(step, context)
        result = DictResult({"run_id": context.run_id, "lifecycle": "finished", "verdict": "passed",
                             "report_status": "pending", "gate": "blocked", "steps": [step.to_dict()],
                             "stats": {"test_total": 1, "test_passed": 1, "pass_rate": 1, "completeness": 1}})
        for reporter in reporters:
            reporter.on_collection_finished(result, context)
        result.value.update(report_status="complete", gate="passed")
        return result


@pytest.fixture
def app(tmp_path):
    app = Flask("api-host-test")
    uri = os.environ.get("API_ENGINE_TEST_DATABASE_URI") or f"sqlite:///{tmp_path / 'host.sqlite'}"
    if not uri.startswith("sqlite:"):
        from sqlalchemy.engine import make_url
        parsed = make_url(uri)
        if os.environ.get("API_ENGINE_ALLOW_TEMP_DATABASE") != "1" or not (parsed.database or "").startswith("atp_engine_test_"):
            raise RuntimeError("Non-SQLite tests require an explicitly authorized atp_engine_test_ database")
    options = {"connect_args": {"timeout": 15}} if uri.startswith("sqlite:") else {
        "connect_args": {"connect_timeout": 3, "read_timeout": 15, "write_timeout": 3}}
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI=uri,
                      SQLALCHEMY_ENGINE_OPTIONS=options,
                      SQLALCHEMY_TRACK_MODIFICATIONS=False,
                      API_TITLE="Host test", API_VERSION="v1", OPENAPI_VERSION="3.0.3",
                      API_ENGINE_STORAGE_KEY=Fernet.generate_key().decode(), API_ENGINE_V2_ENABLED=True,
                      API_ENGINE_DOMAIN="test", API_ENGINE_CAPACITY=4, API_ENGINE_CONCURRENCY=1,
                      API_ENGINE_WORKER_ENABLED=False, API_ENGINE_LEASE_SECONDS=30,
                      API_ENGINE_PROJECT_POLICIES={"1": {"allowed_origins": ["https://example.test"]}})
    db.init_app(app)
    api = FlaskApi(app)
    api.register_blueprint(api_engine_blp)
    app.extensions["test_api"] = api
    app.register_error_handler(host.HostError, host_error)
    app.extensions["api_engine_factory"] = FakeEngine
    FakeEngine.calls = 0
    with app.app_context():
        db.create_all()
        migrate_api_engine_schema()
        db.session.add_all([Project(id=1, name="One"), Project(id=2, name="Two"),
                            User(id=1, username="alice", password_hash="unused"),
                            User(id=2, username="bob", password_hash="unused"), Role(id=1, name="owner", permissions=[
                                Permission(name="project:read", resource="project", action="read"),
                                Permission(name="automation:read", resource="automation", action="read"),
                                Permission(name="automation:execute", resource="automation", action="execute")])])
        db.session.flush()
        db.session.add_all([ProjectMember(user_id=1, project_id=1, role_id=1),
                            ProjectMember(user_id=2, project_id=2, role_id=1)])
        db.session.commit()
    seed_session(app, "alice", headers=HEADERS)
    seed_session(app, "bob", headers=OTHER_HEADERS)
    yield app
    with app.app_context():
        db.session.remove()
        if not uri.startswith("sqlite:"):
            db.drop_all()
        db.engine.dispose()


def spec():
    return {"schema_version": "2.0", "mode": "verify", "name": "sample", "requests": [
        {"step_id": "first", "method": "GET", "url": "https://example.test", "assertions": [{"type": "status_code", "config": {"expected": 200}}]}]}


def accept(key="one", **kwargs):
    return host.submit(spec(), project_id=1, actor_key="user:1", idempotency_key=key, **kwargs)


HEADERS = session_headers()
OTHER_HEADERS = session_headers()


def test_migration_idempotent_and_encrypted_input(app):
    with app.app_context():
        migrate_api_engine_schema()
        migrate_api_engine_schema()
        payload = spec()
        payload["requests"][0]["headers"] = {"Authorization": "secret-probe-123"}
        payload["requests"][0]["body"] = "large-input" * 10_000
        record, created = host.submit(payload, project_id=1, actor_key="user:1", idempotency_key="one")
        assert created
        assert "secret-probe-123" not in record.input_ciphertext
        assert "secret-probe-123" not in json.dumps(record.to_dict(include_result=True))
        assert ApiEngineHostState.query.one().inflight == 1
        assert ApiEngineHostState.query.count() == 1


def test_same_key_concurrent_submit_and_claim_are_atomic(app):
    def submit_one(_):
        with app.app_context():
            return accept()[0].run_id
    with ThreadPoolExecutor(max_workers=4) as pool:
        ids = list(pool.map(submit_one, range(4)))
    assert len(set(ids)) == 1
    def claim_one(_):
        with app.app_context():
            return host.claim_next()
    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(claim_one, range(2)))
    assert sum(item is not None for item in claims) == 1
    with app.app_context():
        assert ApiEngineRun.query.count() == 1
        assert ApiEngineHostState.query.one().inflight == 1
        assert ApiEngineHostState.query.one().running == 1


def test_same_key_conflict_expiry_and_capacity(app):
    with app.app_context():
        record, _ = accept()
        changed = spec()
        changed["name"] = "different"
        with pytest.raises(host.HostError, match="不同"):
            host.submit(changed, project_id=1, actor_key="user:1", idempotency_key="one")
        record.idempotency_expires_at = utcnow() - timedelta(seconds=1)
        db.session.commit()
        with pytest.raises(host.HostError) as expired:
            accept()
        assert expired.value.code == "idempotency_key_expired"
        for index in range(3):
            accept(f"extra-{index}")
        with pytest.raises(host.HostError) as full:
            accept("overflow")
        assert full.value.code == "capacity_exceeded"
        cancelled = host.cancel(record.run_id)
        assert cancelled.result["stats"]["test_skipped"] == 1
        accept("now-available")


def test_other_worker_cancel_stops_next_action_and_terminal_is_fenced(app):
    with app.app_context():
        record, _ = accept()
        run_id, token = host.claim_next(record.run_id)
    with app.app_context():
        assert host.cancel(run_id).state == "cancelling"
    with app.app_context():
        control = RunControl(probe=lambda: host.probe(run_id, token), cancel_check=lambda: host.get_run(run_id).cancel_requested)
        with pytest.raises(RunCancelled):
            control.check()
        done = host.finish(run_id, token, {"lifecycle": "finished", "verdict": "passed", "gate": "passed", "steps": []})
        assert done.state == "cancelled" and done.result["gate"] == "blocked"
        host.finish(run_id, token, {"gate": "passed"})
        assert host.get_run(run_id).result["gate"] == "blocked"
        assert ApiEngineHostState.query.one().running == 0


def test_expired_owner_never_replays_or_overwrites(app):
    with app.app_context():
        record, _ = accept()
        run_id, token = host.claim_next(record.run_id)
        record = host.get_run(run_id)
        record.lease_expires_at = utcnow() - timedelta(seconds=1)
        db.session.commit()
        host.recover_expired()
        host.recover_expired()
        assert host.claim_next() is None
        with pytest.raises(OwnershipLost):
            host.probe(run_id, token)
        assert host.get_run(run_id).result["outcome_unknown"]
        assert host.finish(run_id, token, {"gate": "passed"}).state == "interrupted"
        assert accept()[0].run_id == run_id
        assert ApiEngineHostState.query.one().inflight == 0
        assert FakeEngine.calls == 0


def test_final_commit_blocked_is_bounded_and_recovers_without_replay(app):
    from sqlalchemy import update
    with app.app_context():
        record, _ = accept()
        run_id, token = host.claim_next(record.run_id)
        snapshot = host._run_snapshot(host.get_run(run_id))
        db.session.rollback()
        connection = db.engine.connect()
        transaction = connection.begin()
        # A real competing transaction holds the final run row in both SQLite
        # and InnoDB. The child must be terminated instead of abandoning a thread.
        connection.execute(update(ApiEngineRun).where(ApiEngineRun.run_id == run_id).values(version=ApiEngineRun.version + 1))
        children = {child.pid for child in multiprocessing.active_children()}
        started = time.monotonic()
        try:
            result = host.finish(run_id, token, {"lifecycle": "finished", "verdict": "passed", "gate": "passed", "steps": []},
                                 control=RunControl(timeout=0.75), fallback=snapshot)
        finally:
            transaction.rollback()
            connection.close()
        assert time.monotonic() - started < 2
        assert result.state == "running" and result.to_dict()["gate"] == "blocked"
        assert {child.pid for child in multiprocessing.active_children()} <= children
        record = host.get_run(run_id)
        assert record.state == "running" and record.result is None
        record.lease_expires_at = utcnow() - timedelta(seconds=1)
        db.session.commit()
        host.recover_expired()
        assert host.get_run(run_id).result["outcome_unknown"] is True
        assert host.claim_next() is None and FakeEngine.calls == 0


def test_active_run_never_publishes_provisional_pass(app):
    with app.app_context():
        record, _ = accept()
        record.result = {"lifecycle": "finished", "gate": "passed", "report_status": "complete"}
        public = record.to_dict(include_result=True)
        assert public["lifecycle"] == public["result"]["lifecycle"] == "queued"
        assert public["gate"] == public["result"]["gate"] == "blocked"
        assert public["report_status"] == "pending"


def _blocking_shutdown_call(started, finished):
    Path(started).touch()
    time.sleep(5)
    Path(finished).touch()


def test_host_shutdown_stops_owned_io_and_no_next_action(app, tmp_path):
    entered = threading.Event()
    started, finished = tmp_path / "started", tmp_path / "finished"

    class ShutdownEngine(FakeEngine):
        def run(self, payload, *, context, control, reporters):
            entered.set()
            control.call(_blocking_shutdown_call, str(started), str(finished))
            raise AssertionError("A second business action must not be reached")

    app.extensions["api_engine_factory"] = ShutdownEngine
    with app.app_context():
        run_id = accept()[0].run_id
    before = {child.pid for child in multiprocessing.active_children()}
    app.config["API_ENGINE_WORKER_ENABLED"] = True
    host.init_api_engine_host(app)
    try:
        assert entered.wait(5)
        deadline = time.monotonic() + 5
        while not started.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert started.exists()
        begin = time.monotonic()
        assert host.stop_api_engine_host(app, timeout=2)
        assert time.monotonic() - begin < 2
        assert not finished.exists()
        assert {child.pid for child in multiprocessing.active_children()} <= before
    finally:
        host.stop_api_engine_host(app, timeout=3)
    with app.app_context():
        record = host.get_run(run_id)
        assert record.state == "running" and record.to_dict()["gate"] == "blocked"
        record.lease_expires_at = utcnow() - timedelta(seconds=1)
        db.session.commit()
        host.recover_expired()
        assert host.get_run(run_id).result["outcome_unknown"] is True


def test_persisted_attempts_and_report_before_terminal(app):
    with app.app_context():
        record, _ = accept()
        done = host.run_claimed(*host.claim_next(record.run_id))
        assert done.state == "finished", done.result
        assert done.result["gate"] == "passed", json.dumps(done.result, ensure_ascii=False)
        assert ApiEngineStep.query.count() == 1
        assert ApiEngineAttempt.query.one().state == "finished"
        assert ApiEngineStep.query.one().payload["response"]["body"] is False
        assert FakeEngine.calls == 1
        assert ApiEngineHostState.query.one().inflight == 0


def test_recovery_preserves_unstarted_test_case_order_and_single_projection(app):
    from app.models.case import TestCase
    from app.models.result import TestResult
    with app.app_context():
        first = TestCase(project_id=1, name="first", method="GET", url="https://example.test/first", expected_status=200)
        second = TestCase(project_id=1, name="second", method="GET", url="https://example.test/second", expected_status=200)
        db.session.add_all([first, second])
        db.session.commit()
        expected_ids = [second.id, first.id]
        payload = host.payload_for_cases([second, first])
        record, _ = host.submit(payload, project_id=1, actor_key="user:1", idempotency_key="recovery-cases",
                                 source={"type": "test_cases"})
        run_id, _ = host.claim_next(record.run_id)
        record = host.get_run(run_id)
        record.lease_expires_at = utcnow() - timedelta(seconds=1)
        db.session.commit()
        host.recover_expired()
        host.recover_expired()
        rows = ApiEngineStep.query.filter_by(run_id=run_id).order_by(ApiEngineStep.position).all()
        results = [db.session.get(TestResult, row.legacy_result_id) for row in rows]
        assert [result.case_id for result in results] == expected_ids
        assert [result.status for result in results] == ["skipped", "skipped"]
        assert TestResult.query.count() == 2
        assert host.get_run(run_id).result["gate"] == "blocked"
        assert host.get_run(run_id).result["stats"]["test_skipped"] == 2
        assert FakeEngine.calls == 0


def test_blocked_database_sink_is_terminated_by_real_deadline(app):
    with app.app_context():
        record, _ = accept()
        run_id, token = host.claim_next(record.run_id)
        config = host._database_config()
        db.session.remove()
        if db.engine.dialect.name == "sqlite":
            lock = sqlite3.connect(str(db.engine.url.database), timeout=1)
            lock.execute("BEGIN EXCLUSIVE")
        else:
            lock = db.engine.connect()
            lock.begin()
            lock.exec_driver_sql("SELECT run_id FROM api_engine_runs WHERE run_id = %s FOR UPDATE", (run_id,))
        before = {process.pid for process in multiprocessing.active_children()}
        start = time.monotonic()
        try:
            with pytest.raises(RunDeadlineExceeded):
                RunControl(timeout=0.6).call(host._db_operation, config, run_id, token, "start")
        finally:
            lock.rollback()
            lock.close()
        assert time.monotonic() - start < 2.5
        assert {process.pid for process in multiprocessing.active_children()} == before
        assert FakeEngine.calls == 0


def test_actual_project_authorization_and_preview_zero_execution(app):
    client = app.test_client(use_cookies=False)
    body = {"project_id": 1, "spec": spec(), "idempotency_key": "lost-response"}
    assert client.post("/api/api-engine/preview", json=body, headers=HEADERS).status_code == 200
    first = client.post("/api/api-engine/submit", json=body, headers=HEADERS)
    assert first.status_code == 202, first.json
    again = client.post("/api/api-engine/submit", json=body, headers=HEADERS)
    assert again.json["data"]["reused"]
    run_id = first.json["data"]["run_id"]
    other = OTHER_HEADERS
    assert client.get(f"/api/api-engine/runs/{run_id}", headers=other).status_code == 403
    assert client.post(f"/api/api-engine/runs/{run_id}/cancel", headers=other).status_code == 403
    assert client.post("/api/api-engine/submit", json={**body, "project_id": 2}, headers=HEADERS).status_code == 403
    assert FakeEngine.calls == 0


def test_environment_scope_and_none_does_not_mix_environments(app):
    with app.app_context():
        db.session.add_all([Environment(id=1, name="selected", project_id=1), Environment(id=2, name="foreign", project_id=2)])
        db.session.flush()
        db.session.add_all([GlobalVariable(project_id=1, name="scope", value="global"),
                            EnvironmentVariable(project_id=1, environment_id=1, name="scope", value="environment")])
        db.session.commit()
        assert host.prepare(spec(), 1)["project_variables"]["scope"] == "global"
        assert host.prepare(spec(), 1, 1)["project_variables"]["scope"] == "environment"
        with pytest.raises(host.HostError) as denied:
            host.prepare(spec(), 1, 2)
        assert denied.value.status == 403


class CoreFakeTransport:
    def __init__(self):
        self.sent = []

    def send(self, spec):
        from app.engine.api_engine.results import RequestRecord, ResponseRecord
        self.sent.append(deepcopy(spec))
        return (RequestRecord(spec.method, spec.url, spec.headers, spec.params, spec.body, spec.body_type),
                ResponseRecord(200, "OK", {}, {"echo": spec.headers.get("Authorization"), "value": False},
                               None, 20, "utf-8", 1), None, None)

    def close(self):
        pass


def test_real_core_uses_injected_snapshot_and_durable_redacted_evidence(app):
    from app.engine.api_engine import ApiEngine
    from app.models.env_variable import GlobalParam
    transport = CoreFakeTransport()
    app.extensions["api_engine_factory"] = lambda: ApiEngine(http_client=transport, default_reporters=[])
    with app.app_context():
        db.session.add(GlobalParam(project_id=1, name="Authorization", value="known-secret-probe"))
        db.session.commit()
        record, _ = accept()
        done = host.run_claimed(*host.claim_next(record.run_id))
        assert done.result["gate"] == "passed", json.dumps({key: done.result.get(key) for key in ("verdict", "reasons", "error_message", "events")}, ensure_ascii=False)
        assert transport.sent[0].headers["Authorization"] == "known-secret-probe"
        assert "known-secret-probe" not in json.dumps(done.result)
        assert "known-secret-probe" not in json.dumps(ApiEngineAttempt.query.one().payload)
        assert ApiEngineAttempt.query.one().state == "finished"


def test_queued_run_binds_plugin_versions_and_refuses_changed_plugin(app, monkeypatch):
    from app.engine.api_engine import ApiEngine
    from app.engine.api_engine.assertions.base import AssertionRegistry
    transport = CoreFakeTransport()
    app.extensions["api_engine_factory"] = lambda: ApiEngine(http_client=transport, default_reporters=[])
    with app.app_context():
        record, _ = accept()
        original = AssertionRegistry.get("status_code")
        envelope = json.loads(host._cipher().decrypt(record.input_ciphertext.encode()))
        assert envelope["payload"]["requests"][0]["assertions"][0]["version"] == original.version
        monkeypatch.setattr(original, "version", "unexpected-new-version")
        done = host.run_claimed(*host.claim_next(record.run_id))
        assert done.result["gate"] == "blocked"
        assert done.result["verdict"] == "error"
        assert transport.sent == []


def test_attempt_admission_rejects_cancel_and_expired_worker(app):
    with app.app_context():
        record, _ = accept()
        run_id, token = host.claim_next(record.run_id)
        host.cancel(run_id)
        event = {"type": "attempt_started", "attempt_id": "a", "instance_id": "i", "role": "main"}
        config = host._database_config()
        db.session.rollback()
        with pytest.raises(RunCancelled):
            RunControl(timeout=5).call(host._db_operation, config, run_id, token, "event", event)
        assert ApiEngineAttempt.query.count() == 0
        event.update(role="cleanup", cleanup_on_cancel=True)
        db.session.rollback()
        assert RunControl(timeout=5).call(host._db_operation, config, run_id, token, "event", event)
        assert ApiEngineAttempt.query.count() == 1


def test_cron_uses_actual_occurrence_revision_and_one_scheduler(app):
    from app.models.api import Api
    from app.models.automation import AutomationTask, AutomationTaskCase
    from app.services.scheduler_service import SchedulerService
    with app.app_context():
        api = Api(project_id=1, name="sample", method="GET", path="https://example.test",
                  assertions=[{"type": "status_code", "config": {"expected": 200}}])
        task = AutomationTask(project_id=1, task_no="AT-1-1", name="cron sample", trigger_type="cron", cron_expression="0 0 1 1 *")
        db.session.add_all([api, task])
        db.session.flush()
        db.session.add(AutomationTaskCase(task_id=task.id, api_id=api.id))
        db.session.commit()
        scheduler = SchedulerService()
        app.extensions["automation_scheduler"] = scheduler
        scheduler._app = app
        scheduler.add_cron_job(task.id, task.cron_expression)
        from app.routes.automation import scheduler as route_scheduler
        assert route_scheduler._get_current_object() is scheduler
        occurrence = datetime(2026, 11, 27, 0, 0, tzinfo=timezone.utc)
        revision = scheduler._revision(task.id, task.cron_expression)
        scheduler._execute_task(task.id, scheduled_time=occurrence, revision=revision)
        scheduler._execute_task(task.id, scheduled_time=occurrence, revision=revision)
        db.session.rollback()  # Observe the other app context's committed transaction on MySQL.
        assert ApiEngineRun.query.count() == 1
        assert ApiEngineRun.query.one().trigger_source == "cron"
        task.name = "revised cron"
        db.session.commit()
        scheduler.add_cron_job(task.id, task.cron_expression)
        scheduler._execute_task(task.id, scheduled_time=occurrence, revision=revision)
        db.session.rollback()
        assert ApiEngineRun.query.count() == 1
        scheduler._execute_task(task.id, scheduled_time=occurrence, revision=scheduler._revision(task.id, task.cron_expression))
        db.session.rollback()
        # A revised schedule cannot overlap a still queued/running task.
        assert ApiEngineRun.query.count() == 1
        claim = host.claim_next()
        host.run_claimed(*claim)
        scheduler._execute_task(task.id, scheduled_time=occurrence, revision=scheduler._revision(task.id, task.cron_expression))
        db.session.rollback()
        assert ApiEngineRun.query.count() == 2
        scheduler.remove_job(task.id)
        assert scheduler.scheduler.get_jobs() == []


@pytest.mark.parametrize("entry", ["inline", "saved_api", "test_case", "manual", "webhook"])
def test_all_platform_entrypoints_share_effective_request_and_one_legacy_source(app, entry):
    from app.engine.api_engine import ApiEngine
    from app.models.api import Api
    from app.models.case import TestCase
    from app.models.result import TestResult
    from app.models.automation import AutomationTask, AutomationTaskCase, TaskExecutionDetail
    from app.routes.api import api_blp
    from app.routes.execute import execute_blp
    from app.routes.automation import automation_exec_blp
    from app.routes.webhook import webhook_blp
    from app.services.scheduler_service import SchedulerService
    transport = CoreFakeTransport()
    app.extensions["api_engine_factory"] = lambda: ApiEngine(http_client=transport, default_reporters=[])
    app.extensions["automation_scheduler"] = SchedulerService()
    for blueprint in (api_blp, execute_blp, automation_exec_blp, webhook_blp):
        app.extensions["test_api"].register_blueprint(blueprint)
    with app.app_context():
        api = Api(project_id=1, name="equivalent", method="GET", path="https://example.test/resource", body=False,
                  assertions=[{"type": "status_code", "config": {"expected": 200}}])
        case = TestCase(project_id=1, name="equivalent", method="GET", url="https://example.test/resource", body=False, expected_status=200)
        task = AutomationTask(project_id=1, task_no="AT-1-E", name="equivalent", trigger_type="webhook", webhook_token="fake-test-webhook")
        db.session.add_all([api, case, task])
        db.session.flush()
        db.session.add(AutomationTaskCase(task_id=task.id, api_id=api.id))
        db.session.commit()
        api_id, case_id, task_id = api.id, case.id, task.id
    data = {"execution_version": "2.0"}
    headers = {**HEADERS, "Idempotency-Key": "entry-request"}
    urls = {"saved_api": f"/api/projects/1/apis/{api_id}/test", "test_case": f"/api/execute/case/{case_id}",
            "manual": f"/api/automations/{task_id}/execute", "webhook": "/api/webhooks/fake-test-webhook"}
    if entry == "inline":
        payload = spec()
        payload["requests"][0]["body"] = False
        payload["requests"][0]["url"] = "https://example.test/resource"
        response = app.test_client(use_cookies=False).post("/api/api-engine/submit", json={"project_id": 1, "spec": payload}, headers=headers)
    else:
        response = app.test_client(use_cookies=False).post(urls[entry], json=data, headers=headers)
    assert response.status_code in (200, 202), response.json
    with app.app_context():
        assert ApiEngineRun.query.count() == 1
        record = ApiEngineRun.query.one()
        if record.state == "queued":
            record = host.run_claimed(*host.claim_next(record.run_id))
        assert record.result["gate"] == "passed", record.result
        assert len(transport.sent) == 1
        sent = transport.sent[0]
        assert (sent.method, sent.url, sent.headers, sent.body) == ("GET", "https://example.test/resource", {}, False)
        assert ApiEngineStep.query.count() == 1
        assert TestResult.query.count() + TaskExecutionDetail.query.count() == (1 if entry in {"test_case", "manual", "webhook"} else 0)
