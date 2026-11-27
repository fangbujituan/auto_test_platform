"""Evaluation API integration tests against a disposable SQLite database."""
from copy import deepcopy

from flask import Flask
from flask_smorest import Api
import pytest
from sqlalchemy import inspect, text

from app.models.base import db
from app.models.evaluation import Evaluation
from app.models.user import User
from app.routes.evaluation import evaluation_blp
from app.services import evaluation_service
from app.services.evaluation_runner import EvaluationError as RunnerError
from app.migrations.evaluation_migration import migrate_evaluation_schema
from app.tests.auth_helpers import seed_session, session_headers


HEADERS = session_headers()
OTHER_HEADERS = session_headers()


@pytest.fixture
def app(tmp_path, monkeypatch):
    application = Flask(__name__)
    application.config.update(
        TESTING=True,
        SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'evaluation-api.sqlite'}",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        API_TITLE="Evaluation test", API_VERSION="v1", OPENAPI_VERSION="3.0.3",
        EVALUATION_RESULTS_DIR=str(tmp_path / "results"),
    )
    suites = [
        {"id": kind + "-suite", "name": kind + " suite", "type": kind,
         "objectValue": kind + "-target", "description": "configured test suite",
         "engine": "skill-up", "available": True, "unavailableReason": "",
         "command": ["private-command", "internal-path"], "envKeys": ["PRIVATE_ENV"]}
        for kind in ("skill", "agent", "cli")
    ]
    monkeypatch.setattr(evaluation_service, "load_suites", lambda config: deepcopy(suites))
    monkeypatch.setattr(evaluation_service, "load_agents", lambda config: [
        {"id": "codex", "name": "Codex", "available": True, "unavailableReason": "", "command": ["private"]},
    ])
    monkeypatch.setattr(evaluation_service, "prepare_skill_suite", lambda config, suite, source, agent_id: {
        **deepcopy(suite), "source": deepcopy(source), "agent": {"id": agent_id, "name": "Codex"},
    })
    db.init_app(application)
    Api(application).register_blueprint(evaluation_blp)
    with application.app_context():
        db.create_all()
        db.session.add_all([User(username=name, password_hash="unused") for name in ("alice", "bob")])
        db.session.commit()
    seed_session(application, "alice", headers=HEADERS)
    seed_session(application, "bob", headers=OTHER_HEADERS)
    yield application
    with application.app_context():
        db.session.remove()
        db.engine.dispose()


@pytest.fixture
def client(app):
    return app.test_client(use_cookies=False)


def create(client, name="Skill run", kind="skill", headers=None):
    body = {
        "name": name, "type": kind, "suiteId": kind + "-suite",
    }
    if kind == "skill":
        body.update(source={"type": "local", "value": "/skills/skill-target"}, agentId="codex")
    response = client.post("/api/evaluations", headers=headers or HEADERS, json=body)
    assert response.status_code == 201, response.get_json()
    return response.get_json()["data"]


def test_all_evaluation_endpoints_require_login(client):
    requests = [
        ("get", "/api/evaluation-suites"), ("get", "/api/evaluation-agents"), ("get", "/api/evaluations"),
        ("post", "/api/evaluations"), ("get", "/api/evaluations/1"),
        ("delete", "/api/evaluations/1"), ("post", "/api/evaluations/1/start"),
        ("post", "/api/evaluations/1/cancel"), ("get", "/api/evaluations/1/artifacts/report.html"),
    ]
    for method, path in requests:
        response = getattr(client, method)(path)
        assert response.status_code == 401


def test_suites_are_filtered_and_hide_execution_configuration(client):
    response = client.get("/api/evaluation-suites?type=skill", headers=HEADERS)
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert [suite["id"] for suite in data] == ["skill-suite"]
    assert data[0]["available"] is True
    assert "command" not in data[0] and "envKeys" not in data[0]
    assert client.get("/api/evaluation-suites?type=unknown", headers=HEADERS).status_code == 400


