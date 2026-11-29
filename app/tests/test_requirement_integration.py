"""Cross-module requirement filters, schema diagnostics and P1/P2 concurrency."""
import json

import pytest
from sqlalchemy import inspect, text

from app.models.api_folder import ApiFolder
from app.models.base import db
from app.models.bug import Bug
from app.models.bug_workbench import BugActivity
from app.models.case import TestCase as ApiCase
from app.models.project_member import ProjectMember
from app.models.requirement import Requirement
from app.models.requirement_collaboration import RequirementRelation
from app.models.requirement_extension import (
    RequirementSettings, RequirementExtension, RequirementPersonalMark, RequirementStatusEvent,
)
from app.models.role import Permission, Role
from app.models.test_case import TestCaseManagement as ManagedCase
from app.models.user import User
from app.migrations.requirement_migration import check_requirement_schema, migrate_requirement_schema
from app.routes.bug import bug_blp
from app.routes.requirement_extensions import requirement_extensions_blp
from app.routes.test_case import test_case_blp
from app.tests.auth_helpers import seed_session
from app.tests.test_requirement_workbench import app, client


@pytest.fixture(autouse=True)
def integrated_routes(app):
    for blueprint in (requirement_extensions_blp, test_case_blp, bug_blp):
        app.register_blueprint(blueprint)


@pytest.fixture
def links(app):
    with app.app_context():
        case_read = Permission(name="test_case:read", resource="test_case", action="read")
        owner_role = db.session.get(Role, 1)
        owner_role.permissions.append(case_read)
        db.session.add_all([
            Role(id=3, name="case-only", permissions=[case_read]), User(id=6, username="case-only"),
            # Alice can read both projects: project filtering must still remain exact.
            ProjectMember(project_id=2, user_id=1, role_id=1),
            ProjectMember(project_id=1, user_id=6, role_id=3),
            ApiFolder(id=1, project_id=1, name="Parent", type="testcase"),
            ApiFolder(id=2, project_id=1, name="Empty unrelated", type="testcase"),
            ApiFolder(id=4, project_id=2, name="Private folder", type="testcase"),
        ])
        db.session.flush()
        db.session.add(ApiFolder(id=3, project_id=1, parent_id=1, name="Child", type="testcase"))
        db.session.flush()
        db.session.add_all([
            ManagedCase(id=1, project_id=1, title="Linked active", case_no="TC-1-1", folder_id=3, priority="P1"),
            ManagedCase(id=2, project_id=1, title="Unlinked same project", case_no="TC-1-2", folder_id=2, priority="P1"),
            ManagedCase(id=3, project_id=1, title="Linked disabled", case_no="TC-1-3", status=0, priority="P2"),
            ManagedCase(id=4, project_id=2, title="Other project linked incorrectly", case_no="TC-2-4", folder_id=4),
            ManagedCase(id=5, project_id=1, title="Managed ID collides with API relation", case_no="TC-1-5"),
            ApiCase(id=5, project_id=1, name="API relation", url="https://example.invalid"),
            Bug(id=1, project_id=1, title="Linked bug", reporter_id=1, folder_id=3, status="open"),
            Bug(id=2, project_id=1, title="Unlinked bug", reporter_id=1, folder_id=2, status="open"),
            Bug(id=3, project_id=1, title="Linked closed bug", reporter_id=1, status="closed"),
            Bug(id=4, project_id=2, title="Other project bug", reporter_id=4, folder_id=4),
        ])
        db.session.flush()
        for kind, identifiers in (("managed", (1, 3, 4, 999)), ("api", (5,)), ("bugs", (1, 3, 4, 999))):
            for identifier in identifiers:
                db.session.add(RequirementRelation(requirement_id=1, kind=kind, target_id=identifier, creator_id=1))
        db.session.commit()
    return seed_session(app, "case-only")


def flatten(nodes, kind):
    return [node["raw_id"] for node in nodes if node["type"] == kind] + [identifier for node in nodes
        for identifier in flatten(node.get("children", []), kind)]


