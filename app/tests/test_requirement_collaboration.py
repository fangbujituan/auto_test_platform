"""Behavioral P1 coverage against real auth sessions and an isolated database."""
from datetime import date, datetime, timedelta
import json

from cryptography.fernet import Fernet
import pytest
from sqlalchemy import inspect

from app.models.base import db
from app.models.case import TestCase as ApiCase
from app.models.test_case import TestCaseManagement as ManagedCase
from app.models.bug import Bug
from app.models.env_variable import Environment
from app.models.operation_log import OperationLog
from app.models.requirement import Requirement
from app.models.requirement_collaboration import RequirementComment, RequirementRelation, RequirementBatchItem
from app.models.role import Permission, Role
from app.models.result import TestResult as ExecutionResult
from app.models.api_engine_run import ApiEngineRun, ApiEngineStep
from app.migrations.requirement_migration import migrate_requirement_schema
from app.tests.auth_helpers import seed_session
from app.tests.test_requirement_workbench import app, client


def version(client, identifier=1):
    return client.get(f"/api/requirements/{identifier}").json["data"]["version"]


def test_owner_dates_validate_effective_interval_and_keep_assignees(client):
    original = client.get("/api/requirements/2").json["data"]
    assert original["owner_id"] is None and original["assignee_ids"] == [1, 2]
    result = client.put("/api/requirements/2", json={"version": original["version"], "owner_id": 1,
        "planned_start_date": "2020-01-01", "planned_end_date": "2020-01-10"})
    assert result.status_code == 200, result.json
    value = result.json["data"]
    assert value["owner"] == {"id": 1, "username": "alice"}
    assert value["assignee_ids"] == [1, 2] and value["is_overdue"] is True
    assert client.put("/api/requirements/2", json={"version": value["version"], "planned_start_date": "2020-02-01"}).status_code == 400
    for invalid in ("2020-02-30", "2020-2-2", "2020-01-01T00:00:00"):
        assert client.put("/api/requirements/2", json={"version": value["version"], "planned_end_date": invalid}).status_code == 400
    for invalid_owner in (4, 5, True):
        assert client.put("/api/requirements/2", json={"version": value["version"], "owner_id": invalid_owner}).status_code == 400
    assert client.get("/api/requirements?project_id=1&owner_ids=1").json["data"]["total"] == 1
    assert client.get("/api/requirements?project_id=1&owner_empty=1").json["data"]["total"] == 5
    assert client.get("/api/requirements?project_id=1&overdue=1").json["data"]["total"] == 1
    result = client.put("/api/requirements/2", json={"version": value["version"], "status": "done"})
    assert result.json["data"]["is_overdue"] is False


def test_saved_views_privacy_sharing_versions_and_no_transient_state(app, client):
    config = {"scope": "participating", "statuses": ["testing"], "sort_by": "updated_at", "sort_order": "desc",
              "columns": ["req_number", "title", "status"], "density": "compact", "group_by": "status"}
    response = client.post("/api/requirements/views", json={"project_id": 1, "name": "我的测试需求", "config": config})
    assert response.status_code == 201, response.json
    item = response.json["data"]
    assert item["config"] == config and item["visibility"] == "personal"
    bob = app.test_client(use_cookies=False)
    bob_headers = seed_session(app, "bob")
    assert bob.get("/api/requirements/views?project_id=1", headers=bob_headers).json["data"]["items"] == []
    assert bob.put(f"/api/requirements/views/{item['id']}", json={"version": item["version"], "name": "steal"}, headers=bob_headers).status_code == 404
    updated = client.put(f"/api/requirements/views/{item['id']}", json={"version": item["version"], "visibility": "project"})
    assert updated.status_code == 200
    assert updated.json["data"]["version"] != item["version"]
    assert client.put(f"/api/requirements/views/{item['id']}", json={"version": item["version"], "name": "stale"}).status_code == 409
    viewer = app.test_client(use_cookies=False)
    visible = viewer.get("/api/requirements/views?project_id=1", headers=app.config["VIEWER_HEADERS"]).json["data"]["items"]
    assert len(visible) == 1 and visible[0]["can_edit"] is False
    assert viewer.put(f"/api/requirements/views/{item['id']}", json={"version": visible[0]["version"], "name": "steal"}, headers=app.config["VIEWER_HEADERS"]).status_code == 403
    for invalid in ({"page": 2}, {"scope": "recent"}, {"statuses": ["invalid"]}, {"advanced_filter": "not json"}):
        assert client.post("/api/requirements/views", json={"project_id": 1, "name": "invalid", "visibility": "project", "config": invalid}).status_code == 400
    assert client.delete(f"/api/requirements/views/{item['id']}", json={"version": updated.json["data"]["version"]}).status_code == 200


