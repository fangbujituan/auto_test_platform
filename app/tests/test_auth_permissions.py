"""Exercise project and platform boundaries through real database sessions."""
from datetime import date, datetime
from http.cookies import SimpleCookie
from types import SimpleNamespace

from flask import Flask, jsonify
from flask_smorest import Api as OpenApi
import pytest

from app.models.base import db
from app.models.user import User
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.role import Role, Permission
from app.models.case import TestCase as ApiCase
from app.models.result import TestResult as ApiResult
from app.models.test_case import TestCaseManagement as ManagedCase
from app.models.automation import AutomationTask, TaskExecution
from app.models.api import Api
from app.models.api_folder import ApiFolder
from app.models.ai_provider import AIProviderConfig
from app.models.sprint import Sprint
from app.models.requirement import Requirement
from app.models.operation_log import OperationLog
from app.routes.case import case_blp
from app.routes.execute import execute_blp
from app.routes.result import result_blp
from app.routes.project import project_blp
from app.routes.project_member import member_blp
from app.routes.test_case import test_case_blp
from app.routes.automation import automation_blp, automation_exec_blp
from app.routes.execution_history import execution_history_blp
from app.routes.sprint import sprint_blp
from app.routes.requirement import requirement_blp, tag_blp, operation_log_blp
from app.routes.ai_provider import ai_provider_blp
from app.routes.api import api_blp
from app.routes.dashboard import dashboard_blp
from app.routes.quality_dashboard import quality_dashboard_blp
from app.routes.api_engine import host_error
from app.routes.webhook import webhook_blp
from app.services import api_engine_host as host
from app.services.auth import init_auth
from app.services.auth.session import activate_policy, create_session, SESSION_COOKIE
from app.utils.permission import is_admin


@pytest.fixture
def app(tmp_path):
    app = Flask("permission-test")
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'permissions.sqlite'}",
                      SQLALCHEMY_TRACK_MODIFICATIONS=False, API_TITLE="Permissions",
                      API_VERSION="v1", OPENAPI_VERSION="3.0.3", AUTH_MODE="local",
                      AUTH_COOKIE_SECURE=False, AUTH_SESSION_EPOCH=1)
    db.init_app(app)
    api = OpenApi(app)
    for blueprint in (case_blp, execute_blp, result_blp, project_blp, member_blp, test_case_blp,
                      automation_blp, automation_exec_blp, execution_history_blp, sprint_blp,
                      requirement_blp, tag_blp, operation_log_blp, ai_provider_blp, api_blp,
                      dashboard_blp, quality_dashboard_blp, webhook_blp):
        api.register_blueprint(blueprint)
    app.register_error_handler(host.HostError, host_error)
    init_auth(app)
    with app.app_context():
        db.create_all()
        permissions = [Permission(name=f"{resource}:{action}", resource=resource, action=action)
                       for resource, actions in {
                           "project": ("read", "create", "update", "delete", "manage_member"),
                           "case": ("read", "create", "update", "delete"),
                           "test_case": ("read", "create", "update", "delete"),
                           "automation": ("read", "create", "update", "delete", "execute"),
                           "execute": ("run", "read"),
                       }.items() for action in actions]
        owner = Role(id=1, name="admin", permissions=permissions)
        viewer = Role(id=2, name="viewer", permissions=[p for p in permissions if p.action == "read"])
        no_access = Role(id=3, name="no-access")
        db.session.add_all([owner, viewer, no_access,
                           User(id=1, username="alice", password_hash="unused"),
                           User(id=2, username="bob", password_hash="unused"),
                           User(id=3, username="platform", password_hash="unused", is_platform_admin=True),
                           User(id=4, username="viewer", password_hash="unused"),
                           User(id=5, username="blocked-role", password_hash="unused"),
                           Project(id=1, name="Visible"), Project(id=2, name="Private")])
        db.session.flush()
        db.session.add_all([ProjectMember(id=1, project_id=1, user_id=1, role_id=1),
                           ProjectMember(id=2, project_id=2, user_id=2, role_id=1),
                           ProjectMember(id=3, project_id=1, user_id=4, role_id=2),
                           ProjectMember(id=4, project_id=1, user_id=5, role_id=3)])
        for project_id in (1, 2):
            db.session.add_all([
                ApiCase(id=project_id, project_id=project_id, name=f"API case {project_id}", url="https://example.test"),
                ManagedCase(id=project_id, project_id=project_id, case_no=f"TC-{project_id}", title=f"Case {project_id}"),
                AutomationTask(id=project_id, project_id=project_id, name=f"Task {project_id}", task_no=f"AT-{project_id}"),
                ApiFolder(id=project_id, project_id=project_id, name=f"Folder {project_id}"),
                Api(id=project_id, project_id=project_id, name=f"API {project_id}", path="/test"),
                Sprint(id=project_id, project_id=project_id, name=f"Sprint {project_id}", creator_id=project_id,
                       start_date=date(2026, 11, 1), end_date=date(2026, 11, 30)),
                Requirement(id=project_id, project_id=project_id, title=f"Requirement {project_id}",
                            req_number=f"ATP-{project_id}", creator_id=project_id),
                OperationLog(project_id=project_id, api_name="test", action="create", operator_id=project_id),
            ])
        db.session.flush()
        db.session.add_all([ApiResult(case_id=1, status="passed", created_at=datetime(2026, 11, 28)),
                           ApiResult(case_id=2, status="failed", created_at=datetime(2026, 11, 28)),
                           TaskExecution(id=1, task_id=1, status="completed"),
                           TaskExecution(id=2, task_id=2, status="completed"),
                           AIProviderConfig(id=1, name="Existing", provider_type="openai", base_url="https://example.test", model_name="test")])
        db.session.commit()
        activate_policy()
    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def authenticated(app, user_id=1):
    client = app.test_client()
    with app.test_request_context():
        response = jsonify(code=0)
        session = create_session(db.session.get(User, user_id), response)
        csrf = session.csrf_token
        cookies = SimpleCookie()
        for value in response.headers.getlist("Set-Cookie"):
            cookies.load(value)
        client.set_cookie(SESSION_COOKIE, cookies[SESSION_COOKIE].value)
    client.environ_base.update(HTTP_X_CSRF_TOKEN=csrf, HTTP_ORIGIN="http://localhost")
    return client