def req_version(client, identifier=1):
    return client.get(f"/api/requirements/{identifier}").json["data"]["version"]


def test_requirement_link_changes_invalidate_open_bug_edit_forms(app, client, links):
    original = client.get('/api/projects/1/bugs/2').json['data']
    payload = {'kind': 'bugs', 'ids': [2]}
    linked = client.post('/api/requirements/1/relations', json=payload)
    assert linked.status_code == 200 and linked.json['data']['changed'] == 1
    after_link = client.get('/api/projects/1/bugs/2').json['data']
    assert after_link['revision'] == original['revision'] + 1
    assert after_link['related_requirements'][0]['id'] == 1
    stale = client.put('/api/projects/1/bugs/2', json={'revision': original['revision'], 'related_requirement_ids': []})
    assert stale.status_code == 409
    replay = client.post('/api/requirements/1/relations', json=payload)
    assert replay.json['data']['changed'] == 0
    assert client.get('/api/projects/1/bugs/2').json['data']['revision'] == after_link['revision']
    unlinked = client.delete('/api/requirements/1/relations', json=payload)
    assert unlinked.status_code == 200 and unlinked.json['data']['changed'] == 1
    assert client.get('/api/projects/1/bugs/2').json['data']['revision'] == after_link['revision'] + 1
    with app.app_context():
        changes = [row.changes[0] for row in BugActivity.query.filter_by(bug_id=2).order_by(BugActivity.id)]
        assert changes == [
            {'field': 'related_requirement_ids', 'before': [], 'after': [1]},
            {'field': 'related_requirement_ids', 'before': [1], 'after': []},
        ]


def test_requirement_tracking_uses_all_new_bug_lifecycle_states(app, client, links):
    states = ['open', 'in_progress', 'resolved', 'reopened', 'on_hold', 'deferred', 'closed', 'invalid', 'terminated']
    with app.app_context():
        for identifier, state in enumerate(states, 20):
            db.session.add(Bug(id=identifier, title=state, status=state, project_id=1, reporter_id=1))
            db.session.add(RequirementRelation(requirement_id=2, kind='bugs', target_id=identifier, creator_id=1))
        db.session.commit()
    response = client.get('/api/requirements/2/tracking')
    assert response.status_code == 200, response.json
    data = response.json['data']
    assert data['summary']['open_bugs'] == 6
    assert {row['status'] for row in data['bugs'] if row['is_open']} == set(states[:6])


@pytest.mark.parametrize("endpoint", ["/api/test-cases", "/api/test-cases/tree/1", "/api/projects/1/bugs", "/api/projects/1/bugs/tree"])
@pytest.mark.parametrize("value", ["", "0", "-1", "+1", "1.0", " 1", "01", "2147483648", "9" * 500, "²", "１", "1,2"])
def test_requirement_filter_parameters_are_strict_ascii_and_bounded(client, links, endpoint, value):
    response = client.get(endpoint, query_string={"requirement_id": value})
    assert response.status_code == 400, (endpoint, response.json)


@pytest.mark.parametrize("endpoint", ["/api/test-cases", "/api/test-cases/tree/1", "/api/projects/1/bugs", "/api/projects/1/bugs/tree"])
def test_requirement_filter_rejects_repeated_missing_and_other_project_ids(client, links, endpoint):
    repeated = client.get(endpoint, query_string=[("requirement_id", "1"), ("requirement_id", "2")])
    assert repeated.status_code == 400, repeated.json
    assert client.get(endpoint, query_string={"requirement_id": "999"}).status_code == 404
    if endpoint != "/api/test-cases":
        assert client.get(endpoint, query_string={"requirement_id": "7"}).status_code == 403
    else:
        assert client.get(endpoint, query_string={"project_id": 1, "requirement_id": "7"}).status_code == 403