def test_group_counts_use_entire_filter_and_group_members_paginate(client):
    groups = client.get("/api/requirements/groups?project_id=1&group_by=sprint&per_page=1&page=2&group_key=1").json["data"]
    assert groups["total"] == 6
    assert {item["key"]: item["count"] for item in groups["groups"]} == {"1": 2, "none": 4}
    group = client.get("/api/requirements?project_id=1&group_by=sprint&group_key=none&per_page=1").json["data"]
    assert group["total"] == 4 and len(group["items"]) == 1
    filtered = client.get("/api/requirements/groups?project_id=1&group_by=status&priorities=high,critical").json["data"]
    assert filtered["total"] == 2
    assert {item["key"] for item in filtered["groups"]} == {"testing", "done"}


def test_comments_retry_and_activity_target_isolation(app, client):
    first = client.post("/api/requirements/1/comments", json={"content": "一条评论\n第二行", "client_request_id": "comment-1"})
    assert first.status_code == 201
    repeated = client.post("/api/requirements/1/comments", json={"content": "一条评论\n第二行", "client_request_id": "comment-1"})
    assert repeated.status_code == 200 and repeated.json["replayed"]
    assert repeated.json["data"]["id"] == first.json["data"]["id"]
    assert client.post("/api/requirements/1/comments", json={"content": "another", "client_request_id": "comment-1"}).status_code == 409
    assert client.get("/api/requirements/1/comments").json["data"]["total"] == 1
    assert client.get("/api/requirements/2/comments").json["data"]["total"] == 0
    viewer = app.test_client(use_cookies=False)
    assert viewer.post("/api/requirements/1/comments", json={"content": "blocked", "client_request_id": "blocked"}, headers=app.config["VIEWER_HEADERS"]).status_code == 403
    assert client.get("/api/requirements/7/comments").status_code == 403
    with app.app_context():
        for project, target_type, target_id, action in ((1, "requirement", 1, "mine"), (1, "requirement", 2, "other requirement"), (1, "sprint", 1, "other entity"), (2, "requirement", 1, "other project")):
            db.session.add(OperationLog(api_name="test", project_id=project, target_type=target_type, target_id=target_id,
                action=action, operator_id=1, detail='{"title":{"before":"old","after":"new"}}'))
        db.session.commit()
    logs = client.get("/api/requirements/1/activities").json["data"]
    assert logs["total"] == 1 and logs["items"][0]["action"] == "mine"
    assert logs["items"][0]["changes"] == [{"field": "title", "before": "old", "after": "new"}]


