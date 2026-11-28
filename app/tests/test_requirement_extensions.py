"""Organization rules must preserve project boundaries, history and concurrent edits."""
import json
import pytest

from app.models.base import db
from app.models.requirement import Requirement
from app.models.requirement_extension import RequirementExtension, RequirementSettings, RequirementStatusEvent
from app.routes.requirement_extensions import requirement_extensions_blp
from app.tests.test_requirement_workbench import app, client


@pytest.fixture(autouse=True)
def extension_routes(app):
    app.register_blueprint(requirement_extensions_blp)


def version(client, identifier=1):
    return client.get(f"/api/requirements/{identifier}").json["data"]["version"]


def test_workflow_progress_follows_configured_milestones_and_rollback(app, client):
    with app.app_context():
        db.session.add(RequirementSettings(project_id=1, fields=[], workflow={"enabled": True,
            "nodes": [{"status": state, "progress": progress, "required_fields": []}
                      for state, progress in (("draft", 0), ("testing", 75), ("done", 100))],
            "transitions": [{"from": origin, "to": target, "role_ids": [], "required_fields": []}
                            for origin, target in (("draft", "testing"), ("testing", "done"), ("done", "testing"))]}))
        db.session.commit()
    initial = client.get("/api/requirements/1/extensions").json["data"]["progress"]
    assert initial["percent"] == 0 and initial["history_complete"] is True
    assert initial["actual_started_at"] is not None and initial["actual_finished_at"] is None
    for state, progress in (("testing", 75), ("done", 100), ("testing", 75)):
        response = client.put("/api/requirements/1", json={"version": version(client), "status": state})
        assert response.status_code == 200, response.json
        value = client.get("/api/requirements/1/extensions").json["data"]["progress"]
        assert value["percent"] == progress
        assert value["actual_started_at"] == initial["actual_started_at"]
        assert bool(value["actual_finished_at"]) == (state == "done")
        assert value["outcome"] == ("completed" if state == "done" else "active")


def test_legacy_partial_history_does_not_invent_start_or_elapsed(app, client):
    with app.app_context():
        RequirementStatusEvent.query.filter_by(requirement_id=1).delete()
        db.session.commit()
    assert client.put("/api/requirements/1", json={"version": version(client), "status": "rejected"}).status_code == 200
    value = client.get("/api/requirements/1/extensions").json["data"]["progress"]
    assert value["history_complete"] is False
    assert value["actual_started_at"] is None and value["elapsed_seconds"] is None
    assert value["actual_finished_at"] is not None and value["outcome"] == "rejected"
    assert value["percent"] is None


@pytest.mark.parametrize("progress", [-1, 101, True, "50", [], {}, 2.5])
def test_invalid_node_progress_is_rejected_without_saving(client, progress):
    initial = client.get("/api/requirements/extension-settings?project_id=1").json["data"]
    response = client.put("/api/requirements/extension-settings", json={"project_id": 1,
        "version": initial["version"], "fields": [], "workflow": {"enabled": False,
            "nodes": [{"status": "draft", "progress": progress}], "transitions": []}})
    assert response.status_code == 400 and response.json["field"] == "workflow.nodes.progress"
    assert client.get("/api/requirements/extension-settings?project_id=1").json["data"]["version"] == initial["version"]


def test_default_progress_and_explicit_not_applicable_roundtrip(client):
    initial = client.get("/api/requirements/extension-settings?project_id=1").json["data"]
    response = client.put("/api/requirements/extension-settings", json={"project_id": 1,
        "version": initial["version"], "fields": [], "workflow": {"enabled": False,
            "nodes": [{"status": "draft"}, {"status": "testing", "progress": None}], "transitions": []}})
    assert response.status_code == 200, response.json
    nodes = response.json["data"]["workflow"]["nodes"]
    assert nodes[0]["progress"] == 0 and nodes[1]["progress"] is None


def test_personal_marks_are_idempotent_isolated_and_do_not_modify_requirement(app, client):
    previous = version(client)
    for _ in range(2):
        response = client.put("/api/requirements/1/personal", json={"followed": True, "favorited": True})
        assert response.status_code == 200, response.json
    assert version(client) == previous
    assert client.get("/api/requirements?project_id=1&personal=favorited").json["data"]["total"] == 1
    viewer = app.test_client(use_cookies=False)
    response = viewer.get("/api/requirements?project_id=1&personal=favorited", headers=app.config["VIEWER_HEADERS"])
    assert response.json["data"]["total"] == 0
    assert client.put("/api/requirements/7/personal", json={"followed": True}).status_code == 403


def test_parent_cycles_project_boundaries_and_versions(client):
    assert client.put("/api/requirements/1/extensions", json={"version": version(client), "parent_id": 7}).status_code == 400
    assert client.put("/api/requirements/1/extensions", json={"version": version(client), "parent_id": 1}).status_code == 400
    old = version(client)
    saved = client.put("/api/requirements/1/extensions", json={"version": old, "parent_id": 2})
    assert saved.status_code == 200, saved.json
    assert saved.json["data"]["parent_id"] == 2
    assert client.put("/api/requirements/2/extensions", json={"version": version(client, 2), "parent_id": 1}).status_code == 400
    assert client.put("/api/requirements/1/extensions", json={"version": old, "parent_id": None}).status_code == 409
    assert client.get("/api/requirements/2/extensions").json["data"]["children"][0]["id"] == 1