def test_case_filter_exact_namespace_project_paging_and_additional_conditions(client, links):
    data = client.get("/api/test-cases?requirement_id=1&per_page=1").json
    assert data["total"] == 2 and data["pages"] == 2 and [item["id"] for item in data["items"]] == [3]
    second = client.get("/api/test-cases?requirement_id=1&per_page=1&page=2").json
    assert [item["id"] for item in second["items"]] == [1]
    filtered = client.get("/api/test-cases?project_id=1&requirement_id=1&priority=P1").json
    assert [item["id"] for item in filtered["items"]] == [1]
    assert client.get("/api/test-cases?project_id=1&requirement_id=2").json["total"] == 0
    # Baseline collection remains available when no requirement filter is supplied.
    assert client.get("/api/test-cases?project_id=1").json["total"] == 4


def test_destination_trees_prune_empty_branches_and_preserve_linked_inactive_case(client, links):
    case_tree = client.get("/api/test-cases/tree/1?requirement_id=1").json["data"]
    assert sorted(flatten(case_tree, "case")) == [1, 3]
    assert [node["id"] for node in case_tree] == ["folder_1", "folder_uncategorized"]
    assert case_tree[0]["children"][0]["id"] == "folder_3"
    bug_tree = client.get("/api/projects/1/bugs/tree?requirement_id=1").json["data"]
    assert sorted(flatten(bug_tree, "bug")) == [1, 3]
    assert all(node["type"] == "bug" for node in bug_tree)
    assert {node["raw_id"] for node in bug_tree} == {1, 3}
    assert client.get("/api/test-cases/tree/1?requirement_id=2").json["data"] == []
    assert client.get("/api/projects/1/bugs/tree?requirement_id=2").json["data"] == []
    baseline = client.get("/api/test-cases/tree/1").json["data"]
    assert 3 not in flatten(baseline, "case") and 2 in flatten(baseline, "case")


def test_bug_filter_composes_with_existing_filters_and_does_not_mix_namespaces(client, links):
    rows = client.get("/api/projects/1/bugs?requirement_id=1").json["data"]
    assert {row["id"] for row in rows} == {1, 3}
    rows = client.get("/api/projects/1/bugs?requirement_id=1&status=open&keyword=Linked").json["data"]
    assert [row["id"] for row in rows] == [1]
    assert client.get("/api/projects/1/bugs?requirement_id=2").json["data"] == []


def test_requirement_filters_require_both_requirement_and_target_read_permissions(app, client, links):
    case_only = app.test_client(use_cookies=False)
    viewer = app.test_client(use_cookies=False)
    for endpoint in ("/api/test-cases", "/api/test-cases/tree/1"):
        assert case_only.get(endpoint + "?requirement_id=1", headers=links).status_code == 403
        assert viewer.get(endpoint + "?requirement_id=1", headers=app.config["VIEWER_HEADERS"]).status_code == 403
    # A project reader retains the established Bug read permission.
    assert viewer.get("/api/projects/1/bugs?requirement_id=1", headers=app.config["VIEWER_HEADERS"]).status_code == 200
    bob_headers = seed_session(app, "bob")
    assert case_only.get("/api/test-cases?requirement_id=7", headers=bob_headers).status_code == 403
    assert case_only.get("/api/projects/2/bugs?requirement_id=7", headers=bob_headers).status_code == 403


@pytest.mark.parametrize("model", [RequirementSettings, RequirementExtension, RequirementPersonalMark, RequirementStatusEvent])
def test_schema_diagnostic_detects_missing_p2_table_and_explicit_migration_repairs(app, model):
    with app.app_context():
        db.session.remove()
        model.__table__.drop(bind=db.engine)
        before_tables = set(inspect(db.engine).get_table_names())
        with pytest.raises(RuntimeError, match=model.__tablename__):
            check_requirement_schema()
        assert set(inspect(db.engine).get_table_names()) == before_tables
        migrate_requirement_schema()
        check_requirement_schema()
        assert model.__tablename__ in inspect(db.engine).get_table_names()