def test_forged_identity_headers_do_not_authenticate(app):
    response = app.test_client().get("/api/cases", headers={"Authorization": "Bearer mock_token", "X-Username": "alice"})
    assert response.status_code == 401


@pytest.mark.parametrize("path", [
    "/api/cases/2", "/api/test-cases/2", "/api/sprints/2", "/api/requirements/2",
    "/api/project-members/2", "/api/automations/2/executions", "/api/executions/2",
    "/api/results/2", "/api/dashboard/quality/execution/trend?project_id=2",
])
def test_project_admin_cannot_read_another_project(app, path):
    assert authenticated(app).get(path).status_code == 403


@pytest.mark.parametrize("method,path,payload", [
    ("post", "/api/cases", {"project_id": 2, "name": "blocked", "url": "https://example.test"}),
    ("put", "/api/test-cases/2", {"title": "blocked"}),
    ("delete", "/api/cases/2", None),
    ("post", "/api/execute/case/2", {}),
    ("post", "/api/execute/batch", {"case_ids": [1, 2]}),
    ("post", "/api/automations/2/execute", {}),
    ("post", "/api/automations/2/cancel", {}),
    ("put", "/api/project-members/detail/2", {"role": "viewer"}),
    ("delete", "/api/project-members/detail/2", None),
])
def test_project_admin_cannot_write_or_execute_other_project(app, method, path, payload):
    assert getattr(authenticated(app), method)(path, json=payload).status_code == 403
    with app.app_context():
        assert db.session.get(ApiCase, 2) is not None
        assert db.session.get(ManagedCase, 2).title == "Case 2"
        assert db.session.get(ProjectMember, 2).role_id == 1


def test_other_project_permission_does_not_upgrade_viewer(app):
    with app.app_context():
        # Alice has all permissions in project 1, but read-only in project 2.
        db.session.add(ProjectMember(project_id=2, user_id=1, role_id=2))
        db.session.commit()
    client = authenticated(app)
    assert client.get("/api/test-cases/2").status_code == 200
    assert client.put("/api/test-cases/2", json={"title": "blocked"}).status_code == 403
    assert client.post("/api/automations/2/execute", json={}).status_code == 403


