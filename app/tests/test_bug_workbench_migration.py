"""Upgrade legacy bugs losslessly and keep workbench data scoped to its project."""
import pytest
from flask import Flask
from sqlalchemy import Column, ForeignKey, Integer, MetaData, Table, event, inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.models.base import db
from app.models.bug import Bug
from app.models.bug_workbench import BugActivity, BugComment, BugCreateRequest, BugPersonalMark, BugView
from app.migrations.bug_workbench_migration import (
    ADDED_COLUMNS, WORKBENCH_MODELS, bug_workbench_migration_plan,
    check_bug_workbench_schema, migrate_bug_workbench_schema, run_migration,
)


@pytest.fixture
def legacy_database(tmp_path):
    app = Flask("legacy-bug-migration")
    app.config.update(SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'legacy.sqlite'}",
                      SQLALCHEMY_TRACK_MODIFICATIONS=False)
    db.init_app(app)
    with app.app_context():
        with db.engine.begin() as connection:
            connection.execute(text("PRAGMA foreign_keys=ON"))
            connection.execute(text("CREATE TABLE projects (id INTEGER PRIMARY KEY, name TEXT)"))
            connection.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT)"))
            connection.execute(text("CREATE TABLE api_folders (id INTEGER PRIMARY KEY, name TEXT, "
                                    "project_id INTEGER REFERENCES projects(id), parent_id INTEGER REFERENCES api_folders(id))"))
            connection.execute(text("CREATE TABLE apis (id INTEGER PRIMARY KEY, name TEXT, folder_id INTEGER REFERENCES api_folders(id))"))
            metadata = MetaData()
            for name in ("projects", "users", "api_folders"):
                Table(name, metadata, Column("id", Integer, primary_key=True))
            Table("bugs", metadata, *[
                Column(column.name, column.type, *(ForeignKey(fk.target_fullname) for fk in column.foreign_keys),
                       nullable=column.nullable, primary_key=column.primary_key)
                for column in Bug.__table__.columns if column.name not in ADDED_COLUMNS
            ]).create(connection)
            connection.execute(text("INSERT INTO projects VALUES (1, 'One'), (2, 'Two')"))
            connection.execute(text("INSERT INTO users VALUES (1, 'Reporter')"))
            connection.execute(text("INSERT INTO api_folders VALUES (8, 'Root', 1, NULL), (10, 'Child', 1, 8), (20, 'Private', 2, NULL)"))
            connection.execute(text("INSERT INTO apis VALUES (3, 'Existing API', 10)"))
            connection.execute(text(
                "INSERT INTO bugs (id,title,description,project_id,status,priority,severity,category,module,folder_id,"
                "reporter_id,tags,attachments,related_apis,related_test_cases,created_at,updated_at) VALUES "
                "(7,'Historical bug','Reproduction evidence',1,'resolved','high','major','Existing category','Original module',10,"
                "1,'[\"preserve\"]','[]','[3]','[]','2026-01-01 10:00:00','2026-02-01 12:00:00')"
            ))
        yield app
        db.session.remove()
        db.engine.dispose()


def table_snapshot(table):
    with db.engine.connect() as connection:
        return [dict(row) for row in connection.execute(text(f"SELECT * FROM {table} ORDER BY id")).mappings()]


def test_plan_and_check_are_read_only_before_migration(legacy_database):
    before = table_snapshot("bugs")
    tables = inspect(db.engine).get_table_names()
    plan = bug_workbench_migration_plan()
    assert set(plan["add_columns"]) == set(ADDED_COLUMNS)
    assert plan["detach_folder_links"] == 1
    assert set(plan["create_tables"]) == {model.__tablename__ for model in WORKBENCH_MODELS}
    with pytest.raises(RuntimeError, match="BUG_WORKBENCH_DATABASE_URI"):
        check_bug_workbench_schema()
    assert inspect(db.engine).get_table_names() == tables
    assert table_snapshot("bugs") == before


def test_upgrade_archives_folder_context_preserves_bug_and_api_data_and_is_repeatable(legacy_database):
    before = table_snapshot("bugs")[0]
    folders_before, apis_before = table_snapshot("api_folders"), table_snapshot("apis")
    migrate_bug_workbench_schema()
    after = table_snapshot("bugs")[0]
    assert {key: after[key] for key in before if key != "folder_id"} == {
        key: value for key, value in before.items() if key != "folder_id"
    }
    assert after["folder_id"] is None
    assert after["legacy_folder_id"] == 10
    assert after["legacy_folder_path"] == "Root / Child"
    assert after["revision"] == 1
    assert after["status_changed_at"] is None  # Do not invent an old status entry time.
    assert table_snapshot("api_folders") == folders_before
    assert table_snapshot("apis") == apis_before
    check_bug_workbench_schema()

    updates = []

    def capture(_, __, statement, *args):
        if statement.lstrip().upper().startswith("UPDATE BUGS"):
            updates.append(statement)

    event.listen(db.engine, "before_cursor_execute", capture)
    try:
        migrate_bug_workbench_schema()
    finally:
        event.remove(db.engine, "before_cursor_execute", capture)
    assert not updates
    assert table_snapshot("bugs")[0] == after
    assert bug_workbench_migration_plan() == {
        "add_columns": [], "create_tables": [], "create_indexes": [], "detach_folder_links": 0,
    }
    with db.engine.begin() as connection:
        with pytest.raises(IntegrityError):
            connection.execute(text("UPDATE bugs SET verifier_id=999 WHERE id=7"))
        # Removing an interface directory after upgrade cannot change a bug.
        connection.execute(text("UPDATE apis SET folder_id=NULL WHERE id=3"))
        connection.execute(text("DELETE FROM api_folders WHERE id=10"))
    assert table_snapshot("bugs")[0] == after


