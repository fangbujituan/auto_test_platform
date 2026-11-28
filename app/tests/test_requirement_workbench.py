"""Requirement workbench contracts on isolated databases and real auth sessions."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Barrier

from flask import Flask
from flask_smorest import Api
import pytest
from sqlalchemy import event, inspect, text
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.models.base import db
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.requirement import Requirement, RequirementCreateRequest, RequirementNumberSequence
from app.models.role import Permission, Role
from app.models.sprint import Sprint
from app.models.tag import Tag
from app.models.user import User
from app.migrations.requirement_migration import check_requirement_schema, migrate_requirement_schema
from app.routes.requirement import requirement_blp
from app.services.auth import init_auth
from app.services.auth.session import activate_policy
from app.services.requirement_content import sanitize_description
from app.tests.auth_helpers import seed_session


@pytest.fixture
def app(tmp_path):
    app = Flask(__name__)
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'requirements.sqlite'}",
                      SQLALCHEMY_ENGINE_OPTIONS={"connect_args": {"timeout": 20}},
                      SQLALCHEMY_TRACK_MODIFICATIONS=False, API_TITLE="Requirements",
                      API_VERSION="v1", OPENAPI_VERSION="3.0.3", AUTH_MODE="local", AUTH_COOKIE_SECURE=False)
    db.init_app(app)
    Api(app).register_blueprint(requirement_blp)
    init_auth(app)
    with app.app_context():
        db.create_all()
        permissions = [Permission(name=f"project:{action}", resource="project", action=action)
                       for action in ("read", "create", "update", "delete", "manage_member")]
        db.session.add_all([
            Role(id=1, name="owner", permissions=permissions),
            Role(id=2, name="viewer", permissions=[permissions[0]]),
            User(id=1, username="alice"), User(id=2, username="bob"), User(id=3, username="viewer"),
            User(id=4, username="outside"), User(id=5, username="disabled", is_active=0),
            Project(id=1, name="Visible"), Project(id=2, name="Private"),
            Tag(id=1, name="API"), Tag(id=2, name="UI"),
        ])
        db.session.flush()
        db.session.add_all([
            ProjectMember(project_id=1, user_id=1, role_id=1),
            ProjectMember(project_id=1, user_id=2, role_id=1),
            ProjectMember(project_id=1, user_id=3, role_id=2),
            ProjectMember(project_id=1, user_id=5, role_id=1),
            ProjectMember(project_id=2, user_id=4, role_id=1),
            Sprint(id=1, project_id=1, creator_id=1, name="Sprint A", start_date=datetime(2026, 11, 1), end_date=datetime(2026, 11, 30)),
            Sprint(id=2, project_id=2, creator_id=4, name="Private sprint", start_date=datetime(2026, 11, 1), end_date=datetime(2026, 11, 30)),
        ])
        db.session.flush()
        for identifier, status, priority, assignees, sprint, creator in (
            (1, "draft", "low", [], None, 1), (2, "testing", "high", [1, 2], 1, 2),
            (3, "done", "critical", [2], 1, 1), (4, "in_progress", "medium", [1], None, 1),
            (5, "closed", "medium", [], None, 2), (6, "rejected", "low", [], None, 2),
        ):
            req = Requirement(id=identifier, title=f"Requirement {identifier}", project_id=1,
                              req_number=f"ATP{identifier:06}", creator_id=creator, status=status, priority=priority,
                              assignee_ids=assignees, sprint_id=sprint, created_at=datetime(2026, 11, 1),
                              updated_at=datetime(2026, 11, 2), description='<p>Visible <strong>hello</strong> world</p><a href="https://hidden-attribute.example">link</a>')
            req.tags = [db.session.get(Tag, 1 if identifier % 2 else 2)]
            db.session.add(req)
        db.session.add(Requirement(id=7, title="Private", project_id=2, req_number="ATP000007", creator_id=4))
        db.session.commit()
        activate_policy()
    app.config["TEST_HEADERS"] = seed_session(app, "alice")
    app.config["VIEWER_HEADERS"] = seed_session(app, "viewer")
    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


@pytest.fixture
def client(app):
    client = app.test_client(use_cookies=False)
    client.environ_base.update(HTTP_COOKIE=app.config["TEST_HEADERS"]["Cookie"],
                               HTTP_X_CSRF_TOKEN=app.config["TEST_HEADERS"]["X-CSRF-Token"], HTTP_ORIGIN="http://localhost")
    return client


def get_list(client, query=""):
    response = client.get("/api/requirements?project_id=1" + query)
    assert response.status_code == 200, response.json
    return response.json["data"]


def test_project_overview_is_not_page_or_filter_scoped(client):
    data = client.get("/api/requirements/overview?project_id=1&status=done&per_page=1").json["data"]
    assert data == {"total": 6, "unfinished": 3, "testing": 1, "participating": 2}
    assert get_list(client, "&statuses=done")["total"] == 1
    assert client.get("/api/requirements/overview?project_id=2").status_code == 403


def test_metadata_and_readonly_boundaries(app, client):
    metadata = client.get("/api/requirements/metadata?project_id=1").json["data"]
    assert len(metadata["statuses"]) == 8 and metadata["statuses"][0]["label"] == "草稿"
    assert metadata["permissions"]["edit"] is True
    viewer = app.test_client(use_cookies=False)
    headers = app.config["VIEWER_HEADERS"]
    permissions = viewer.get("/api/requirements/metadata?project_id=1", headers=headers).json["data"]["permissions"]
    assert permissions == {"read": True, "create": False, "edit": False, "delete": False, "manage": False, "manage_tags": False}
    assert viewer.post("/api/requirements", json={"project_id": 1, "title": "blocked"}, headers=headers).status_code == 403
    assert viewer.put("/api/requirements/1", json={"version": "1", "title": "blocked"}, headers=headers).status_code == 403
    assert viewer.delete("/api/requirements/1", headers=headers).status_code == 403
    assert client.get("/api/requirements/7?project_id=1").status_code == 403


def test_filter_or_within_field_and_between_fields_and_legacy(client):
    assert [r["id"] for r in get_list(client, "&statuses=testing,done&assignee_ids=1,2&sprint_ids=1&tag_ids=2&keyword=hello world")["items"]] == [2]
    assert get_list(client, "&status=testing&assignee_id=1&sprint_id=1&priority=high")["total"] == 1
    assert get_list(client, "&scope=participating")["total"] == 2
    assert get_list(client, "&scope=created")["total"] == 3
    assert get_list(client, "&sprint_empty=1&assignee_empty=1")["total"] == 3
    recent = get_list(client, "&scope=recent&recent_ids=2,7,1,2,999,3")
    assert [row["id"] for row in recent["items"]] == [2, 1, 3]
    assert get_list(client, "&scope=recent")["total"] == 0
    assert get_list(client, "&id=2&statuses=done")["total"] == 0


def test_plain_text_search_and_literal_wildcards(client):
    assert get_list(client, "&keyword=hello world")["total"] == 6
    assert get_list(client, "&keyword=hidden-attribute")["total"] == 0
    assert get_list(client, "&keyword=strong")["total"] == 0
    assert get_list(client, "&keyword=%25")["total"] == 0
    assert get_list(client, "&keyword=ATP000002")["total"] == 1


@pytest.mark.parametrize("query", ["&sort_by=created_at&sort_order=asc", "&sort_by=updated_at&sort_order=desc",
                                  "&sort_by=priority&sort_order=asc", "&sort_by=priority&sort_order=desc",
                                  "&scope=recent&recent_ids=2,1,5,3"])
def test_stable_paging_and_keyset_neighbors(client, query):
    expected = [row["id"] for row in get_list(client, query)["items"]]
    paged = []
    for page in range(1, (len(expected) + 1) // 2 + 1):
        paged += [row["id"] for row in get_list(client, query + f"&page={page}&per_page=2")["items"]]
    assert paged == expected
    for index, identifier in enumerate(expected):
        neighbors = client.get(f"/api/requirements/{identifier}/neighbors?project_id=1" + query).json["data"]
        assert neighbors == {"matches": True, "previous_id": expected[index - 1] if index else None,
                             "next_id": expected[index + 1] if index + 1 < len(expected) else None}
    assert client.get("/api/requirements/2/neighbors?project_id=1&statuses=done").json["data"]["matches"] is False


def test_neighbors_requires_matching_project_even_when_both_are_readable(app, client):
    with app.app_context():
        db.session.add(ProjectMember(project_id=2, user_id=1, role_id=1))
        db.session.commit()
    assert client.get("/api/requirements?project_id=1").status_code == 200
    assert client.get("/api/requirements?project_id=2").status_code == 200
    assert client.get("/api/requirements/7/neighbors?project_id=2").status_code == 200
    assert client.get("/api/requirements/7/neighbors?project_id=1").status_code == 403
    assert client.get("/api/requirements/1/neighbors?project_id=2").status_code == 403
    assert client.get("/api/requirements/1/neighbors").status_code == 400


@pytest.mark.parametrize("query", ["&statuses=unknown", "&sort_by=title;DROP", "&sort_order=backwards",
                                  "&page=0", "&per_page=101", "&sprint_ids=-1", "&scope=unknown",
                                  "&assignee_ids=1&assignee_empty=1", "&sprint_ids=1&sprint_empty=1",
                                  "&sprint_ids=999999999999999999999999999999"])
def test_invalid_query_is_client_error(client, query):
    assert client.get("/api/requirements?project_id=1" + query).status_code == 400


def test_display_fields_and_versions(client):
    item = client.get("/api/requirements/2").json["data"]
    assert item["version"] == "ATP000002:1"
    assert item["sprint_name"] == "Sprint A"
    assert item["assignees"] == [{"id": 1, "username": "alice"}, {"id": 2, "username": "bob"}]


@pytest.mark.parametrize("payload", [{"title": " "}, {"title": "a" * 201}, {"status": "invented"},
                                     {"priority": "P0"}, {"assignee_ids": [4]}, {"assignee_ids": [5]},
                                     {"assignee_ids": [True]}, {"assignee_ids": [999999999999999999999]},
                                     {"tag_ids": [999]}, {"unexpected": "value"}])
def test_write_validation_rejects_invalid_fields(client, payload):
    response = client.post("/api/requirements", json={"project_id": 1, "title": "Valid", **payload})
    assert response.status_code == 400, response.json


def test_cross_project_reference_rejected_even_without_version(client):
    assert client.put("/api/requirements/1", json={"sprint_id": 2}).status_code == 403
    assert client.post("/api/requirements", json={"project_id": 1, "title": "Invalid", "sprint_id": 2}).status_code == 403


def test_idempotent_create_payload_conflict_and_deleted_replay(app, client):
    payload = {"project_id": 1, "title": "  New requirement  ", "client_request_id": "new-1", "tag_ids": [1]}
    first = client.post("/api/requirements", json=payload)
    assert first.status_code == 201, first.json
    item = first.json["data"]
    assert item["title"] == "New requirement" and item["req_number"] == "ATP000008"
    second = client.post("/api/requirements", json=payload)
    assert second.status_code == 200 and second.json["data"]["id"] == item["id"]
    assert client.post("/api/requirements", json={**payload, "title": "Different"}).status_code == 409
    assert client.delete(f"/api/requirements/{item['id']}").status_code == 200
    replacement = client.post("/api/requirements", json={"project_id": 1, "title": "Different record"})
    assert replacement.status_code == 201
    # SQLite may reuse the deleted row id; the durable number still distinguishes records.
    assert client.post("/api/requirements", json=payload).status_code == 410
    assert client.put(f"/api/requirements/{replacement.json['data']['id']}",
                      json={"title": "Stale overwritten", "version": item["version"]}).status_code == 409
    with app.app_context():
        assert RequirementCreateRequest.query.count() == 1


def test_replay_survives_associated_member_becoming_inactive(app, client):
    payload = {"project_id": 1, "title": "Already created", "assignee_ids": [2], "client_request_id": "member-replay"}
    created = client.post("/api/requirements", json=payload)
    assert created.status_code == 201
    with app.app_context():
        db.session.get(User, 2).is_active = 0
        db.session.commit()
    replay = client.post("/api/requirements", json=payload)
    assert replay.status_code == 200 and replay.json["data"]["id"] == created.json["data"]["id"]
    assert client.post("/api/requirements", json={**payload, "client_request_id": "new-invalid-member"}).status_code == 400


def test_version_conflict_including_relationship_only_updates(client):
    assert client.put("/api/requirements/1", json={"title": "No version"}).status_code == 428
    updated = client.put("/api/requirements/1", json={"tag_ids": [2], "version": "ATP000001:1"})
    assert updated.status_code == 200, updated.json
    assert updated.json["data"]["version"] == "ATP000001:2"
    assert client.put("/api/requirements/1", json={"tag_ids": [1], "version": "ATP000001:1"}).status_code == 409
    assert client.get("/api/requirements/1").json["data"]["tags"][0]["id"] == 2


def test_database_version_guard_blocks_racing_sessions(app):
    with app.app_context(), Session(db.engine) as first, Session(db.engine) as second:
        before = first.get(Requirement, 1)
        stale = second.get(Requirement, 1)
        before.title = "First update"
        first.commit()
        stale.title = "Lost update"
        with pytest.raises(StaleDataError):
            second.commit()
        second.rollback()


def test_rich_text_is_sanitized_and_searchable(client):
    html = '<p onclick="alert(1)"><strong>Safe</strong><img src="javascript:alert(1)" onerror="alert(1)"><a href="javascript:alert(1)">link</a></p><script>alert(1)</script>'
    response = client.post("/api/requirements", json={"project_id": 1, "title": "Rich", "description": html})
    assert response.status_code == 201, response.json
    clean = response.json["data"]["description"]
    assert "<strong>Safe</strong>" in clean
    assert all(unsafe not in clean for unsafe in ("<script", "onclick", "onerror", "javascript:"))
    for value in ("²", "9" * 5000):
        assert "colspan" not in sanitize_description(f'<table><tr><td colspan="{value}">safe</td></tr></table>')


def test_safe_editor_styles_and_image_urls_are_preserved():
    html = '<p style="color: red; text-align: center; position: fixed; background-image: url(https://tracker.invalid)">Text</p>'
    cleaned = sanitize_description(html)
    assert "color: red" in cleaned and "text-align: center" in cleaned
    assert "position" not in cleaned and "background-image" not in cleaned
    image = '<img data-w-e-type="image" data-w-e-is-void="true" src="data:image/png;base64,aGVsbG8=">'
    assert "data:image/png;base64" in sanitize_description(image)
    for url in ("data:text/html;base64,PHNjcmlwdD4=", "data:image/svg+xml;base64,PHN2Zz4=", "javascript:alert(1)"):
        assert "src=" not in sanitize_description(f'<img src="{url}">')
    assert "href=" not in sanitize_description('<a href="data:text/html;base64,PHNjcmlwdD4=">open</a>')


def test_concurrent_create_numbers_and_same_request_are_unique(app):
    # Initialize before threads so this separately exercises steady-state allocation.
    with app.app_context():
        migrate_requirement_schema()
    barrier = Barrier(4)
    headers = app.config["TEST_HEADERS"]
    def create(index, same_key=False):
        with app.test_client(use_cookies=False) as client:
            barrier.wait(timeout=10)
            return client.post("/api/requirements", headers=headers, json={
                "project_id": 1, "title": "Concurrent", "client_request_id": "same" if same_key else f"parallel-{index}"})
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(create, range(4)))
    assert [r.status_code for r in responses] == [201] * 4, [r.json for r in responses]
    assert len({r.json["data"]["req_number"] for r in responses}) == 4
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(lambda index: create(index, True), range(4)))
    assert sorted(r.status_code for r in responses) == [200, 200, 200, 201], [r.json for r in responses]
    assert len({r.json["data"]["id"] for r in responses}) == 1


def test_migration_backfills_legacy_schema_and_preserves_content(tmp_path):
    app = Flask("legacy-requirements")
    app.config.update(SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'legacy.sqlite'}")
    db.init_app(app)
    with app.app_context():
        # Keep dependencies available, then substitute only the old requirements table.
        db.create_all()
        db.session.execute(text("DROP TABLE requirements"))
        db.session.execute(text("CREATE TABLE requirements (id INTEGER PRIMARY KEY, title VARCHAR(200), req_number VARCHAR(20), description TEXT, project_id INTEGER, created_at DATETIME, updated_at DATETIME)"))
        db.session.execute(text("INSERT INTO requirements (id,title,req_number,description,project_id,created_at,updated_at) VALUES (1,'Old','ATP000123','<p>Old <b>text</b></p>',1,'2026-01-01','2026-01-02')"))
        db.session.commit()
        statements = []
        def capture_backfill(connection, cursor, statement, parameters, context, executemany):
            if statement.startswith("UPDATE requirements SET description_text"):
                statements.append(statement)
        event.listen(db.engine, "before_cursor_execute", capture_backfill)
        try:
            migrate_requirement_schema()
            migrate_requirement_schema()
        finally:
            event.remove(db.engine, "before_cursor_execute", capture_backfill)
        row = db.session.execute(text("SELECT revision,description_text,description,created_at,updated_at FROM requirements")).one()
        assert row == (1, "Old text", "<p>Old <b>text</b></p>", "2026-01-01", "2026-01-02")
        assert len(statements) == 1  # A repeated migration does not rewrite backfilled rows.
        assert "updated_at = updated_at" in statements[0]  # MySQL ON UPDATE must be suppressed.
        assert db.session.get(RequirementNumberSequence, 1).value == 123
        db.session.remove()
        db.engine.dispose()


def test_create_all_cannot_upgrade_old_table_and_migration_restores_real_api(app, client):
    with app.app_context():
        db.session.execute(text("ALTER TABLE requirements DROP COLUMN description_text"))
        db.session.execute(text("ALTER TABLE requirements DROP COLUMN revision"))
        db.session.commit()
        # This is the existing application's startup behavior on an old database.
        db.create_all()
        columns = {column["name"] for column in inspect(db.engine).get_columns("requirements")}
        assert "description_text" not in columns and "revision" not in columns
        with pytest.raises(RuntimeError, match="Requirement schema requires migration"):
            check_requirement_schema()
    app.config["PROPAGATE_EXCEPTIONS"] = False
    assert client.get("/api/requirements?project_id=1").status_code == 500
    with app.app_context():
        migrate_requirement_schema()
        check_requirement_schema()
    response = client.get("/api/requirements?project_id=1&keyword=hello world")
    assert response.status_code == 200, response.json
    assert response.json["data"]["total"] == 6
    assert response.json["data"]["items"][0]["version"].endswith(":1")
    assert client.get("/api/requirements/2").status_code == 200
    assert client.get("/api/requirements/overview?project_id=1").status_code == 200
