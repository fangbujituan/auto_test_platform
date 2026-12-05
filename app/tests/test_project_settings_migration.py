"""The project settings migration is additive, explicit and repeatable."""
from flask import Flask
import pytest
from sqlalchemy import inspect, text

from app.models.base import db
from app.migrations.project_settings_migration import migrate_project_settings_schema, run_migration


@pytest.fixture
def legacy_database(tmp_path):
    app = Flask("legacy-project-settings")
    app.config.update(SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'legacy.sqlite'}",
                      SQLALCHEMY_TRACK_MODIFICATIONS=False)
    db.init_app(app)
    with app.app_context():
        with db.engine.begin() as connection:
            connection.execute(text("CREATE TABLE projects (id INTEGER PRIMARY KEY, name TEXT, description TEXT)"))
            connection.execute(text("CREATE TABLE environments (id INTEGER PRIMARY KEY, project_id INTEGER, name TEXT)"))
            connection.execute(text("INSERT INTO projects VALUES (1, 'Existing project', 'Preserved')"))
            connection.execute(text("INSERT INTO environments VALUES (1, 1, 'Development')"))
        yield
        db.session.remove()
        db.engine.dispose()


def test_migration_is_repeatable_and_does_not_rewrite_existing_data(legacy_database):
    with db.engine.connect() as connection:
        before = connection.execute(text("SELECT * FROM projects")).all()
    migrate_project_settings_schema()
    with db.engine.begin() as connection:
        connection.execute(text("INSERT INTO project_settings (project_id, icon, request_timeout, updated_at) "
                                "VALUES (1, 'flag', 65, '2026-12-06 00:00:00')"))
        saved = connection.execute(text("SELECT * FROM project_settings")).all()
    migrate_project_settings_schema()
    with db.engine.connect() as connection:
        assert connection.execute(text("SELECT * FROM projects")).all() == before
        assert connection.execute(text("SELECT * FROM project_settings")).all() == saved
    assert "project_settings" in inspect(db.engine).get_table_names()


def test_migration_requires_explicit_database(monkeypatch):
    monkeypatch.delenv("PROJECT_SETTINGS_DATABASE_URI", raising=False)
    with pytest.raises(SystemExit, match="PROJECT_SETTINGS_DATABASE_URI is required"):
        run_migration()