def test_cross_project_legacy_folder_is_archived_without_leaking_its_name(legacy_database):
    with db.engine.begin() as connection:
        connection.execute(text("UPDATE bugs SET folder_id=20 WHERE id=7"))
    migrate_bug_workbench_schema()
    bug = table_snapshot("bugs")[0]
    assert bug["legacy_folder_id"] == 20
    assert bug["legacy_folder_path"] == "[unavailable:20]"
    assert "Private" not in bug["legacy_folder_path"]


def test_partial_sqlite_verifier_column_without_fk_requires_explicit_repair(legacy_database):
    with db.engine.begin() as connection:
        connection.execute(text("ALTER TABLE bugs ADD COLUMN verifier_id INTEGER NULL"))
    with pytest.raises(RuntimeError, match="reviewed table rebuild"):
        migrate_bug_workbench_schema()
    assert "revision" not in {c["name"] for c in inspect(db.engine).get_columns("bugs")}
    assert table_snapshot("bugs")[0]["folder_id"] == 10


def test_cli_requires_explicit_target_database(monkeypatch):
    monkeypatch.delenv("BUG_WORKBENCH_DATABASE_URI", raising=False)
    with pytest.raises(SystemExit, match="BUG_WORKBENCH_DATABASE_URI is required"):
        run_migration([])


# Real authenticated routes with foreign-key enforcement verify cleanup, not
# merely the shape of a SQL helper. The imported fixture seeds two projects.
from app.tests.test_requirement_workbench import app, client
from app.tests.test_requirement_project_cleanup import populated_projects


@pytest.fixture
def bug_collaboration(app, populated_projects):
    with app.app_context():
        for project_id, bug_id in ((1, 10), (2, 20)):
            db.session.add_all([
                BugPersonalMark(bug_id=bug_id, user_id=1, followed=True, favorited=True),
                BugComment(bug_id=bug_id, author_id=1, content="Discuss", request_key="comment"),
                BugActivity(bug_id=bug_id, actor_id=1, action="create", changes=[]),
                BugView(project_id=project_id, owner_id=1, name="My view", config={"scope": "all"}),
                BugCreateRequest(project_id=project_id, creator_id=1, request_key="create", fingerprint="original", bug_id=bug_id),
            ])
        db.session.commit()


def test_project_deletion_removes_only_owned_bug_collaboration(app, client, bug_collaboration):
    response = client.delete("/api/projects/1")
    assert response.status_code == 200, response.json
    with app.app_context():
        for model in (BugPersonalMark, BugComment, BugActivity):
            assert [row.bug_id for row in model.query.all()] == [20]
        for model in (BugView, BugCreateRequest):
            assert [row.project_id for row in model.query.all()] == [2]
        assert db.session.execute(text("PRAGMA foreign_key_check")).all() == []


def test_failed_project_deletion_restores_bug_collaboration(app, client, bug_collaboration):
    with app.app_context():
        before = {model.__tablename__: db.session.execute(select(model.__table__)).all() for model in WORKBENCH_MODELS}
        engine = db.engine

    def fail_final_delete(_, __, statement, *args):
        if statement.lstrip().lower().startswith("delete from projects"):
            raise RuntimeError("Simulated delete failure")

    event.listen(engine, "before_cursor_execute", fail_final_delete)
    try:
        response = client.delete("/api/projects/1")
    finally:
        event.remove(engine, "before_cursor_execute", fail_final_delete)
    assert response.status_code == 500
    with app.app_context():
        after = {model.__tablename__: db.session.execute(select(model.__table__)).all() for model in WORKBENCH_MODELS}
        assert after == before
        assert db.session.execute(text("PRAGMA foreign_key_check")).all() == []


def test_api_folder_rename_and_delete_cannot_change_migrated_bug(app, client, populated_projects):
    from app.models.api import Api
    from app.models.api_folder import ApiFolder
    from app.routes.api_folder import folder_blp

    app.register_blueprint(folder_blp)
    with app.app_context():
        db.session.add(ApiFolder(id=99, project_id=1, name="Old classification"))
        db.session.flush()
        db.session.add(Api(id=99, project_id=1, name="Source", path="/source", folder_id=99))
        old_bug = db.session.get(Bug, 10)
        old_bug.folder_id = 99
        db.session.commit()
        migrate_bug_workbench_schema()
        before = db.session.execute(select(Bug.__table__).where(Bug.id == 10)).one()
        assert before.folder_id is None and before.legacy_folder_id == 99

    renamed = client.put("/api/projects/1/folders/99", json={"name": "API renamed"})
    assert renamed.status_code == 200, renamed.json
    deleted = client.delete("/api/projects/1/folders/99")
    assert deleted.status_code == 200, deleted.json
    with app.app_context():
        assert db.session.execute(select(Bug.__table__).where(Bug.id == 10)).one() == before
        assert db.session.get(Api, 99).folder_id is None
        assert db.session.get(ApiFolder, 99) is None
        assert db.session.execute(text("PRAGMA foreign_key_check")).all() == []