def test_batch_partial_success_failed_only_retry_and_idempotency(app, client):
    payload = {"project_id": 1, "client_request_id": "batch-1", "items": [
        {"id": 1, "version": version(client, 1)}, {"id": 2, "version": "stale"}, {"id": 7, "version": version(client, 1)}],
        "changes": {"assignee_ids": {"mode": "add", "values": [2]}, "tag_ids": {"mode": "replace", "values": [2]}, "priority": "critical"}}
    response = client.post("/api/requirements/batch", json=payload)
    assert response.status_code == 200, response.json
    data = response.json["data"]
    assert data["succeeded"] == 1 and data["failed"] == 2
    assert [item["code"] for item in data["items"]] == [0, 409, 404]
    first_version = data["items"][0]["data"]["version"]
    retry = client.post("/api/requirements/batch", json={**payload, "items": [{"id": 2, "version": version(client, 2)}]})
    assert retry.json["data"]["succeeded"] == 1
    repeated = client.post("/api/requirements/batch", json={**payload, "items": payload["items"][:2]})
    assert repeated.json["data"]["succeeded"] == 2
    assert version(client, 1) == first_version
    assert client.post("/api/requirements/batch", json={**payload, "changes": {"priority": "low"}}).status_code == 409
    assert client.post("/api/requirements/batch", json={**payload, "items": [{"id": 3, "version": version(client, 3)}]}).status_code == 409
    with app.app_context():
        assert RequirementBatchItem.query.count() == 2
        assert db.session.get(Requirement, 1).assignee_ids == [2]
        assert [tag.id for tag in db.session.get(Requirement, 1).tags] == [2]
        assert db.session.get(Requirement, 7).priority == "medium"


def test_batch_viewer_cannot_write_and_replace_remove_are_distinct(app, client):
    viewer = app.test_client(use_cookies=False)
    request = {"project_id": 1, "client_request_id": "viewer-batch", "items": [{"id": 1, "version": version(client)}], "changes": {"priority": "critical"}}
    response = viewer.post("/api/requirements/batch", json=request, headers=app.config["VIEWER_HEADERS"])
    assert response.json["data"]["items"][0]["code"] == 403
    for index, mode, values, expected in ((1, "remove", [1], [2]), (2, "replace", [1], [1]), (3, "add", [2], [1, 2])):
        response = client.post("/api/requirements/batch", json={"project_id": 1, "client_request_id": f"modes-{index}",
            "items": [{"id": 2, "version": version(client, 2)}], "changes": {"assignee_ids": {"mode": mode, "values": values}}})
        assert response.json["data"]["items"][0]["data"]["assignee_ids"] == expected


@pytest.fixture
def tracking_data(app):
    key = Fernet.generate_key()
    app.config["API_ENGINE_STORAGE_KEY"] = key.decode()
    with app.app_context():
        owner = db.session.get(Role, 1)
        owner.permissions.extend([Permission(name="case:read", resource="case", action="read"),
                                  Permission(name="test_case:read", resource="test_case", action="read")])
        db.session.add_all([Environment(id=1, project_id=1, name="测试"), Environment(id=2, project_id=1, name="生产"),
            Environment(id=3, project_id=2, name="私有"),
            ManagedCase(id=1, project_id=1, title="Managed same ID", case_no="TC001"),
            ManagedCase(id=2, project_id=2, title="Private", case_no="TC002"),
            ApiCase(id=1, project_id=1, name="API case", url="https://example.invalid"),
            ApiCase(id=2, project_id=1, name="API unexecuted", url="https://example.invalid"),
            ApiCase(id=3, project_id=2, name="Private API", url="https://example.invalid"),
            Bug(id=1, project_id=1, title="Resolved still open", status="resolved", reporter_id=1),
            Bug(id=2, project_id=1, title="Closed", status="closed", reporter_id=1),
            Bug(id=3, project_id=2, title="Private bug", reporter_id=4)])
        db.session.commit()
    return key


def add_run(app, key, identifier, state, created, status="passed", environment=1):
    with app.app_context():
        run = ApiEngineRun(run_id=identifier, project_id=1, domain="atp", actor_key="user:1", idempotency_hash=identifier,
            idempotency_expires_at=created + timedelta(days=1), spec_hash="s", input_ciphertext=Fernet(key).encrypt(json.dumps({
                "environment_id": environment, "payload": {"requests": [{"case_id": 1, "headers": {"Authorization": "never-expose"}}]}}).encode()).decode(),
            effective_mode="verify", state=state, created_at=created,
            result={"steps": [{"case_id": 1, "status": status, "response": {"body": "never-expose"}}]} if state not in {"running", "queued"} else {})
        db.session.add(run)
        db.session.commit()