@pytest.mark.parametrize("model,column", [(RequirementSettings, "workflow"), (RequirementExtension, "custom_values"),
    (RequirementPersonalMark, "favorited"), (RequirementStatusEvent, "to_status")])
def test_schema_diagnostic_detects_missing_p2_column_without_mutating_database(app, model, column):
    with app.app_context():
        db.session.execute(text(f"ALTER TABLE {model.__tablename__} DROP COLUMN {column}"))
        db.session.commit()
        with pytest.raises(RuntimeError, match=model.__tablename__ + r"\." + column):
            check_requirement_schema()
        assert column not in {item["name"] for item in inspect(db.engine).get_columns(model.__tablename__)}


def test_batch_and_extensions_share_requirement_version_and_do_not_bypass_workflow(app, client):
    with app.app_context():
        db.session.add(RequirementSettings(project_id=1, fields=[], workflow={"enabled": True,
            "nodes": [{"status": "draft", "required_fields": []}, {"status": "pending", "required_fields": ["owner_id"]}],
            "transitions": [{"from": "draft", "to": "pending", "role_ids": [1], "required_fields": []}]}))
        db.session.commit()
    first_version = req_version(client)
    saved = client.put("/api/requirements/1/extensions", json={"version": first_version, "parent_id": 2})
    assert saved.status_code == 200, saved.json
    assert req_version(client) != first_version
    payload = {"project_id": 1, "client_request_id": "p1-p2-retry", "items": [{"id": 1, "version": first_version}], "changes": {"owner_id": 1}}
    stale = client.post("/api/requirements/batch", json=payload).json["data"]
    assert stale["failed"] == 1 and stale["items"][0]["code"] == 409
    payload["items"][0]["version"] = req_version(client)
    saved = client.post("/api/requirements/batch", json=payload).json["data"]
    assert saved["succeeded"] == 1
    assert saved["items"][0]["data"]["parent_id"] == 2
    assert client.put("/api/requirements/1/extensions", json={"version": payload["items"][0]["version"], "parent_id": 3}).status_code == 409
    # P1 deliberately does not batch-change status; no hidden route around workflow checks.
    bypass = client.post("/api/requirements/batch", json={**payload, "client_request_id": "no-bypass", "changes": {"status": "done"}})
    assert bypass.status_code == 400
    assert client.put("/api/requirements/1", json={"version": req_version(client), "status": "done"}).status_code == 409
    allowed = client.put("/api/requirements/1", json={"version": req_version(client), "status": "pending"})
    assert allowed.status_code == 200, allowed.json
    assert allowed.json["data"]["owner_id"] == 1 and allowed.json["data"]["parent_id"] == 2


def test_shared_view_personal_and_advanced_filters_resolve_viewer_identity(app, client):
    assert client.put("/api/requirements/1/personal", json={"favorited": True}).status_code == 200
    assert client.put("/api/requirements/2/personal", json={"favorited": True}).status_code == 200
    expression = json.dumps({"op": "or", "conditions": [
        {"field": "status", "operator": "eq", "value": "draft"}, {"field": "status", "operator": "eq", "value": "testing"}]})
    config = {"scope": "all", "personal": "favorited", "advanced_filter": expression, "group_by": "status"}
    saved = client.post("/api/requirements/views", json={"project_id": 1, "name": "收藏中的待处理", "visibility": "project", "config": config})
    assert saved.status_code == 201, saved.json
    viewer = app.test_client(use_cookies=False)
    headers = app.config["VIEWER_HEADERS"]
    assert viewer.put("/api/requirements/3/personal", json={"favorited": True}, headers=headers).status_code == 200
    assert viewer.put("/api/requirements/2/personal", json={"favorited": True}, headers=headers).status_code == 200
    views = viewer.get("/api/requirements/views?project_id=1", headers=headers).json["data"]["items"]
    assert views[0]["config"] == config and views[0]["can_edit"] is False
    alice_rows = client.get("/api/requirements", query_string={"project_id": 1, **config}).json["data"]
    viewer_rows = viewer.get("/api/requirements", query_string={"project_id": 1, **config}, headers=headers).json["data"]
    assert {item["id"] for item in alice_rows["items"]} == {1, 2}
    assert [item["id"] for item in viewer_rows["items"]] == [2]
    grouped = viewer.get("/api/requirements/groups", query_string={"project_id": 1, **config}, headers=headers).json["data"]
    assert grouped["total"] == 1 and grouped["groups"] == [{"key": "testing", "label": "测试中", "count": 1}]
    denied = viewer.put(f"/api/requirements/views/{views[0]['id']}", json={"version": views[0]["version"], "config": {}}, headers=headers)
    assert denied.status_code == 403
    private_copy = viewer.post("/api/requirements/views", json={"project_id": 1, "name": "个人副本", "config": config}, headers=headers)
    assert private_copy.status_code == 201