def test_create_persists_authoritative_owner_target_and_snapshot(app, client):
    record = create(client, "  Actual skill run  ")
    assert record["name"] == "Actual skill run"
    assert record["objectValue"] == "/skills/skill-target"
    assert record["source"] == {"type": "local", "value": "/skills/skill-target"}
    assert record["agentId"] == "codex" and record["agentName"] == "Codex"
    assert record["createdBy"] == "alice"
    assert record["createdAt"].endswith("+00:00")
    assert record["status"] == "pending"
    assert [stage["id"] for stage in record["stages"]] == ["prepare", "execute", "grade", "report"]
    assert all(not stage["checks"] for stage in record["stages"])
    assert "suite_snapshot" not in record and "suiteSnapshot" not in record
    with app.app_context():
        saved = db.session.get(Evaluation, record["id"])
        assert saved.created_by_id == User.query.filter_by(username="alice").one().id
        assert saved.suite_snapshot["command"] == ["private-command", "internal-path"]
        assert "project_id" not in Evaluation.__table__.columns


@pytest.mark.parametrize("changes", [
    {"name": " "}, {"name": "a" * 201}, {"type": "other"},
    {"suiteId": "missing"}, {"suiteId": "cli-suite"},
    {"command": ["untrusted"]}, {"objectValue": "/etc/passwd"},
    {"createdBy": "bob"}, {"projectId": 1}, {"isDemo": True},
    {"source": {"type": "unknown", "value": "/tmp"}},
    {"source": {"type": "local", "value": " "}},
    {"agentId": " "},
])
def test_create_rejects_invalid_or_client_controlled_execution_fields(client, changes):
    body = {"name": "test", "type": "skill", "suiteId": "skill-suite",
            "source": {"type": "local", "value": "/skills/skill-target"}, "agentId": "codex", **changes}
    response = client.post("/api/evaluations", json=body, headers=HEADERS)
    assert response.status_code == 400


def test_unavailable_suite_and_broken_configuration_are_readable_errors(client, monkeypatch):
    monkeypatch.setattr(evaluation_service, "load_suites", lambda config: [{
        "id": "skill-suite", "type": "skill", "available": False,
        "unavailableReason": "服务端尚未安装 skill-up",
    }])
    response = client.post("/api/evaluations", headers=HEADERS, json={
        "name": "test", "type": "skill", "suiteId": "skill-suite",
        "source": {"type": "local", "value": "/skills/skill-target"}, "agentId": "codex",
    })
    assert response.status_code == 409
    assert "skill-up" in response.get_json()["message"]

    def broken(config):
        raise RunnerError("无法读取测评套件配置")

    monkeypatch.setattr(evaluation_service, "load_suites", broken)
    response = client.get("/api/evaluation-suites", headers=HEADERS)
    assert response.status_code == 503
    assert response.get_json()["message"] == "无法读取测评套件配置"


def test_users_cannot_read_execute_cancel_delete_or_download_each_others_runs(client):
    record = create(client)
    base = f"/api/evaluations/{record['id']}"
    assert client.get("/api/evaluations", headers=OTHER_HEADERS).get_json()["total"] == 0
    for method, path in [("get", base), ("post", base + "/start"), ("post", base + "/cancel"),
                         ("delete", base), ("get", base + "/artifacts/report.html")]:
        assert getattr(client, method)(path, headers=OTHER_HEADERS).status_code == 404
    assert client.get(base, headers=HEADERS).status_code == 200


