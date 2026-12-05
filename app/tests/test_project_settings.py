"""Project settings contracts on real authenticated sessions and enforced FKs."""
import pytest
from flask import Flask
from flask_smorest import Api as RestApi
from sqlalchemy import event, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.models.base import db
from app.models.api import Api
from app.models.automation import AutomationTask
from app.models.bug import Bug
from app.models.env_variable import Environment, EnvironmentVariable, GlobalParam, GlobalVariable, PrefixUrl
from app.models.file_asset import FileAsset
from app.models.operation_log import OperationLog
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.project_settings import ProjectSettings
from app.models.requirement import Requirement
from app.models.role import Permission, Role
from app.models.test_case import TestCaseManagement as ManagedCase
from app.models.user import User
from app.routes.project import project_blp
from app.routes.environment import environment_blp
from app.services.auth import init_auth
from app.services.auth.session import activate_policy
from app.services.project_settings import DEFAULT_SETTINGS, get_project_settings
from app.tests.auth_helpers import seed_session

BASE = "/api/projects/1/settings"


@pytest.fixture
def app(tmp_path):
    app = Flask(__name__)
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'settings.sqlite'}",
                      SQLALCHEMY_TRACK_MODIFICATIONS=False, API_TITLE="Settings tests", API_VERSION="v1",
                      OPENAPI_VERSION="3.0.3", AUTH_MODE="local", AUTH_COOKIE_SECURE=False)
    db.init_app(app)
    api = RestApi(app)
    api.register_blueprint(project_blp)
    api.register_blueprint(environment_blp)
    init_auth(app)
    with app.app_context():
        event.listen(db.engine, "connect", lambda connection, _: connection.execute("PRAGMA foreign_keys = ON"))
        db.create_all()
        permissions = [Permission(name=f"project:{action}", resource="project", action=action)
                       for action in ("read", "create", "update", "delete", "manage_member")]
        db.session.add_all([
            Role(id=1, name="owner", permissions=permissions),
            Role(id=2, name="member", permissions=permissions[:3]),
            Role(id=3, name="viewer", permissions=permissions[:1]),
            Role(id=4, name="admin", permissions=permissions),
            User(id=1, username="owner"), User(id=2, username="member"), User(id=3, username="viewer"),
            User(id=4, username="outside"), User(id=5, username="platform", is_platform_admin=True),
            User(id=6, username="project_admin"),
            Project(id=1, name="Visible project", description="Original description"),
            Project(id=2, name="Private project"),
        ])
        db.session.flush()
        db.session.add_all([
            ProjectMember(project_id=1, user_id=1, role_id=1),
            ProjectMember(project_id=1, user_id=2, role_id=2),
            ProjectMember(project_id=1, user_id=3, role_id=3),
            ProjectMember(project_id=1, user_id=6, role_id=4),
            ProjectMember(project_id=2, user_id=4, role_id=1),
            Environment(id=1, project_id=1, name="Development"),
            Environment(id=2, project_id=1, name="Staging"),
            Environment(id=3, project_id=2, name="Private environment"),
            Api(id=1, project_id=1, name="Visible API", path="/health"),
            Api(id=2, project_id=2, name="Private API", path="/private"),
            Requirement(id=1, project_id=1, creator_id=1, title="Visible requirement", req_number="ATP000001"),
            Requirement(id=2, project_id=2, creator_id=4, title="Private requirement", req_number="ATP000002"),
            Bug(id=1, project_id=1, title="Visible bug", reporter_id=1),
            ManagedCase(id=1, project_id=1, title="Visible case", case_no="TC-1"),
        ])
        db.session.flush()
        db.session.add_all([
            PrefixUrl(id=1, environment_id=1, url="https://example.test"),
            EnvironmentVariable(project_id=1, environment_id=1, name="base", value="sample"),
            GlobalVariable(project_id=1, name="tenant", value="sample"),
            GlobalParam(project_id=1, name="Accept", value="application/json"),
        ])
        db.session.commit()
        activate_policy()
    app.config["HEADERS"] = {name: seed_session(app, name) for name in
                             ("owner", "member", "viewer", "outside", "platform", "project_admin")}
    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


