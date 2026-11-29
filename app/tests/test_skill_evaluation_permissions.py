"""Upgrade existing project roles without weakening project or review boundaries."""
from flask import Flask
from flask_smorest import Api
import pytest

from app.models.base import db
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.role import Permission, Role
from app.models.user import User
from app.routes.role import role_blp
from app.routes.skill_evaluation import skill_evaluation_blp
from app.migrations.skill_evaluation_migration import migrate_skill_evaluation_schema, BUILT_IN_ROLE_ACTIONS
from app.services import skill_evaluation_service as service
from app.tests.auth_helpers import seed_session


@pytest.fixture
def app(tmp_path, monkeypatch):
    application = Flask(__name__)
    application.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'upgrade.sqlite'}",
        SQLALCHEMY_TRACK_MODIFICATIONS=False, API_TITLE="Role upgrade", API_VERSION="v1", OPENAPI_VERSION="3.0.3")
    db.init_app(application)
    api = Api(application)
    api.register_blueprint(skill_evaluation_blp)
    api.register_blueprint(role_blp)
    with application.app_context():
        db.create_all()
        legacy = Permission(name="project:read", resource="project", action="read")
        roles = [Role(name=name, is_system=1, permissions=[legacy]) for name in BUILT_IN_ROLE_ACTIONS]
        roles.append(Role(name="custom-role", is_system=0, permissions=[legacy]))
        db.session.add_all(roles + [Project(id=1, name="Allowed project"), Project(id=2, name="Other project")])
        db.session.flush()
        for role in roles:
            user = User(username=role.name, password_hash="unused", is_active=1)
            db.session.add(user)
            db.session.flush()
            db.session.add(ProjectMember(project_id=1, user_id=user.id, role_id=role.id))
        db.session.add(User(username="outsider", password_hash="unused", is_active=1))
        db.session.add(User(username="platform", password_hash="unused", is_platform_admin=True, is_active=1))
        db.session.commit()
    monkeypatch.setattr(service, "load_runtimes", lambda config=None: [])
    yield application
    with application.app_context():
        db.session.remove()
        db.engine.dispose()


def test_explicit_upgrade_resolves_all_six_denials_for_existing_project_owner(app):
    headers = seed_session(app, "owner")
    client = app.test_client(use_cookies=False)
    paths = ("overview", "skills", "suites", "plans", "runs", "runtimes")
    for path in paths:
        response = client.get(f"/api/skill-evaluation/{path}?project_id=1", headers=headers)
        assert response.status_code == 403 and response.json["reasonCode"] == "PROJECT_PERMISSION_DENIED"
    with app.app_context():
        before = {role.id: {p.name for p in role.permissions} for role in Role.query.all()}
        preview = migrate_skill_evaluation_schema(dry_run=True, grant_built_in_roles=True)
        assert len(preview["roleGrants"]) == 4
        assert Permission.query.filter_by(resource="skill_evaluation").count() == 0
        assert all("skill_evaluation:review" not in grant["permissions"] for grant in preview["roleGrants"])
        migrate_skill_evaluation_schema()  # Default remains catalog-only, with no grants.
        assert before == {role.id: {p.name for p in role.permissions} for role in Role.query.all()}
        applied = migrate_skill_evaluation_schema(grant_built_in_roles=True)
        assert applied["roleGrants"] == preview["roleGrants"]
        assert migrate_skill_evaluation_schema(grant_built_in_roles=True)["roleGrants"] == []
        for role in Role.query.all():
            assert before[role.id] <= {p.name for p in role.permissions}
        assert not any(p.resource == "skill_evaluation" for p in Role.query.filter_by(name="custom-role").one().permissions)
    for path in paths:
        response = client.get(f"/api/skill-evaluation/{path}?project_id=1", headers=headers)
        assert response.status_code == 200, response.json
    assert client.get("/api/skill-evaluation/overview?project_id=1", headers=headers).json["data"]["permissions"] == {
        "read": True, "write": True, "execute": True, "admin": True, "review": False}