def test_typed_relations_authorization_dedup_and_unlink_only(app, client, tracking_data):
    assert client.post("/api/requirements/1/relations", json={"kind": "cases", "case_type": "managed", "ids": [2]}).status_code == 404
    assert client.post("/api/requirements/1/relations", json={"kind": "cases", "case_type": "api", "ids": [3]}).status_code == 404
    for kind, case_type, ids in (("cases", "managed", [1]), ("cases", "api", [1, 2]), ("bugs", None, [1, 2])):
        body = {"kind": kind, "ids": ids, **({"case_type": case_type} if case_type else {})}
        assert client.post("/api/requirements/1/relations", json=body).json["data"]["changed"] == len(ids)
        assert client.post("/api/requirements/1/relations", json=body).json["data"]["changed"] == 0
    result = client.get("/api/requirements/1/tracking").json["data"]
    assert result["summary"]["linked_cases"] == 3 and result["summary"]["unexecuted"] == 3
    assert result["summary"]["pass_rate"] is None and result["summary"]["open_bugs"] == 1
    assert client.get("/api/requirements/1/tracking/candidates?kind=cases&case_type=managed").json["data"]["total"] == 0
    viewer = app.test_client(use_cookies=False)
    value = viewer.get("/api/requirements/1/tracking", headers=app.config["VIEWER_HEADERS"]).json["data"]
    assert value["cases"] == [] and value["permissions"]["managed_cases"] is False
    assert viewer.get("/api/requirements/1/tracking/candidates?kind=cases&case_type=api", headers=app.config["VIEWER_HEADERS"]).status_code == 403
    assert client.delete("/api/requirements/1/relations", json={"kind": "cases", "case_type": "api", "ids": [1]}).json["data"]["changed"] == 1
    with app.app_context():
        assert db.session.get(ApiCase, 1) is not None


def test_latest_execution_scope_running_override_and_no_secret_projection(app, client, tracking_data):
    client.post("/api/requirements/1/relations", json={"kind": "cases", "case_type": "managed", "ids": [1]})
    client.post("/api/requirements/1/relations", json={"kind": "cases", "case_type": "api", "ids": [1, 2]})
    base = datetime(2026, 1, 1)
    add_run(app, tracking_data, "old-pass", "completed", base)
    add_run(app, tracking_data, "latest-queued", "queued", base + timedelta(hours=1))
    add_run(app, tracking_data, "other-env-failed", "completed", base + timedelta(hours=2), "failed", 2)
    response = client.get("/api/requirements/1/tracking?environment_id=1")
    assert response.status_code == 200, response.json
    data = response.json["data"]
    assert data["summary"]["running"] == 1 and data["summary"]["passed"] == 0
    assert data["summary"]["unexecuted"] == 2 and data["summary"]["completed"] == 0
    assert data["summary"]["pass_rate"] is None
    assert "never-expose" not in response.text and "input_ciphertext" not in response.text
    selected = client.get("/api/requirements/1/tracking?environment_id=1&execution_id=run:old-pass").json["data"]
    assert selected["summary"]["passed"] == 1 and selected["summary"]["execution_coverage"] == pytest.approx(1/3)
    all_scopes = client.get("/api/requirements/1/tracking").json["data"]
    assert all_scopes["summary"]["failed"] == 1 and all_scopes["summary"]["passed"] == 0
    assert client.get("/api/requirements/1/tracking?environment_id=3").status_code == 404
    assert client.get("/api/requirements/1/tracking?environment_id=1&execution_id=run:other-env-failed").status_code == 404


@pytest.mark.parametrize("raw,expected,completed", [("passed", "passed", 1), ("failed", "failed", 1), ("error", "error", 1),
    ("unverified", "error", 1), ("cancelled", "cancelled", 0), ("skipped", "skipped", 0)])