@pytest.fixture
def client(app):
    client = app.test_client(use_cookies=False)
    headers = app.config["HEADERS"]["owner"]
    client.environ_base.update(HTTP_COOKIE=headers["Cookie"], HTTP_X_CSRF_TOKEN=headers["X-CSRF-Token"],
                               HTTP_ORIGIN="http://localhost")
    return client


def read(client, **kwargs):
    response = client.get(BASE, **kwargs)
    assert response.status_code == 200, response.json
    return response.json["data"]


def save(client, **values):
    response = client.put(BASE, json={"revision": read(client)["settings"]["revision"], **values})
    assert response.status_code == 200, response.json
    return response.json["data"]


def snapshot():
    models = (Project, ProjectSettings, ProjectMember, Api, Bug, Requirement, ManagedCase, Environment,
              EnvironmentVariable, GlobalVariable, GlobalParam, PrefixUrl, OperationLog, AutomationTask, FileAsset)
    return {model.__tablename__: db.session.execute(select(model.__table__)).all() for model in models}


def test_get_is_scoped_read_only_and_returns_effective_defaults(app, client):
    data = read(client)
    assert data["settings"] == {"revision": 0, **DEFAULT_SETTINGS}
    assert data["stats"] == {"apis": 1, "requirements": 1, "bugs": 1, "test_cases": 1, "members": 4, "environments": 2}
    assert data["environments"] == [{"id": 1, "name": "Development"}, {"id": 2, "name": "Staging"}]
    assert data["permissions"] == {"manage": True, "delete": True}
    assert data["project"]["name"] == "Visible project"
    with app.app_context():
        assert ProjectSettings.query.count() == 0
        assert OperationLog.query.count() == 0
    assert client.get("/api/projects/2/settings").status_code == 403
    assert client.get("/api/projects/999/settings").status_code == 404
    assert client.get(BASE, headers={"Cookie": ""}).status_code == 401


def test_metadata_preferences_and_status_are_atomic_persistent_and_audited(app, client):
    data = save(client, name="  Renamed project  ", description="A test project", settings={
        "icon": "connection", "color": "#ABCDEF", "default_environment_id": 1,
        "request_timeout": 45, "follow_redirects": True,
    })
    assert data["settings"] == {"revision": 1, "icon": "connection", "color": "#abcdef",
                                "default_environment_id": 1, "request_timeout": 45, "follow_redirects": True}
    assert read(client) == data
    data = save(client, status=0)
    assert data["project"]["name"] == "Renamed project"
    assert data["project"]["status"] == 0 and data["settings"]["revision"] == 2
    assert data["settings"]["request_timeout"] == 45
    assert save(client, status=1)["project"]["status"] == 1
    with app.app_context():
        assert get_project_settings(1) == read(client)["settings"]
        assert OperationLog.query.filter_by(project_id=1, target_type="project_settings").count() == 3
        assert db.session.get(Project, 2).name == "Private project"


@pytest.mark.parametrize("user", ["member", "viewer"])
def test_only_managers_can_save_or_use_legacy_update(app, client, user):
    headers = app.config["HEADERS"][user]
    assert client.get(BASE, headers=headers).status_code == 403
    assert client.put(BASE, json={"revision": 0, "name": "Blocked name"}, headers=headers).status_code == 403
    assert client.put("/api/projects/1", json={"name": "Blocked name"}, headers=headers).status_code == 403
    assert client.delete("/api/projects/1", headers=headers).status_code == 403
    assert read(client)["settings"]["revision"] == 0


def test_platform_admin_and_legacy_writer_advance_shared_revision(app, client):
    headers = app.config["HEADERS"]["platform"]
    assert client.get(BASE, headers=headers).status_code == 403
    assert client.put("/api/projects/1", json={"id": 1, "name": "Legacy rename", "description": None}, headers=headers).status_code == 200
    assert read(client)["settings"]["revision"] == 1
    assert read(client)["project"]["description"] == ""
    stale = client.put(BASE, json={"revision": 0, "settings": {"icon": "box"}})
    assert stale.status_code == 409
    assert read(client)["project"]["name"] == "Legacy rename"


