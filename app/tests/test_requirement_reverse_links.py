"""Reverse requirement links preserve typed identity and both read boundaries."""
import pytest

from app.models.base import db
from app.models.bug import Bug
from app.models.case import TestCase as ApiCase
from app.models.project_member import ProjectMember
from app.models.requirement import Requirement
from app.models.requirement_collaboration import RequirementRelation
from app.models.role import Permission, Role
from app.models.test_case import TestCaseManagement as ManagedCase
from app.models.user import User
from app.routes.bug import bug_blp
from app.routes.case import case_blp
from app.routes.requirement_links import requirement_links_blp
from app.routes.test_case import test_case_blp
from app.tests.auth_helpers import seed_session
from app.tests.test_requirement_workbench import app, client


@pytest.fixture(autouse=True)
def reverse_link_routes(app):
    for blueprint in (requirement_links_blp, test_case_blp, case_blp, bug_blp):
        app.register_blueprint(blueprint)


@pytest.fixture
def linked_targets(app):
    with app.app_context():
        case_read = Permission(name="test_case:read", resource="test_case", action="read")
        permissions = [case_read, Permission(name="test_case:delete", resource="test_case", action="delete"),
                       Permission(name="case:read", resource="case", action="read"),
                       Permission(name="case:delete", resource="case", action="delete")]
        owner_role = db.session.get(Role, 1)
        owner_role.permissions.extend(permissions)
        db.session.add_all([Role(id=3, name="case-only", permissions=[case_read]), User(id=6, username="case-only"),
            ProjectMember(project_id=1, user_id=6, role_id=3), ProjectMember(project_id=2, user_id=1, role_id=1),
            ManagedCase(id=11, project_id=1, title="Managed", case_no="TC-11"),
            ApiCase(id=11, project_id=1, name="API", url="https://example.invalid", headers={"Authorization":"secret"}),
            Bug(id=11, project_id=1, title="Bug", reporter_id=1),
            ManagedCase(id=12, project_id=1, title="No links", case_no="TC-12")])
        db.session.flush()
        for kind, identifiers in (("managed", (1, 2, 3, 7)), ("api", (4,)), ("bugs", (5,))):
            for identifier in identifiers:
                db.session.add(RequirementRelation(requirement_id=identifier, kind=kind, target_id=11, creator_id=1))
        db.session.commit()
    return seed_session(app, "case-only")


def endpoint(kind="managed", identifier=11):
    return f"/api/requirement-links/{kind}/{identifier}"


def test_reverse_links_paginate_all_requirements_and_keep_typed_id_namespaces(client, linked_targets):
    first = client.get(endpoint(), query_string={"project_id":1,"per_page":2})
    assert first.status_code == 200, first.json
    data = first.json["data"]
    assert data["total"] == 3 and data["pages"] == 2
    assert [row["id"] for row in data["items"]] == [3, 2]
    assert data["target"] == {"kind":"managed","id":11,"project_id":1}
    assert client.get(endpoint(), query_string={"project_id":1,"per_page":2,"page":2}).json["data"]["items"][0]["id"] == 1
    assert [row["id"] for row in client.get(endpoint("api"), query_string={"project_id":1}).json["data"]["items"]] == [4]
    assert [row["id"] for row in client.get(endpoint("bugs"), query_string={"project_id":1}).json["data"]["items"]] == [5]
    assert "description" not in data["items"][0] and "secret" not in first.text


def test_reverse_links_require_both_target_and_requirement_read_permissions(app, client, linked_targets):
    anonymous = app.test_client(use_cookies=False)
    assert anonymous.get(endpoint(), query_string={"project_id":1}).status_code == 401
    for kind in ("managed", "api"):
        assert anonymous.get(endpoint(kind), query_string={"project_id":1}, headers=app.config["VIEWER_HEADERS"]).status_code == 403
    assert anonymous.get(endpoint(), query_string={"project_id":1}, headers=linked_targets).status_code == 403
    assert anonymous.get(endpoint("bugs"), query_string={"project_id":1}, headers=app.config["VIEWER_HEADERS"]).status_code == 200