def test_list_search_type_pagination_and_literal_wildcards(client):
    first = create(client, "alpha-100%")
    create(client, "alpha-normal")
    newest = create(client, "alpha-final")
    create(client, "other-cli", "cli")
    create(client, "other-owner", headers=OTHER_HEADERS)
    page = client.get("/api/evaluations?type=skill&keyword=alpha&page=1&page_size=2", headers=HEADERS).get_json()
    assert page["total"] == 3 and page["pageSize"] == 2
    assert len(page["data"]) == 2 and page["data"][0]["id"] == newest["id"]
    assert "stages" not in page["data"][0]
    second = client.get("/api/evaluations?type=skill&keyword=alpha&page=2&page_size=2", headers=HEADERS).get_json()
    assert [item["id"] for item in second["data"]] == [first["id"]]
    literal = client.get("/api/evaluations", query_string={"keyword": "%"}, headers=HEADERS).get_json()
    assert literal["total"] == 1 and literal["data"][0]["id"] == first["id"]
    target = client.get("/api/evaluations?keyword=skill-target", headers=HEADERS).get_json()
    assert target["total"] == 3
    for query in ("page=0", "page=oops", "page_size=101", "type=nope"):
        assert client.get("/api/evaluations?" + query, headers=HEADERS).status_code == 400


def test_queue_once_cancel_then_soft_delete(app, client):
    record = create(client)
    base = f"/api/evaluations/{record['id']}"
    started = client.post(base + "/start", headers=HEADERS)
    assert started.status_code == 202 and started.get_json()["data"]["status"] == "queued"
    assert client.post(base + "/start", headers=HEADERS).status_code == 409
    assert client.delete(base, headers=HEADERS).status_code == 409
    cancelled = client.post(base + "/cancel", headers=HEADERS).get_json()["data"]
    assert cancelled["status"] == "cancelled" and cancelled["finishedAt"]
    assert all(stage["status"] == "cancelled" for stage in cancelled["stages"])
    assert client.post(base + "/cancel", headers=HEADERS).status_code == 200
    assert client.post(base + "/start", headers=HEADERS).status_code == 409
    assert client.delete(base, headers=HEADERS).status_code == 200
    assert client.get(base, headers=HEADERS).status_code == 404
    assert client.get("/api/evaluations", headers=HEADERS).get_json()["total"] == 0
    with app.app_context():
        assert db.session.get(Evaluation, record["id"]).is_deleted is True


@pytest.mark.parametrize("status", ["pending", "queued", "running", "completed", "failed", "cancelled"])
def test_demo_records_are_visible_deletable_but_never_executable(app, client, status):
    record = create(client, "[演示] 状态预览")
    base = f"/api/evaluations/{record['id']}"
    with app.app_context():
        saved = db.session.get(Evaluation, record["id"])
        saved.is_demo = True
        saved.status = status
        db.session.commit()
    detail = client.get(base, headers=HEADERS).get_json()["data"]
    assert detail["isDemo"] is True and detail["status"] == status
    assert client.get("/api/evaluations", headers=HEADERS).get_json()["data"][0]["isDemo"] is True
    for action in ("start", "cancel"):
        response = client.post(base + "/" + action, headers=HEADERS)
        assert response.status_code == 409 and "演示" in response.get_json()["message"]
    assert client.delete(base, headers=OTHER_HEADERS).status_code == 404
    assert client.delete(base, headers=HEADERS).status_code == 200
    assert client.get(base, headers=HEADERS).status_code == 404


def test_running_cancel_requests_process_stop_without_pretending_finished(app, client):
    record = create(client)
    base = f"/api/evaluations/{record['id']}"
    with app.app_context():
        saved = db.session.get(Evaluation, record["id"])
        saved.status = "running"
        saved.worker_token = "worker"
        db.session.commit()
    response = client.post(base + "/cancel", headers=HEADERS).get_json()["data"]
    assert response["status"] == "running"
    assert response["cancelRequested"] is True
    assert response["finishedAt"] is None
    assert client.delete(base, headers=HEADERS).status_code == 409
    with app.app_context():
        saved = db.session.get(Evaluation, record["id"])
        saved.status = "cancelled"
        db.session.commit()
    assert client.delete(base, headers=HEADERS).status_code == 200