def test_project_list_returns_saved_appearance_and_defaults_without_extra_projects(client):
    projects = client.get("/api/projects").json["data"]
    assert len(projects) == 1
    assert projects[0]["icon"] == "folder" and projects[0]["color"] == "#6366f1"
    assert projects[0]["can_manage_settings"] is True
    save(client, settings={"icon": "lightning", "color": "#12ab45"})
    projects = client.get("/api/projects").json["data"]
    assert projects[0]["icon"] == "lightning" and projects[0]["color"] == "#12ab45"


@pytest.mark.parametrize("user", ["member", "viewer", "project_admin", "platform", "outside"])
def test_settings_require_current_project_owner_even_for_privileged_users(app, client, user):
    headers = app.config["HEADERS"][user]
    with app.app_context():
        before = snapshot()
    response = client.get(BASE, headers=headers)
    assert response.status_code == 403
    assert "data" not in response.json
    response = client.put(BASE, json={"revision": 0, "settings": {"request_timeout": 90}}, headers=headers)
    assert response.status_code == 403
    with app.app_context():
        assert snapshot() == before


@pytest.mark.parametrize("user,can_manage", [
    ("owner", True), ("member", False), ("viewer", False), ("project_admin", False), ("platform", False),
])
def test_project_readers_receive_only_minimal_execution_context(app, client, user, can_manage):
    save(client, settings={"default_environment_id": 2, "request_timeout": 45, "follow_redirects": True})
    headers = app.config["HEADERS"][user]
    response = client.get("/api/projects/1/context", headers=headers)
    assert response.status_code == 200, response.json
    assert response.json["data"] == {"can_manage_settings": can_manage, "default_environment_id": 2}
    projects = client.get("/api/projects", headers=headers).json["data"]
    assert next(project for project in projects if project["id"] == 1)["can_manage_settings"] is can_manage
    if user == "platform":
        assert all(project["can_manage_settings"] is False for project in projects)


def test_context_has_project_read_boundaries_and_read_only_defaults(app, client):
    response = client.get("/api/projects/1/context")
    assert response.json["data"] == {"can_manage_settings": True, "default_environment_id": None}
    assert client.get("/api/projects/2/context").status_code == 403
    assert client.get("/api/projects/999/context").status_code == 404
    assert client.get("/api/projects/1/context", headers={"Cookie": ""}).status_code == 401
    with app.app_context():
        assert ProjectSettings.query.count() == 0
        assert OperationLog.query.count() == 0


def test_platform_admin_with_actual_owner_membership_can_manage_only_owned_project_settings(app, client):
    with app.app_context():
        db.session.add(ProjectMember(project_id=1, user_id=5, role_id=1))
        db.session.commit()
    headers = app.config["HEADERS"]["platform"]
    assert client.get(BASE, headers=headers).status_code == 200
    response = client.put(BASE, json={"revision": 0, "settings": {"request_timeout": 75}}, headers=headers)
    assert response.status_code == 200, response.json
    assert response.json["data"]["settings"]["request_timeout"] == 75
    assert client.get("/api/projects/1/context", headers=headers).json["data"]["can_manage_settings"] is True
    projects = {project["id"]: project for project in client.get("/api/projects", headers=headers).json["data"]}
    assert projects[1]["role"] == "platform_admin"
    assert projects[1]["can_manage_settings"] is True and projects[2]["can_manage_settings"] is False
    assert client.get("/api/projects/2/settings", headers=headers).status_code == 403
    assert client.put("/api/projects/2/settings", json={"revision": 0, "name": "Blocked"}, headers=headers).status_code == 403


def test_ownership_in_another_project_does_not_grant_settings_access(app, client):
    with app.app_context():
        db.session.add(ProjectMember(project_id=1, user_id=4, role_id=3))
        db.session.commit()
    headers = app.config["HEADERS"]["outside"]
    assert client.get("/api/projects/1/context", headers=headers).json["data"]["can_manage_settings"] is False
    assert client.get(BASE, headers=headers).status_code == 403
    assert client.put(BASE, json={"revision": 0, "name": "Blocked"}, headers=headers).status_code == 403
    assert client.get("/api/projects/2/settings", headers=headers).status_code == 200
    projects = {project["id"]: project for project in client.get("/api/projects", headers=headers).json["data"]}
    assert projects[1]["can_manage_settings"] is False and projects[2]["can_manage_settings"] is True