def test_existing_batch_success_and_shared_view_recheck_revoked_permissions(app, client):
    bob = app.test_client(use_cookies=False)
    headers = seed_session(app, "bob")
    batch = {"project_id": 1, "client_request_id": "permission-retry", "items": [{"id": 1, "version": req_version(client)}],
             "changes": {"priority": "critical"}}
    saved = bob.post("/api/requirements/batch", json=batch, headers=headers)
    assert saved.status_code == 200 and saved.json["data"]["succeeded"] == 1
    shared = bob.post("/api/requirements/views", json={"project_id": 1, "name": "团队视图", "visibility": "project", "config": {}}, headers=headers).json["data"]
    with app.app_context():
        member = ProjectMember.query.filter_by(project_id=1, user_id=2).one()
        member.role_id = 2
        db.session.commit()
    retry = bob.post("/api/requirements/batch", json=batch, headers=headers)
    assert retry.status_code == 200
    assert retry.json["data"]["items"] == [{"id": 1, "success": False, "code": 403, "message": "无权修改该需求"}]
    visible = bob.get("/api/requirements/views?project_id=1", headers=headers).json["data"]["items"]
    assert visible[0]["can_edit"] is False
    assert bob.put(f"/api/requirements/views/{shared['id']}", json={"version": shared["version"], "name": "blocked"}, headers=headers).status_code == 403
    assert bob.put("/api/requirements/1/extensions", json={"version": req_version(client), "parent_id": 2}, headers=headers).status_code == 403
    # Idempotent replay neither applies the batch again nor loosens current permissions.
    assert req_version(client) == saved.json["data"]["items"][0]["data"]["version"]


def test_project_edit_permission_does_not_bypass_workflow_role_restriction(app, client):
    with app.app_context():
        permissions = Permission.query.filter(Permission.name.in_(["project:read", "project:update"])).all()
        db.session.add(Role(id=4, name="editor-not-reviewer", permissions=permissions))
        member = ProjectMember.query.filter_by(project_id=1, user_id=2).one()
        member.role_id = 4
        db.session.add(RequirementSettings(project_id=1, fields=[], workflow={"enabled": True,
            "nodes": [{"status": "draft", "required_fields": []}, {"status": "pending", "required_fields": []}],
            "transitions": [{"from": "draft", "to": "pending", "role_ids": [1], "required_fields": []}]}))
        db.session.commit()
    bob = app.test_client(use_cookies=False)
    headers = seed_session(app, "bob")
    initial = req_version(client)
    response = bob.put("/api/requirements/1", json={"version": initial, "status": "pending"}, headers=headers)
    assert response.status_code == 403
    assert req_version(client) == initial
    assert bob.put("/api/requirements/1", json={"version": initial, "priority": "high"}, headers=headers).status_code == 200
    assert bob.post("/api/requirements/views", json={"project_id": 1, "name": "cannot-share", "visibility": "project", "config": {}}, headers=headers).status_code == 403


