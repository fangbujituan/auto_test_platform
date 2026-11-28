"""Manual evidence keeps case identities, project permissions and shared rounds."""
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from flask import Flask
from sqlalchemy import inspect, text

from app.models.base import db
from app.models.managed_case_execution import ManagedCaseExecution, ManagedCaseExecutionRound
from app.migrations.managed_case_execution_migration import migrate_managed_case_executions
from app.routes.requirement_tracking import managed_execution_blp
from app.tests.test_requirement_workbench import app, client
from app.tests.test_requirement_collaboration import tracking_data, add_run
from app.models.role import Role, Permission
from app.models.test_case import TestCaseManagement as ManagedCase


def test_migration_preserves_legacy_case_and_is_repeatable(tmp_path):
    application = Flask(__name__)
    application.config.update(SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'legacy.sqlite'}", SQLALCHEMY_TRACK_MODIFICATIONS=False)
    db.init_app(application)
    with application.app_context():
        db.session.execute(text("CREATE TABLE test_case_management (id INTEGER PRIMARY KEY, case_no VARCHAR(50), title VARCHAR(200), updated_at DATETIME)"))
        db.session.execute(text("INSERT INTO test_case_management VALUES (1, 'TC-1', 'keep original', '2020-01-01 12:00:00')"))
        db.session.commit()
        migrate_managed_case_executions()
        first = db.session.execute(text("SELECT * FROM test_case_management")).one()
        migrate_managed_case_executions()
        assert db.session.execute(text("SELECT * FROM test_case_management")).one() == first
        assert first[:4] == (1, 'TC-1', 'keep original', '2020-01-01 12:00:00')
        assert len(first[4]) == 32
        assert ManagedCaseExecution.query.count() == ManagedCaseExecutionRound.query.count() == 0
        indexes = inspect(db.engine).get_indexes("managed_case_executions")
        assert any(index["name"] == "ix_managed_execution_case_latest" for index in indexes)
        db.session.remove()
        db.engine.dispose()


@pytest.fixture
def manual(app, tracking_data):
    app.register_blueprint(managed_execution_blp)
    with app.app_context():
        owner = db.session.get(Role, 1)
        owner.permissions.append(Permission(name="test_case:update", resource="test_case", action="update"))
        db.session.add(ManagedCase(id=3, project_id=1, title="Managed second", case_no="TC003"))
        db.session.commit()
    return tracking_data


def make_round(client, key="round-1", project=1, environment=1):
    response = client.post("/api/managed-case-executions/rounds", json={"project_id": project, "name": "Regression",
        "environment_id": environment, "client_request_id": key})
    assert response.status_code in (200, 201), response.json
    return response.json["data"]


def make_record(client, round_id, key="record-1", case=1, status="passed", notes="", project=1):
    return client.post("/api/managed-case-executions", json={"project_id": project, "case_id": case,
        "round_id": round_id, "status": status, "notes": notes, "client_request_id": key})


def link(client, kind="managed", ids=None):
    result = client.post("/api/requirements/1/relations", json={"kind": "cases", "case_type": kind, "ids": ids or [1]})
    assert result.status_code == 200, result.json


def test_shared_round_latest_record_typed_tracking_and_scope(app, client, manual):
    shared = make_round(client)
    link(client, ids=[1, 3])
    link(client, "api", [1, 2])
    add_run(app, manual, "api-passed", "completed", datetime(2025, 1, 1))
    assert make_record(client, shared["id"]).status_code == 201
    assert make_record(client, shared["id"], "second-case", 3, "failed", "Observed failure").status_code == 201
    data = client.get("/api/requirements/1/tracking").json["data"]
    assert data["summary"]["passed"] == 2 and data["summary"]["failed"] == 1 and data["summary"]["unexecuted"] == 1
    assert data["summary"]["execution_coverage"] == .75
    rounds = [row for row in data["executions"] if row["id"].startswith("manual-round:")]
    assert len(rounds) == 1 and rounds[0]["id"] == shared["scope_id"]
    selected = client.get(f"/api/requirements/1/tracking?execution_id={shared['scope_id']}&environment_id=1").json["data"]
    assert selected["summary"]["completed"] == 2 and selected["summary"]["unexecuted"] == 2
    queued = make_record(client, shared["id"], "queued", status="queued")
    assert queued.status_code == 201
    data = client.get("/api/requirements/1/tracking?environment_id=1").json["data"]
    managed = next(row for row in data["cases"] if row["case_type"] == "managed" and row["id"] == 1)
    assert managed["status"] == "running" and managed["execution"]["record_id"] == queued.json["data"]["id"]
    assert data["summary"]["passed"] == 1  # API pass remains distinct from queued managed case.
    assert client.get("/api/requirements/1/tracking?environment_id=2").json["data"]["summary"]["unexecuted"] == 4
    assert client.get(f"/api/requirements/1/tracking?environment_id=2&execution_id={shared['scope_id']}").status_code == 404