def test_grants_stay_project_scoped_and_do_not_implicitly_authorize_review(app):
    with app.app_context():
        migrate_skill_evaluation_schema(grant_built_in_roles=True)
        for role_name, expected in BUILT_IN_ROLE_ACTIONS.items():
            user = User.query.filter_by(username=role_name).one()
            for action in ("read", "write", "execute", "review", "admin"):
                assert service.has_permission(user, 1, action) is (action in expected)
                assert service.has_permission(user, 2, action) is False
        assert not service.has_permission(User.query.filter_by(username="platform").one(), 1, "review")
        assert not service.has_permission(User.query.filter_by(username="outsider").one(), 1, "read")
        assert not service.has_permission(User.query.filter_by(username="custom-role").one(), 1, "read")
    client = app.test_client(use_cookies=False)
    for user in ("viewer", "outsider"):
        headers = seed_session(app, user)
        response = client.post("/api/skill-evaluation/skills?project_id=1", json={"name": "blocked"}, headers=headers)
        assert response.status_code == 403


def test_same_named_custom_role_is_never_granted(app):
    with app.app_context():
        role = Role.query.filter_by(name="owner").one()
        role.is_system = 0
        db.session.commit()
        result = migrate_skill_evaluation_schema(grant_built_in_roles=True)
        assert not any(grant["role"] == "owner" for grant in result["roleGrants"])
        assert {p.name for p in role.permissions} == {"project:read"}


def test_first_time_role_initialization_includes_skill_base_permissions(app):
    with app.app_context():
        ProjectMember.query.delete()
        for role in Role.query.all():
            role.permissions = []
            db.session.delete(role)
        db.session.flush()
        Permission.query.delete()
        db.session.commit()
    client = app.test_client(use_cookies=False)
    response = client.post("/api/roles/init", headers=seed_session(app, "platform"))
    assert response.status_code == 200 and response.json["code"] == 0
    with app.app_context():
        assert Permission.query.filter_by(resource="skill_evaluation").count() == 5
        for name, actions in BUILT_IN_ROLE_ACTIONS.items():
            role = Role.query.filter_by(name=name).one()
            assert {p.action for p in role.permissions if p.resource == "skill_evaluation"} == set(actions)


def test_one_click_first_initialization_includes_skill_base_permissions(app):
    from app.init_all import init_users
    with app.app_context():
        ProjectMember.query.delete()
        for role in Role.query.all():
            role.permissions = []
            db.session.delete(role)
        db.session.flush()
        Permission.query.delete()
        db.session.commit()
    # Invoke the actual one-click entry point's permission step against the
    # isolated test database; never run its database provisioning or AI steps.
    init_users(app)
    with app.app_context():
        assert Permission.query.filter_by(resource="skill_evaluation").count() == 5
        for name, actions in BUILT_IN_ROLE_ACTIONS.items():
            role = Role.query.filter_by(name=name).one()
            assert {p.action for p in role.permissions if p.resource == "skill_evaluation"} == set(actions)


@pytest.mark.parametrize("previously_granted", [False, True])
def test_one_click_existing_roles_are_not_automatically_granted(app, previously_granted):
    from app.init_all import init_users
    with app.app_context():
        if previously_granted:
            migrate_skill_evaluation_schema(grant_built_in_roles=True)
            owner = Role.query.filter_by(name="owner").one()
            owner.permissions = [permission for permission in owner.permissions
                                 if permission.name != "skill_evaluation:read"]
            db.session.commit()
        before = {role.id: {p.name for p in role.permissions} for role in Role.query.all()}
        permissions_before = {permission.id for permission in Permission.query.all()}
    init_users(app)
    with app.app_context():
        assert before == {role.id: {p.name for p in role.permissions} for role in Role.query.all()}
        assert permissions_before == {permission.id for permission in Permission.query.all()}