def test_terminal_execution_states_have_disjoint_buckets(app, client, tracking_data, raw, expected, completed):
    client.post("/api/requirements/1/relations", json={"kind": "cases", "case_type": "api", "ids": [1]})
    add_run(app, tracking_data, "one-run", "completed", datetime(2026, 1, 1), raw)
    data = client.get("/api/requirements/1/tracking").json["data"]
    assert data["summary"][expected] == 1 and data["summary"]["completed"] == completed
    assert sum(data["summary"][key] for key in ("passed", "failed", "error", "running", "cancelled", "skipped", "unexecuted")) == 1


def test_legacy_results_never_imply_an_environment(app, client, tracking_data):
    client.post("/api/requirements/1/relations", json={"kind": "cases", "case_type": "api", "ids": [1]})
    with app.app_context():
        db.session.add(ExecutionResult(case_id=1, status="passed"))
        db.session.commit()
    assert client.get("/api/requirements/1/tracking").json["data"]["summary"]["passed"] == 1
    assert client.get("/api/requirements/1/tracking?environment_id=1").json["data"]["summary"]["unexecuted"] == 1


def test_p1_migration_repeat_preserves_existing_owner_and_schedule(app):
    with app.app_context():
        record = db.session.get(Requirement, 1)
        record.owner_id, record.planned_end_date = 1, date(2026, 12, 31)
        db.session.commit()
        before = record.updated_at
        migrate_requirement_schema()
        migrate_requirement_schema()
        db.session.expire_all()
        record = db.session.get(Requirement, 1)
        assert record.owner_id == 1 and record.planned_end_date == date(2026, 12, 31) and record.updated_at == before
        assert {"requirement_views", "requirement_comments", "requirement_relations", "requirement_batch_requests", "requirement_batch_items"} <= set(inspect(db.engine).get_table_names())


def test_concurrent_batch_retries_apply_each_item_once(app, client):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    payload = {"project_id": 1, "client_request_id": "batch-concurrent", "items": [{"id": 1, "version": version(client)}],
               "changes": {"priority": "critical", "assignee_ids": {"mode": "add", "values": [2]}}}
    barrier = Barrier(2)
    def submit():
        parallel_client = app.test_client(use_cookies=False)
        barrier.wait(timeout=5)
        return parallel_client.post("/api/requirements/batch", json=payload, headers=app.config["TEST_HEADERS"])
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(submit) for _ in range(2)]
        responses = [future.result(timeout=15) for future in futures]
    assert [response.status_code for response in responses] == [200, 200]
    assert all(response.json["data"]["succeeded"] == 1 for response in responses)
    with app.app_context():
        requirement = db.session.get(Requirement, 1)
        assert requirement.revision == 2 and requirement.assignee_ids == [2]
        assert RequirementBatchItem.query.count() == 1
        assert OperationLog.query.filter_by(target_id=1, api_name="POST /api/requirements/batch").count() == 1


def test_managed_projection_is_not_recounted_as_unscoped_legacy(app, client, tracking_data):
    client.post("/api/requirements/1/relations", json={"kind": "cases", "case_type": "api", "ids": [1]})
    add_run(app, tracking_data, "projected", "completed", datetime(2026, 1, 1), "passed", 1)
    with app.app_context():
        legacy = ExecutionResult(case_id=1, status="passed", created_at=datetime(2026, 1, 2))
        db.session.add(legacy)
        db.session.flush()
        legacy_id = legacy.id
        db.session.add(ApiEngineStep(run_id="projected", instance_id="case-one", position=0,
                                    payload={"case_id": 1, "status": "passed"}, legacy_result_id=legacy_id))
        db.session.commit()
    data = client.get("/api/requirements/1/tracking").json["data"]
    assert [execution["id"] for execution in data["executions"]] == ["run:projected"]
    assert data["cases"][0]["execution"]["id"] == "run:projected"
    assert data["cases"][0]["execution"]["result_url"] == "/api/api-engine/runs/projected/result"
    assert client.get(f"/api/requirements/1/tracking?execution_id=legacy:{legacy_id}").status_code == 404


