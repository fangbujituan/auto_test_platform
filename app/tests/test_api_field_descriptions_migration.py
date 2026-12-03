"""Only explicit temporary SQLite schemas are upgraded in these tests."""
import pytest
from flask import Flask
from sqlalchemy import inspect, text

from app.models.base import db
from app.migrations.api_field_descriptions_migration import migrate_api_field_descriptions_schema, run_migration


@pytest.fixture
def old_database(tmp_path):
    application = Flask('field-descriptions-migration')
    application.config.update(SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'old.sqlite'}", SQLALCHEMY_TRACK_MODIFICATIONS=False)
    db.init_app(application)
    with application.app_context():
        with db.engine.begin() as connection:
            for table in ('apis', 'test_cases'):
                connection.execute(text(f'CREATE TABLE {table} (id INTEGER PRIMARY KEY, name TEXT, body JSON, updated_at TEXT)'))
                connection.execute(text(f"INSERT INTO {table} VALUES (1, 'Original', :body, '2026-01-01')"), {'body': '{"quantity": 2}'})
        yield application
        db.session.remove()
        db.engine.dispose()


def test_migration_is_additive_idempotent_and_preserves_saved_annotations(old_database):
    migrate_api_field_descriptions_schema()
    with db.engine.begin() as connection:
        connection.execute(text("UPDATE apis SET field_descriptions = :metadata"), {'metadata': '{"params":{"page":"Page"}}'})
    migrate_api_field_descriptions_schema()
    for table in ('apis', 'test_cases'):
        columns = inspect(db.engine).get_columns(table)
        assert sum(column['name'] == 'field_descriptions' for column in columns) == 1
        assert next(column for column in columns if column['name'] == 'field_descriptions')['nullable']
        with db.engine.connect() as connection:
            row = connection.execute(text(f'SELECT * FROM {table}')).mappings().one()
        assert (row['id'], row['name'], row['body'], row['updated_at']) == (1, 'Original', '{"quantity": 2}', '2026-01-01')
        assert row['field_descriptions'] == ('{"params":{"page":"Page"}}' if table == 'apis' else None)


def test_missing_table_is_rejected_before_any_column_is_added(old_database):
    with db.engine.begin() as connection:
        connection.execute(text('DROP TABLE test_cases'))
    with pytest.raises(RuntimeError, match='missing tables: test_cases'):
        migrate_api_field_descriptions_schema()
    assert 'field_descriptions' not in {column['name'] for column in inspect(db.engine).get_columns('apis')}


def test_migration_requires_explicit_target_database(monkeypatch):
    monkeypatch.delenv('API_FIELD_DESCRIPTIONS_DATABASE_URI', raising=False)
    with pytest.raises(SystemExit, match='API_FIELD_DESCRIPTIONS_DATABASE_URI is required'):
        run_migration()