def test_append_history_server_actor_and_persistent_idempotency(app, client, manual):
    shared = make_round(client)
    replay = make_round(client)
    assert replay == shared
    initial = make_record(client, shared["id"])
    repeated = make_record(client, shared["id"])
    assert initial.status_code == 201 and repeated.status_code == 200 and repeated.json["replayed"]
    assert initial.json["data"] == repeated.json["data"]
    assert initial.json["data"]["actor_name"] == "alice" and initial.json["data"]["actor_id"] == 1
    assert make_record(client, shared["id"], status="failed", notes="change same request").status_code == 409
    assert make_record(client, shared["id"], "correction", status="failed", notes="actual failure").status_code == 201
    history = client.get("/api/managed-case-executions?project_id=1&case_id=1&per_page=1").json["data"]
    assert history["total"] == 2 and history["items"][0]["notes"] == "actual failure"
    previous = client.get("/api/managed-case-executions?project_id=1&case_id=1&per_page=1&page=2").json["data"]
    assert previous["items"][0]["status"] == "passed"
    with app.app_context():
        assert ManagedCaseExecution.query.count() == 2 and ManagedCaseExecutionRound.query.count() == 1
    assert client.patch(f"/api/managed-case-executions/{initial.json['data']['id']}", json={"status":"passed"}).status_code == 405


@pytest.mark.parametrize("field,value", [("status", "unexecuted"), ("status", "unknown"), ("status", []),
    ("status", {}), ("notes", []), ("notes", "x" * 10001), ("round_id", True), ("round_id", {}),
    ("case_id", 1.5), ("project_id", True), ("actor_id", 2), ("created_at", "2001-01-01"),
    ("environment_id", 2), ("client_request_id", None)])
def test_reject_invalid_and_spoofed_execution_fields(client, manual, field, value):
    shared = make_round(client)
    payload = {"project_id":1,"case_id":1,"round_id":shared["id"],"status":"passed","notes":"", "client_request_id":"one"}
    payload[field] = value
    response = client.post("/api/managed-case-executions", json=payload)
    assert response.status_code in (400, 428), response.json


@pytest.mark.parametrize("status", ["failed", "error"])
def test_failure_explanation_required(client, manual, status):
    shared = make_round(client)
    assert make_record(client, shared["id"], status=status, notes="   ").status_code == 400


def test_scope_and_read_write_permissions(app, client, manual):
    shared = make_round(client)
    created = make_record(client, shared["id"]).json["data"]
    for path in ["/metadata?project_id=1&case_id=2", "?project_id=1&case_id=2"]:
        assert client.get("/api/managed-case-executions" + path).status_code == 404
    assert make_record(client, shared["id"], case=2).status_code == 404
    assert client.get(f"/api/managed-case-executions/{created['id']}?project_id=2").status_code == 403
    assert make_record(client, shared["id"], project=2).status_code == 403
    outsider = app.test_client(use_cookies=False)
    from app.tests.auth_helpers import seed_session
    headers = seed_session(app, "outside")
    foreign_round = outsider.post("/api/managed-case-executions/rounds", json={"project_id":2,"name":"private","environment_id":3,"client_request_id":"private"}, headers=headers).json["data"]
    assert make_record(client, foreign_round["id"], "foreign-round").status_code == 404
    assert outsider.get(f"/api/managed-case-executions/{created['id']}?project_id=2", headers=headers).status_code == 404
    viewer = app.test_client(use_cookies=False)
    headers = app.config["VIEWER_HEADERS"]
    assert viewer.get("/api/managed-case-executions/metadata?project_id=1&case_id=1", headers=headers).status_code == 403
    with app.app_context():
        role = db.session.get(Role, 2)
        role.permissions.append(Permission.query.filter_by(name="test_case:read").one())
        db.session.commit()
    assert viewer.get("/api/managed-case-executions/metadata?project_id=1&case_id=1", headers=headers).json["data"]["can_record"] is False
    assert viewer.get(f"/api/managed-case-executions/{created['id']}?project_id=1", headers=headers).status_code == 200
    assert viewer.post("/api/managed-case-executions", json={"project_id":1,"case_id":1}, headers=headers).status_code == 403
    assert viewer.post("/api/managed-case-executions/rounds", json={"project_id":1}, headers=headers).status_code == 403