def test_settings_permissions_custom_validation_and_archived_values(app, client):
    initial = client.get("/api/requirements/extension-settings?project_id=1").json["data"]
    field = {"key": "business", "label": "业务线", "type": "select", "required": True, "options": ["支付", "账号"]}
    payload = {"project_id": 1, "version": initial["version"], "fields": [field], "workflow": {}}
    viewer = app.test_client(use_cookies=False)
    assert viewer.put("/api/requirements/extension-settings", json=payload, headers=app.config["VIEWER_HEADERS"]).status_code == 403
    saved = client.put("/api/requirements/extension-settings", json=payload)
    assert saved.status_code == 200, saved.json
    assert client.put("/api/requirements/extension-settings", json=payload).status_code == 409
    assert client.put("/api/requirements/1/extensions", json={"version": version(client), "custom_values": {}}).status_code == 400
    assert client.put("/api/requirements/1/extensions", json={"version": version(client), "custom_values": {"business": "其他"}}).status_code == 400
    assert client.put("/api/requirements/1/extensions", json={"version": version(client), "custom_values": {"business": "支付"}}).status_code == 200
    assert client.put("/api/requirements/extension-settings", json={"project_id": 1, "version": saved.json["data"]["version"], "fields": [], "workflow": {}}).status_code == 200
    assert client.put("/api/requirements/1/extensions", json={"version": version(client), "custom_values": {}, "parent_id": 2}).status_code == 200
    assert client.get("/api/requirements/1/extensions").json["data"]["custom_values"]["business"] == "支付"


def test_workflow_roles_required_fields_actual_times_and_illegal_edges(app, client):
    with app.app_context():
        db.session.add(RequirementSettings(project_id=1, fields=[], workflow={"enabled": True,
            "nodes": [{"status": "draft", "required_fields": []}, {"status": "pending", "required_fields": ["owner_id"]}],
            "transitions": [{"from": "draft", "to": "pending", "role_ids": [1], "required_fields": []}]}))
        db.session.commit()
    before = client.get("/api/requirements/1/extensions").json["data"]["history"]
    assert client.put("/api/requirements/1", json={"version": version(client), "status": "done"}).status_code == 409
    assert client.put("/api/requirements/1", json={"version": version(client), "status": "pending"}).status_code == 400
    response = client.put("/api/requirements/1", json={"version": version(client), "status": "pending", "owner_id": 1})
    assert response.status_code == 200, response.json
    history = client.get("/api/requirements/1/extensions").json["data"]["history"]
    assert len(history) == len(before) + 1
    assert history[-1]["from_status"] == "draft" and history[-1]["to_status"] == "pending"
    assert history[-1]["operator_name"] == "alice" and history[-1]["ended_at"] is None
    assert history[-2]["ended_at"] == history[-1]["started_at"]
    assert history[-1]["duration_seconds"] >= 0


def test_nested_filter_combines_with_project_and_scope(client):
    expression = {"op": "and", "conditions": [{"op": "or", "conditions": [
        {"field": "status", "operator": "eq", "value": "testing"}, {"field": "priority", "operator": "eq", "value": "low"}]},
        {"field": "assignee_ids", "operator": "in", "value": [1]}]}
    response = client.get("/api/requirements", query_string={"project_id": 1, "advanced_filter": json.dumps(expression)})
    assert response.status_code == 200, response.json
    assert [item["id"] for item in response.json["data"]["items"]] == [2]
    response = client.get("/api/requirements", query_string={"project_id": 1, "scope": "created", "advanced_filter": json.dumps(expression)})
    assert response.json["data"]["total"] == 0
    expression["conditions"][0]["conditions"][0]["field"] = "project_id"
    assert client.get("/api/requirements", query_string={"project_id": 1, "advanced_filter": json.dumps(expression)}).status_code == 400


@pytest.mark.parametrize("node", [
    {"op": "or", "conditions": []}, {"field": "status", "operator": "eq", "value": []},
    {"field": "title", "operator": "gte", "value": "a"}, {"field": "owner_id", "operator": "eq", "value": True},
    {"field": "planned_end_date", "operator": "lte", "value": "tomorrow"},
    {"op": [], "conditions": [{}]}, {"field": [], "operator": "eq", "value": 1},
    {"field": "status", "operator": {}, "value": "draft"},
])
def test_invalid_nested_filters_fail_closed(client, node):
    response = client.get("/api/requirements", query_string={"project_id": 1, "advanced_filter": json.dumps(node)})
    assert response.status_code == 400, response.json