@pytest.mark.parametrize("values", [
    {"name": "x"}, {"name": " " * 5}, {"name": "x" * 101}, {"name": 123}, {"description": "x" * 2001},
    {"description": None}, {"status": 2}, {"status": True}, {"status": "1"}, {"unknown": True},
    {"revision": True}, {"revision": "0"}, {"revision": -1}, {"settings": None}, {"settings": []},
    {"settings": {"icon": "image"}}, {"settings": {"color": "red"}}, {"settings": {"color": "#fff"}},
    {"settings": {"color": "#ffffff\n"}},
    {"settings": {"request_timeout": 0}}, {"settings": {"request_timeout": 301}},
    {"settings": {"request_timeout": 1.2}}, {"settings": {"request_timeout": True}},
    {"settings": {"request_timeout": "30"}}, {"settings": {"follow_redirects": "true"}},
    {"settings": {"follow_redirects": 1}}, {"settings": {"arbitrary_flag": True}},
    {"settings": {"default_environment_id": 0}}, {"settings": {"default_environment_id": True}},
    {"settings": {"default_environment_id": 999}},
])
def test_invalid_payloads_do_not_change_project_or_create_settings(app, client, values):
    with app.app_context():
        before = snapshot()
    response = client.put(BASE, json={"revision": 0, **values})
    assert response.status_code == 400, response.json
    with app.app_context():
        assert snapshot() == before


def test_duplicate_names_invalid_body_missing_version_and_cross_project_env_are_rejected(client):
    assert client.put(BASE, json={"revision": 0, "name": "Private project"}).status_code == 409
    assert client.put(BASE, json=[]).status_code == 400
    assert client.put(BASE, json={"name": "No revision"}).status_code == 428
    assert client.put(BASE, json={"revision": 0, "name": "No leak", "settings": {"default_environment_id": 3}}).status_code == 403
    assert client.put(BASE, json={"project_id": 2, "revision": 0}).status_code == 403
    assert read(client)["project"]["name"] == "Visible project"


def test_partial_updates_preserve_settings_and_stale_writes_cannot_overwrite(app, client):
    saved = save(client, settings={"icon": "flag", "request_timeout": 60})
    revision = saved["settings"]["revision"]
    next_data = save(client, description="Only metadata")
    assert next_data["settings"]["icon"] == "flag" and next_data["settings"]["request_timeout"] == 60
    assert client.put(BASE, json={"revision": revision, "name": "Stale", "settings": {"icon": "box"}}).status_code == 409
    assert read(client) == next_data
    with app.app_context():
        a, b = Session(db.engine), Session(db.engine)
        try:
            first, second = a.get(ProjectSettings, 1), b.get(ProjectSettings, 1)
            first.request_timeout = 70
            a.commit()
            second.request_timeout = 80
            with pytest.raises(StaleDataError):
                b.commit()
            b.rollback()
        finally:
            a.close()
            b.close()


def test_deleted_environment_falls_back_to_none(app, client):
    save(client, settings={"default_environment_id": 2})
    with app.app_context():
        db.session.delete(db.session.get(Environment, 2))
        db.session.commit()
        assert get_project_settings(1)["default_environment_id"] is None
    assert read(client)["settings"]["default_environment_id"] is None


def test_environment_delete_removes_owned_variables_without_promoting_them_to_global_scope(app, client):
    save(client, settings={"default_environment_id": 1})
    with app.app_context():
        db.session.add_all([
            EnvironmentVariable(project_id=1, environment_id=2, name="staging_only", value="keep"),
            EnvironmentVariable(project_id=1, environment_id=None, name="legacy_global", value="keep"),
            EnvironmentVariable(project_id=2, environment_id=3, name="private_only", value="keep"),
        ])
        db.session.get(Api, 1).prefix_url_id = 1
        db.session.commit()
        global_before = db.session.execute(select(GlobalVariable.__table__)).all()
        headers_before = db.session.execute(select(GlobalParam.__table__)).all()
    response = client.delete("/api/projects/1/environments/1")
    assert response.status_code == 200, response.json
    assert read(client)["settings"]["default_environment_id"] is None
    with app.app_context():
        assert db.session.get(Environment, 1) is None
        assert EnvironmentVariable.query.filter_by(project_id=1, name="base").count() == 0
        assert {(row.project_id, row.environment_id, row.name) for row in EnvironmentVariable.query.all()} == {
            (1, 2, "staging_only"), (1, None, "legacy_global"), (2, 3, "private_only"),
        }
        assert db.session.execute(select(GlobalVariable.__table__)).all() == global_before
        assert db.session.execute(select(GlobalParam.__table__)).all() == headers_before
        assert db.session.get(Api, 1).prefix_url_id is None
        assert db.session.get(Environment, 2) is not None and db.session.get(Environment, 3) is not None
        assert get_project_settings(1)["default_environment_id"] is None
        assert db.session.execute(db.text("PRAGMA foreign_key_check")).all() == []