def test_reverse_links_reject_cross_project_targets_even_for_a_two_project_reader(client, linked_targets):
    for kind in ("managed", "api", "bugs"):
        response = client.get(endpoint(kind), query_string={"project_id":2})
        assert response.status_code == 404 and "Requirement" not in response.text
    response = client.get(endpoint(), query_string={"project_id":1}).json["data"]
    assert all(item["project_id"] == 1 for item in response["items"])
    assert 7 not in [item["id"] for item in response["items"]]


@pytest.mark.parametrize("params", [{}, {"project_id":"01"}, {"project_id":"1,2"}, {"project_id":1,"page":0},
    {"project_id":1,"per_page":101}, [("project_id",1),("project_id",2)], [("project_id",1),("page",1),("page",2)]])
def test_reverse_link_query_parameters_are_bounded_and_unambiguous(client, linked_targets, params):
    assert client.get(endpoint(), query_string=params).status_code == 400


def test_reverse_link_search_and_empty_states_are_explicit(client, linked_targets):
    assert client.get(endpoint(), query_string={"project_id":1,"keyword":"ATP000002"}).json["data"]["total"] == 1
    assert client.get(endpoint(), query_string={"project_id":1,"keyword":"%"}).json["data"]["total"] == 0
    assert client.get(endpoint(identifier=12), query_string={"project_id":1}).json["data"]["total"] == 0
    assert client.get(endpoint(identifier=999), query_string={"project_id":1}).status_code == 404
    assert client.get(endpoint("cases"), query_string={"project_id":1}).status_code == 400


@pytest.mark.parametrize("kind,path,model,attributes", [
    ("managed", "/api/test-cases/11", ManagedCase, {"title":"Replacement managed","case_no":"TC-replacement"}),
    ("api", "/api/cases/11", ApiCase, {"name":"Replacement API","url":"https://example.invalid/new"}),
    ("bugs", "/api/projects/1/bugs/11", Bug, {"title":"Replacement bug","reporter_id":1}),
])
def test_target_deletion_cleans_only_its_namespace_before_id_reuse(app, client, linked_targets, kind, path, model, attributes):
    # Bug workbench deletion requires the revision the user actually viewed.
    kwargs = {"query_string": {"revision": client.get(path).json["data"]["revision"]}} if kind == "bugs" else {}
    deleted = client.delete(path, **kwargs)
    assert deleted.status_code == 200, deleted.json
    assert client.get(endpoint(kind), query_string={"project_id":1}).status_code == 404
    with app.app_context():
        assert RequirementRelation.query.filter_by(kind=kind,target_id=11).count() == 0
        assert RequirementRelation.query.filter(RequirementRelation.kind != kind).count() > 0
        db.session.add(model(id=11,project_id=1,**attributes));db.session.commit()
    assert client.get(endpoint(kind), query_string={"project_id":1}).json["data"]["total"] == 0


def test_requirement_deletion_does_not_transfer_links_to_a_reused_requirement_id(app, client, linked_targets):
    assert client.delete("/api/requirements/1").status_code == 200
    with app.app_context():
        db.session.add(Requirement(id=1,project_id=1,req_number="ATP-NEW",title="Replacement requirement",creator_id=1))
        db.session.commit()
    rows = client.get(endpoint(), query_string={"project_id":1}).json["data"]["items"]
    assert {row["id"] for row in rows} == {2,3}


def test_target_delete_and_relation_cleanup_rollback_together(app, client, linked_targets):
    with app.app_context():
        db.session.delete(db.session.get(ManagedCase,11));db.session.flush()
        assert RequirementRelation.query.filter_by(kind="managed",target_id=11).count() == 0
        db.session.rollback()
        assert db.session.get(ManagedCase,11) is not None
    assert client.get(endpoint(), query_string={"project_id":1}).json["data"]["total"] == 3