def test_delete_cleans_personal_history_and_parent_before_identity_reuse(app, client):
    created = client.post("/api/requirements", json={"project_id": 1, "title": "Temporary parent"}).json["data"]
    identifier = created["id"]
    assert client.put(f"/api/requirements/{identifier}/personal", json={"followed": True, "favorited": True}).status_code == 200
    assert client.put("/api/requirements/1/extensions", json={"version": version(client), "parent_id": identifier}).status_code == 200
    assert client.delete(f"/api/requirements/{identifier}").status_code == 200
    replacement = client.post("/api/requirements", json={"project_id": 1, "title": "Replacement"}).json["data"]
    assert replacement["id"] == identifier
    assert replacement["favorited"] is False and replacement["followed"] is False
    history = client.get(f"/api/requirements/{identifier}/extensions").json["data"]["history"]
    assert len(history) == 1 and history[0]["from_status"] is None
    assert client.get("/api/requirements/1/extensions").json["data"]["parent_id"] is None


def test_creation_custom_fields_atomic_required_and_replay_after_configuration_change(app, client):
    with app.app_context():
        db.session.add(RequirementSettings(project_id=1, fields=[{"key": "business", "label": "业务", "type": "text", "required": True}], workflow={}))
        db.session.commit()
    missing = client.post("/api/requirements", json={"project_id": 1, "title": "Missing field"})
    assert missing.status_code == 400 and missing.json["field"] == "custom_values.business"
    metadata = client.get("/api/requirements/metadata?project_id=1").json["data"]
    assert metadata["custom_fields"][0]["key"] == "business"
    payload = {"project_id": 1, "title": "Custom creation", "custom_values": {"business": "支付"}, "client_request_id": "custom-create"}
    created = client.post("/api/requirements", json=payload)
    assert created.status_code == 201, created.json
    assert created.json["data"]["custom_values"] == {"business": "支付"}
    with app.app_context():
        settings = db.session.get(RequirementSettings, 1)
        settings.fields = []
        db.session.commit()
        assert Requirement.query.filter_by(title="Missing field").count() == 0
    replay = client.post("/api/requirements", json=payload)
    assert replay.status_code == 200 and replay.json["data"]["id"] == created.json["data"]["id"]
    assert client.post("/api/requirements", json={**payload, "custom_values": {"business": "账号"}}).status_code == 409


def test_workflow_creation_and_atomic_custom_transition(app, client):
    with app.app_context():
        db.session.add(RequirementSettings(project_id=1, fields=[{"key": "approval", "label": "评审说明", "type": "text", "required": False}], workflow={
            "enabled": True, "nodes": [{"status": "draft", "required_fields": ["owner_id"]}, {"status": "pending", "required_fields": ["custom.approval"]}],
            "transitions": [{"from": "draft", "to": "pending", "role_ids": [], "required_fields": []}]}))
        db.session.commit()
    payload = {"project_id": 1, "title": "Workflow creation"}
    assert client.post("/api/requirements", json={**payload, "status": "done", "owner_id": 1}).status_code == 400
    assert client.post("/api/requirements", json=payload).status_code == 400
    created = client.post("/api/requirements", json={**payload, "owner_id": 1})
    assert created.status_code == 201, created.json
    item = created.json["data"]
    response = client.put(f"/api/requirements/{item['id']}", json={"version": item["version"], "status": "pending", "custom_values": {"approval": "完成评审"}})
    assert response.status_code == 200, response.json
    assert response.json["data"]["status"] == "pending"
    assert response.json["data"]["custom_values"] == {"approval": "完成评审"}
    conflict = client.put(f"/api/requirements/{item['id']}", json={"version": item["version"], "custom_values": {"approval": "错误覆盖"}})
    assert conflict.status_code == 409
    assert client.get(f"/api/requirements/{item['id']}/extensions").json["data"]["custom_values"]["approval"] == "完成评审"


@pytest.mark.parametrize("value", ["   ", [], {}, 10 ** 400])
def test_invalid_custom_field_types_are_client_errors(app, client, value):
    with app.app_context():
        db.session.add(RequirementSettings(project_id=1, fields=[{"key": "value", "label": "值", "type": "number", "required": True}], workflow={}))
        db.session.commit()
    response = client.post("/api/requirements", json={"project_id": 1, "title": "Invalid custom", "custom_values": {"value": value}})
    assert response.status_code == 400, response.json


def test_tag_color_edit_requires_platform_admin_and_validates_input(app, client):
    from app.routes.requirement import tag_blp
    from app.models.user import User
    app.register_blueprint(tag_blp)
    assert client.put("/api/tags/1", json={"name": "安全", "color": "#3370ff"}).status_code == 403
    with app.app_context():
        db.session.get(User, 1).is_platform_admin = True
        db.session.commit()
    saved = client.put("/api/tags/1", json={"name": "安全", "color": "#3370ff"})
    assert saved.status_code == 200 and saved.json["data"]["color"] == "#3370FF"
    assert client.put("/api/tags/1", json={"name": "UI", "color": "#123456"}).status_code == 409
    assert client.put("/api/tags/1", json={"name": "安全", "color": "red;background:url(unsafe)"}).status_code == 400
    assert client.post("/api/tags", json={"name": " ", "color": "#123456"}).status_code == 400