@pytest.mark.parametrize("reference", ["variable", "settings", "prefix", "automation"])
def test_environment_delete_preserves_all_data_when_references_prevent_safe_cleanup(app, client, reference):
    save(client, settings={"default_environment_id": 1})
    with app.app_context():
        if reference == "variable":
            db.session.add(EnvironmentVariable(project_id=2, environment_id=1, name="foreign_reference", value="keep"))
        elif reference == "settings":
            db.session.add(ProjectSettings(project_id=2, default_environment_id=1))
        elif reference == "prefix":
            db.session.get(Api, 2).prefix_url_id = 1
        else:
            db.session.add(AutomationTask(project_id=1, task_no="AT-1-0001", name="Referenced environment", environment_id=1))
        db.session.commit()
        before = snapshot()
    response = client.delete("/api/projects/1/environments/1")
    assert response.status_code == 409, response.json
    with app.app_context():
        assert snapshot() == before
        assert db.session.execute(db.text("PRAGMA foreign_key_check")).all() == []


def test_delete_cleans_settings_and_environment_resources_without_affecting_other_project(app, client):
    save(client, settings={"default_environment_id": 1})
    response = client.delete("/api/projects/1")
    assert response.status_code == 200, response.json
    with app.app_context():
        for model in (ProjectSettings, Environment, EnvironmentVariable, GlobalVariable, GlobalParam, ProjectMember,
                      Api, Requirement, Bug, ManagedCase, OperationLog):
            assert model.query.filter_by(project_id=1).count() == 0
        assert PrefixUrl.query.count() == 0
        assert db.session.get(Project, 1) is None
        assert db.session.get(Project, 2).name == "Private project"
        assert db.session.get(Environment, 3).name == "Private environment"
        assert db.session.execute(db.text("PRAGMA foreign_key_check")).all() == []


@pytest.mark.parametrize("kind", ["automation", "file"])
def test_delete_refuses_unsupported_dependencies_and_preserves_every_resource(app, client, kind):
    save(client, settings={"default_environment_id": 1})
    with app.app_context():
        if kind == "automation":
            db.session.add(AutomationTask(project_id=1, task_no="AT-1-0001", name="Existing automation"))
        else:
            db.session.add(FileAsset(id="a" * 32, owner_id=1, project_id=1, name="evidence.txt", size=1,
                                     sha256="b" * 64, content_type="text/plain", purpose="attachment", storage_key="sample"))
        db.session.commit()
        before = snapshot()
    response = client.delete("/api/projects/1")
    assert response.status_code == 409, response.json
    assert "自动化任务" in response.json["message"] if kind == "automation" else "项目文件" in response.json["message"]
    with app.app_context():
        assert snapshot() == before


def test_delete_rolls_back_settings_and_all_resources_after_final_failure(app, client):
    save(client, settings={"default_environment_id": 1})
    with app.app_context():
        before, engine = snapshot(), db.engine

    def fail_delete(_, __, statement, *args):
        if statement.lower().startswith("delete from projects"):
            raise RuntimeError("simulated storage failure")

    event.listen(engine, "before_cursor_execute", fail_delete)
    try:
        assert client.delete("/api/projects/1").status_code == 500
    finally:
        event.remove(engine, "before_cursor_execute", fail_delete)
    with app.app_context():
        assert snapshot() == before
        assert db.session.execute(db.text("PRAGMA foreign_key_check")).all() == []