@pytest.mark.parametrize("layout", ["table", "board", "gantt", "tree"])
def test_saved_view_layout_preserves_group_and_current_user_filter_semantics(client, layout):
    advanced = json.dumps({"field": "priority", "operator": "in", "value": ["high", "critical"]})
    for group_by in ("none", "status", "sprint"):
        config = {"layout": layout, "group_by": group_by, "personal": "followed", "advanced_filter": advanced}
        response = client.post("/api/requirements/views", json={"project_id": 1, "name": f"{layout}-{group_by}", "config": config})
        assert response.status_code == 201, response.json
        saved = response.json["data"]
        assert saved["config"] == config
        listed = client.get("/api/requirements/views?project_id=1").json["data"]["items"]
        assert next(item for item in listed if item["id"] == saved["id"])["config"] == config


@pytest.mark.parametrize("field,value", [("layout", "calendar"), ("layout", ""), ("layout", None),
    ("group_by", "owner"), ("group_by", ""), ("group_by", None),
    ("personal", "everyone"), ("advanced_filter", "{invalid}")])
def test_saved_view_rejects_invalid_layout_group_or_p2_filter(client, field, value):
    response = client.post("/api/requirements/views", json={"project_id": 1, "name": "invalid", "config": {field: value}})
    assert response.status_code == 400, response.json


def test_delete_reuse_isolates_new_activity_and_cleans_p1_relations_comments(app, client, links):
    created = client.post("/api/requirements", json={"project_id": 1, "title": "Temporary"}).json["data"]
    identifier = created["id"]
    commented = client.post(f"/api/requirements/{identifier}/comments", json={"content": "old comment", "client_request_id": "old-comment"})
    assert commented.status_code == 201
    assert client.post(f"/api/requirements/{identifier}/relations", json={"kind": "cases", "case_type": "managed", "ids": [1]}).status_code == 200
    assert client.put(f"/api/requirements/{identifier}", json={"version": created["version"], "priority": "high"}).status_code == 200
    assert client.delete(f"/api/requirements/{identifier}").status_code == 200
    replacement = client.post("/api/requirements", json={"project_id": 1, "title": "Replacement"}).json["data"]
    assert replacement["id"] == identifier and replacement["req_number"] != created["req_number"]
    activities = client.get(f"/api/requirements/{identifier}/activities").json["data"]
    assert activities["total"] == 1
    assert activities["items"][0]["action"] == "创建需求: Replacement"
    assert activities["items"][0]["detail"] is None
    assert client.get(f"/api/requirements/{identifier}/comments").json["data"]["total"] == 0
    assert client.get(f"/api/requirements/{identifier}/tracking").json["data"]["summary"]["linked_cases"] == 0
    from app.models.operation_log import OperationLog
    with app.app_context():
        # Audit retention is independent of the current requirement's activity feed.
        all_audit = OperationLog.query.filter_by(project_id=1, target_type="requirement", target_id=identifier).all()
        assert len(all_audit) >= 5
        assert {json.loads(log.detail)["_requirement_number"] for log in all_audit} == {created["req_number"], replacement["req_number"]}


def test_legacy_activity_requires_current_lifetime_and_new_identity_overrides_time(app, client):
    from datetime import datetime, timedelta
    from app.models.operation_log import OperationLog
    with app.app_context():
        req = db.session.get(Requirement, 1)
        for action, created, detail in (
            ("before current lifetime", req.created_at - timedelta(seconds=1), "historical text"),
            ("within current lifetime", req.created_at + timedelta(seconds=1), "historical text"),
            ("structured current identity", req.created_at - timedelta(seconds=1), json.dumps({"_requirement_number": req.req_number})),
            ("structured old identity", datetime.now(), json.dumps({"_requirement_number": "ATP999999"})),
        ):
            db.session.add(OperationLog(api_name="legacy", project_id=1, operator_id=1, target_type="requirement", target_id=1,
                action=action, created_at=created, detail=detail))
        db.session.commit()
    logs = client.get("/api/requirements/1/activities").json["data"]["items"]
    assert {item["action"] for item in logs} == {"within current lifetime", "structured current identity"}
    assert next(item for item in logs if item["action"] == "within current lifetime")["detail"] == "historical text"