@pytest.mark.parametrize("invalid", [
    {"visibility": []}, {"visibility": {}}, {"config": {"density": []}}, {"config": {"density": {}}},
    {"config": {"layout": []}}, {"config": {"group_by": {}}}, {"config": {"columns": [[]]}},
])
def test_view_create_and_update_reject_non_scalar_enum_types(client, invalid):
    base = {"project_id": 1, "name": "Type checks", "config": {}}
    response = client.post("/api/requirements/views", json={**base, **invalid})
    assert response.status_code == 400, response.json
    current = client.post("/api/requirements/views", json=base).json["data"]
    response = client.put(f"/api/requirements/views/{current['id']}", json={"version": current["version"], **invalid})
    assert response.status_code == 400, response.json
    listed = client.get("/api/requirements/views?project_id=1").json["data"]["items"]
    assert len(listed) == 1 and listed[0]["config"] == {} and listed[0]["version"] == current["version"]


@pytest.mark.parametrize("invalid", [[], {}, True, None])
def test_view_version_and_comment_types_are_client_errors(client, invalid):
    current = client.post("/api/requirements/views", json={"project_id": 1, "name": "Retained"}).json["data"]
    assert client.delete(f"/api/requirements/views/{current['id']}", json={"version": invalid}).status_code == 400
    assert client.post("/api/requirements/1/comments", json={"content": invalid, "client_request_id": "type-check"}).status_code == 400
    assert client.post("/api/requirements/1/comments", json={"content": "retained", "client_request_id": invalid}).status_code == 400
    assert client.get("/api/requirements/1/comments").json["data"]["total"] == 0


@pytest.mark.parametrize("field,operation", [
    ("assignee_ids", {"mode": [], "values": []}), ("tag_ids", {"mode": {}, "values": []}),
    ("assignee_ids", {"mode": "add", "values": [[1]]}), ("tag_ids", {"mode": "replace", "values": {}}),
])
def test_batch_nested_operation_types_fail_without_mutations(client, field, operation):
    original = version(client)
    response = client.post("/api/requirements/batch", json={"project_id": 1, "client_request_id": "batch-type-check",
        "items": [{"id": 1, "version": original}], "changes": {field: operation}})
    assert response.status_code == 400, response.json
    assert version(client) == original


def test_batch_bad_version_type_remains_an_independent_item_error(client):
    second = version(client, 2)
    response = client.post("/api/requirements/batch", json={"project_id": 1, "client_request_id": "version-type-check",
        "items": [{"id": 1, "version": []}, {"id": 2, "version": second}], "changes": {"priority": "critical"}})
    assert response.status_code == 200
    assert response.json["data"]["succeeded"] == 1 and response.json["data"]["failed"] == 1
    assert response.json["data"]["items"][0]["code"] == 400


@pytest.mark.parametrize("invalid", [
    {"kind": []}, {"kind": {}}, {"case_type": []}, {"case_type": {}}, {"ids": [[1]]}, {"ids": {}},
])
def test_relation_post_and_delete_reject_invalid_json_types(client, tracking_data, invalid):
    original = {"kind": "cases", "case_type": "managed", "ids": [1]}
    for method in (client.post, client.delete):
        response = method("/api/requirements/1/relations", json={**original, **invalid})
        assert response.status_code == 400, response.json
    assert client.get("/api/requirements/1/tracking").json["data"]["summary"]["linked_cases"] == 0


@pytest.mark.parametrize("path,body", [
    ("/api/requirements/views", {"name": "invalid project"}),
    ("/api/requirements/batch", {"client_request_id": "invalid-project", "items": [], "changes": {"priority": "low"}}),
    ("/api/requirements/1/comments", {"content": "invalid project", "client_request_id": "invalid-project"}),
    ("/api/requirements/1/relations", {"kind": "bugs", "ids": [1]}),
])
def test_overflowing_json_project_number_is_not_an_uncaught_permission_error(client, path, body):
    # 1e309 is a valid JSON numeric token, but exceeds a Python finite float.
    raw = json.dumps({**body, "project_id": "REPLACE_NUMBER"}).replace('"REPLACE_NUMBER"', "1e309")
    response = client.post(path, data=raw, content_type="application/json")
    assert response.status_code == 400, response.json