def test_actual_owner_wins_over_spoofed_project_id(app):
    client = authenticated(app)
    assert client.get("/api/test-cases/2?project_id=1").status_code == 403
    assert client.get("/api/projects/1/automations/2").status_code == 404
    assert client.get("/api/projects/1/apis/2").status_code == 404
    assert client.get("/api/sprints?project_id=2", json={"project_id": 1}).status_code == 403
    assert client.get("/api/test-cases?project_id=2", json={"project_id": 1}).status_code == 403


def test_project_lists_and_aggregates_are_filtered(app):
    client = authenticated(app)
    assert [row["id"] for row in client.get("/api/projects").json["data"]] == [1]
    assert [row["id"] for row in client.get("/api/cases").json["data"]] == [1]
    assert [row["id"] for row in client.get("/api/test-cases").json["items"]] == [1]
    assert client.get("/api/operation-logs").json["data"]["total"] == 1
    assert client.get("/api/dashboard/stats").json["data"]["project_count"] == 1
    assert client.get("/api/dashboard/overview").json["data"]["stats"]["project_count"] == 1
    trend = client.get("/api/dashboard/quality/execution/trend?start_date=2026-11-28&end_date=2026-11-28")
    assert trend.json["data"]["items"][0]["total"] == 1
    assert trend.json["data"]["items"][0]["passed"] == 1


def test_membership_without_read_permission_has_no_visible_data(app):
    client = authenticated(app, 5)
    assert client.get("/api/projects").json["data"] == []
    assert client.get("/api/cases").json["data"] == []
    assert client.get("/api/dashboard/overview").json["data"]["stats"]["project_count"] == 0


def test_platform_admin_is_explicit_and_project_admin_cannot_manage_global_settings(app):
    client = authenticated(app)
    assert client.delete("/api/ai/providers/1").status_code == 403
    with app.app_context():
        assert not is_admin(1)
        assert is_admin(3)
        assert db.session.get(AIProviderConfig, 1) is not None
    platform = authenticated(app, 3)
    assert len(platform.get("/api/projects").json["data"]) == 2
    assert platform.get("/api/cases/2").status_code == 200
    assert platform.get("/api/automations/2/executions").status_code == 200
    assert platform.put("/api/project-members/detail/2", json={"role": "viewer"}).status_code == 200
    assert platform.delete("/api/ai/providers/1").status_code == 200


def test_allowed_case_write_and_viewer_denial(app):
    client = authenticated(app)
    assert client.put("/api/cases/1", json={"name": "Changed"}).status_code == 200
    assert authenticated(app, 4).put("/api/cases/1", json={"name": "Blocked"}).status_code == 403
    with app.app_context():
        assert db.session.get(ApiCase, 1).name == "Changed"


def test_cross_project_relationship_writes_are_rejected(app):
    client = authenticated(app)
    assert client.put("/api/projects/1/apis/1", json={"folder_id": 2}).status_code == 403
    assert client.put("/api/requirements/1", json={"sprint_id": 2}).status_code == 403
    with app.app_context():
        assert db.session.get(Api, 1).folder_id is None
        assert db.session.get(Requirement, 1).sprint_id is None


def test_disabled_user_existing_cookie_is_rejected(app):
    client = authenticated(app)
    with app.app_context():
        db.session.get(User, 1).is_active = 0
        db.session.commit()
    assert client.get("/api/cases/1").status_code == 401


def test_webhook_uses_task_credentials_without_browser_session_or_csrf(app, monkeypatch):
    import app.routes.webhook as webhook
    calls = []
    record = SimpleNamespace(state="queued", to_dict=lambda **kwargs: {"id": "test-run"})
    monkeypatch.setattr(webhook.executor, "submit_task", lambda task_id, **kwargs: (calls.append((task_id, kwargs)) or (record, True)))
    with app.app_context():
        db.session.get(AutomationTask, 1).webhook_token = "scoped-test-token"
        db.session.commit()
    client = app.test_client()
    assert client.post("/api/webhooks/invalid", json={"execution_version": "2.0"}).status_code == 401
    response = client.post("/api/webhooks/scoped-test-token", json={"execution_version": "2.0"})
    assert response.status_code == 202, response.json
    assert calls == [(1, {"trigger_source": "webhook", "actor_key": "webhook:1", "idempotency_key": None})]
