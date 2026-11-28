"""Upgrade an existing database without rewriting standalone cases or evidence."""
import pytest
from flask import Flask
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.models.base import db
from app.migrations.api_case_migration import migrate_api_case_schema, run_migration


@pytest.fixture
def legacy_database(tmp_path):
    app = Flask("api-case-migration")
    app.config.update(SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'legacy.sqlite'}",
                      SQLALCHEMY_TRACK_MODIFICATIONS=False)
    db.init_app(app)
    with app.app_context():
        with db.engine.begin() as connection:
            connection.execute(text("PRAGMA foreign_keys=ON"))
            connection.execute(text("CREATE TABLE apis (id INTEGER PRIMARY KEY, name TEXT NOT NULL)"))
            connection.execute(text("CREATE TABLE test_cases (id INTEGER PRIMARY KEY, name TEXT NOT NULL, "
                                    "url TEXT NOT NULL, expected_status INTEGER, expected_response JSON, "
                                    "created_at DATETIME, updated_at DATETIME)"))
            connection.execute(text("INSERT INTO apis (id, name) VALUES (1, 'Source API')"))
            connection.execute(text("INSERT INTO test_cases VALUES "
                                    "(7, 'Existing standalone case', '/legacy', 201, :response, "
                                    "'2026-01-01 10:00:00', '2026-02-01 10:00:00')"),
                               {"response": '{"ok":true}'})
        yield app
        db.session.remove()
        db.engine.dispose()


def test_migration_is_idempotent_and_preserves_old_cases(legacy_database):
    with db.engine.connect() as connection:
        before = connection.execute(text("SELECT * FROM test_cases WHERE id = 7")).mappings().one()

    migrate_api_case_schema()
    migrate_api_case_schema()

    inspector = inspect(db.engine)
    assert {column["name"] for column in inspector.get_columns("test_cases")} >= {
        "api_id", "request_overrides", "response_snapshot"
    }
    assert sum(index["column_names"] == ["api_id"] for index in inspector.get_indexes("test_cases")) == 1
    foreign_key = next(fk for fk in inspector.get_foreign_keys("test_cases") if fk["constrained_columns"] == ["api_id"])
    assert foreign_key["referred_table"] == "apis"
    with db.engine.connect() as connection:
        foreign_key_row = next(row for row in connection.execute(text("PRAGMA foreign_key_list(test_cases)")).mappings()
                               if row["from"] == "api_id")
        assert foreign_key_row["on_delete"] == "RESTRICT"
        after = connection.execute(text("SELECT * FROM test_cases WHERE id = 7")).mappings().one()
        assert {key: after[key] for key in before} == dict(before)
        assert after["api_id"] is None
        assert after["request_overrides"] is None
        assert after["response_snapshot"] is None


def test_migrated_foreign_key_restricts_source_deletion(legacy_database):
    migrate_api_case_schema()
    with db.engine.begin() as connection:
        connection.execute(text("PRAGMA foreign_keys=ON"))
        connection.execute(text("INSERT INTO test_cases (id,name,url,api_id) VALUES (8,'Derived','/derived',1)"))
        with pytest.raises(IntegrityError):
            connection.execute(text("DELETE FROM apis WHERE id = 1"))
        with pytest.raises(IntegrityError):
            connection.execute(text("INSERT INTO test_cases (id,name,url,api_id) VALUES (9,'Invalid','/',999)"))


def test_partial_sqlite_schema_without_foreign_key_is_not_silently_accepted(legacy_database):
    with db.engine.begin() as connection:
        connection.execute(text("ALTER TABLE test_cases ADD COLUMN api_id INTEGER NULL"))
    with pytest.raises(RuntimeError, match="reviewed table rebuild"):
        migrate_api_case_schema()
    assert "request_overrides" not in {column["name"] for column in inspect(db.engine).get_columns("test_cases")}


def test_cli_requires_an_explicit_database(monkeypatch):
    monkeypatch.delenv("API_CASE_DATABASE_URI", raising=False)
    with pytest.raises(SystemExit, match="API_CASE_DATABASE_URI is required"):
        run_migration()