def test_case_id_and_number_reuse_cannot_inherit_evidence(app, client, manual):
    shared = make_round(client)
    created = make_record(client, shared["id"]).json["data"]
    with app.app_context():
        old = db.session.get(ManagedCase, 1)
        identity = old.execution_identity
        db.session.delete(old)
        db.session.commit()
        db.session.add(ManagedCase(id=1,case_no="TC001",project_id=1,title="new lifecycle"))
        db.session.commit()
        assert db.session.get(ManagedCase, 1).execution_identity != identity
    link(client)
    assert client.get("/api/managed-case-executions?project_id=1&case_id=1").json["data"]["total"] == 0
    assert client.get("/api/requirements/1/tracking").json["data"]["summary"]["unexecuted"] == 1
    assert make_record(client, shared["id"]).status_code == 409
    archived = client.get(f"/api/managed-case-executions/{created['id']}?project_id=1").json["data"]
    assert archived["case_title"] == "Managed same ID"


def test_unscoped_round_and_deleted_environment_keep_audit_but_cannot_record(app, client, manual):
    from app.models.env_variable import Environment
    unscoped = make_round(client, environment=None)
    link(client)
    created = make_record(client, unscoped["id"]).json["data"]
    assert created["environment_name"] == "未指定环境"
    assert client.get("/api/requirements/1/tracking?environment_id=1").json["data"]["summary"]["unexecuted"] == 1
    shared = make_round(client, "scoped")
    previous = make_record(client, shared["id"], "before-delete").json["data"]
    with app.app_context():
        db.session.delete(db.session.get(Environment, 1))
        db.session.commit()
    assert make_record(client, shared["id"], "after-delete").status_code == 409
    assert make_record(client, shared["id"], "before-delete").status_code == 200  # Safe replay after environment deletion.
    assert client.get(f"/api/managed-case-executions/{previous['id']}?project_id=1").json["data"]["environment_name"] == "测试"


def test_unknown_persisted_state_is_error_not_passed(app, client, manual):
    shared = make_round(client)
    make_record(client, shared["id"])
    link(client)
    with app.app_context():
        row = ManagedCaseExecution.query.one()
        row.status = "unrecognized-terminal"
        db.session.commit()
    data = client.get("/api/requirements/1/tracking").json["data"]
    assert data["summary"]["error"] == 1 and data["summary"]["passed"] == 0


def test_concurrent_retries_create_one_shared_round_and_one_record(app, client, manual):
    def concurrent(path, payload):
        gate = Barrier(2)
        def send(_):
            worker = app.test_client(use_cookies=False)
            gate.wait(timeout=5)
            response = worker.post(path, json=payload, headers=app.config["TEST_HEADERS"])
            return response.status_code, response.json
        with ThreadPoolExecutor(max_workers=2) as workers:
            responses = list(workers.map(send, range(2)))
        assert sorted(status for status, _ in responses) == [200, 201], responses
        assert len({body["data"]["id"] for _, body in responses}) == 1
        return responses[0][1]["data"]
    shared = concurrent("/api/managed-case-executions/rounds", {"project_id":1,"name":"Concurrent round","environment_id":1,"client_request_id":"concurrent-round"})
    concurrent("/api/managed-case-executions", {"project_id":1,"case_id":1,"round_id":shared["id"],"status":"passed","notes":"","client_request_id":"concurrent-record"})
    with app.app_context():
        assert ManagedCaseExecutionRound.query.count() == ManagedCaseExecution.query.count() == 1


@pytest.mark.parametrize("state,completed,expected", [("passed",1,"passed"),("failed",1,"failed"),("error",1,"error"),
    ("queued",0,"running"),("running",0,"running"),("cancelled",0,"cancelled"),("skipped",0,"skipped")])
def test_manual_statuses_keep_coverage_denominator_honest(client, manual, state, completed, expected):
    shared = make_round(client)
    link(client, ids=[1,3])
    assert make_record(client, shared["id"], status=state, notes="observed evidence").status_code == 201
    summary = client.get("/api/requirements/1/tracking").json["data"]["summary"]
    assert summary[expected] == 1 and summary["unexecuted"] == 1
    assert summary["completed"] == completed and summary["execution_coverage"] == completed / 2
    assert summary["pass_rate"] == (None if not completed else 1 if state == "passed" else 0)


def test_round_idempotency_conflict_validation_and_actor_isolation(app, client, manual):
    shared = make_round(client)
    assert client.post("/api/managed-case-executions/rounds", json={"project_id":1,"name":"different","environment_id":1,"client_request_id":"round-1"}).status_code == 409
    assert client.post("/api/managed-case-executions/rounds", json={"project_id":1,"name":"private env","environment_id":3,"client_request_id":"foreign-env"}).status_code == 404
    assert client.post("/api/managed-case-executions/rounds", json={"project_id":1,"name":"missing env","client_request_id":"missing-env"}).status_code == 400
    from app.tests.auth_helpers import seed_session
    bob = app.test_client(use_cookies=False)
    response = bob.post("/api/managed-case-executions/rounds", json={"project_id":1,"name":"Regression","environment_id":1,"client_request_id":"round-1"}, headers=seed_session(app,"bob"))
    assert response.status_code == 201 and response.json["data"]["id"] != shared["id"] and response.json["data"]["actor_name"] == "bob"