@pytest.mark.parametrize("concurrent_change", [{"status": "queued"}, {"is_deleted": True}])
def test_start_conditional_update_cannot_overwrite_concurrent_queue_or_deletion(app, client, monkeypatch, concurrent_change):
    record = create(client)
    original = evaluation_service.require_suite

    def concurrent_transition(*args, **kwargs):
        suite = original(*args, **kwargs)
        Evaluation.query.filter_by(id=record["id"]).update(concurrent_change, synchronize_session=False)
        db.session.commit()
        return suite

    monkeypatch.setattr(evaluation_service, "require_suite", concurrent_transition)
    response = client.post(f"/api/evaluations/{record['id']}/start", headers=HEADERS)
    assert response.status_code == 409
    with app.app_context():
        saved = db.session.get(Evaluation, record["id"])
        for key, value in concurrent_change.items():
            assert getattr(saved, key) == value


def test_artifacts_require_manifest_and_owner_and_download_as_attachment(app, client, tmp_path):
    record = create(client)
    directory = tmp_path / "results" / str(record["id"])
    directory.mkdir(parents=True)
    (directory / "report.html").write_text("<h1>actual report</h1>")
    (directory / "unlisted.txt").write_text("private")
    external = tmp_path / "outside.txt"
    external.write_text("outside")
    (directory / "linked.txt").symlink_to(external)
    with app.app_context():
        saved = db.session.get(Evaluation, record["id"])
        stages = deepcopy(saved.stages)
        stages[-1]["artifacts"] = [
            {"name": name, "path": name, "size": 20}
            for name in ("report.html", "linked.txt", "../../outside.txt")
        ]
        saved.stages = stages
        db.session.commit()
    base = f"/api/evaluations/{record['id']}/artifacts/"
    response = client.get(base + "report.html", headers=HEADERS)
    assert response.status_code == 200
    assert response.data == b"<h1>actual report</h1>"
    assert response.mimetype == "application/octet-stream"
    assert response.headers["Content-Disposition"].startswith("attachment;")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    for name in ("unlisted.txt", "linked.txt", "../../outside.txt"):
        assert client.get(base + name, headers=HEADERS).status_code == 404


def test_skill_requires_source_and_agent_and_agents_hide_commands(client):
    response = client.post("/api/evaluations", headers=HEADERS, json={
        "name": "test", "type": "skill", "suiteId": "skill-suite",
    })
    assert response.status_code == 400
    assert set(response.get_json()["errors"]) == {"source", "agentId"}
    agents = client.get("/api/evaluation-agents", headers=HEADERS).get_json()["data"]
    assert agents == [{"id": "codex", "name": "Codex", "available": True, "unavailableReason": ""}]


def test_skill_source_preparation_errors_are_actionable(client, monkeypatch):
    def invalid_source(*args):
        raise RunnerError("Skill 来源不在允许目录中")

    monkeypatch.setattr(evaluation_service, "prepare_skill_suite", invalid_source)
    response = client.post("/api/evaluations", headers=HEADERS, json={
        "name": "test", "type": "skill", "suiteId": "skill-suite",
        "source": {"type": "local", "value": "/restricted"}, "agentId": "codex",
    })
    assert response.status_code == 400
    assert response.get_json()["message"] == "Skill 来源不在允许目录中"


def test_migration_upgrades_existing_table_without_losing_records(app):
    with app.app_context():
        db.session.execute(text("DROP TABLE evaluations"))
        db.session.execute(text("CREATE TABLE evaluations (id INTEGER PRIMARY KEY, object_value VARCHAR(500))"))
        db.session.execute(text("INSERT INTO evaluations (id, object_value) VALUES (1, 'saved-target')"))
        db.session.commit()
        migrate_evaluation_schema()
        migrate_evaluation_schema()
        columns = {column["name"] for column in inspect(db.engine).get_columns("evaluations")}
        assert {"source", "agent_id"}.issubset(columns)
        row = db.session.execute(text("SELECT object_value, source, agent_id FROM evaluations WHERE id = 1")).one()
        assert tuple(row) == ("saved-target", "{}", None)
