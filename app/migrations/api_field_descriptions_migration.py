"""Add editor metadata without rewriting API requests or cases.

Run ``python -m app.migrations.api_field_descriptions_migration`` with an
explicit API_FIELD_DESCRIPTIONS_DATABASE_URI. Never loads .env or the web app.
"""
import os

from flask import Flask
from sqlalchemy import inspect, text

from app.models.base import db


def migrate_api_field_descriptions_schema():
    dialect = db.engine.dialect.name
    if dialect not in {'sqlite', 'mysql', 'mariadb'}:
        raise RuntimeError(f'Field descriptions migration does not support database dialect: {dialect}')
    with db.engine.begin() as connection:
        inspector = inspect(connection)
        missing = [table for table in ('apis', 'test_cases') if not inspector.has_table(table)]
        if missing:
            raise RuntimeError('Initialize the platform schema before migration; missing tables: ' + ', '.join(missing))
        for table in ('apis', 'test_cases'):
            if 'field_descriptions' not in {column['name'] for column in inspector.get_columns(table)}:
                connection.execute(text(f'ALTER TABLE {table} ADD COLUMN field_descriptions JSON NULL'))


def run_migration():
    uri = os.environ.get('API_FIELD_DESCRIPTIONS_DATABASE_URI')
    if not uri:
        raise SystemExit('API_FIELD_DESCRIPTIONS_DATABASE_URI is required; no implicit development database fallback')
    application = Flask(__name__)
    application.config.update(SQLALCHEMY_DATABASE_URI=uri, SQLALCHEMY_TRACK_MODIFICATIONS=False)
    db.init_app(application)
    with application.app_context():
        migrate_api_field_descriptions_schema()
    print('API and case field descriptions ready (existing requests unchanged)')


if __name__ == '__main__':
    run_migration()
