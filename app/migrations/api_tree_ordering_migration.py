"""Add API/case tree positions without rewriting existing data.

Run with API_TREE_DATABASE_URI explicitly pointing to the intended database:
python -m app.migrations.api_tree_ordering_migration
"""
import os

from flask import Flask
from sqlalchemy import inspect, text

from app.models.base import db


def migrate_api_tree_ordering_schema():
    with db.engine.begin() as connection:
        inspector = inspect(connection)
        tables = ('apis', 'test_cases')
        missing = [table for table in tables if not inspector.has_table(table)]
        if missing:
            raise RuntimeError('Initialize the platform schema first; missing tables: ' + ', '.join(missing))
        for table in tables:
            columns = {column['name'] for column in inspector.get_columns(table)}
            if 'sort_order' not in columns:
                connection.execute(text(f'ALTER TABLE {table} ADD COLUMN sort_order INTEGER NOT NULL DEFAULT 0'))


if __name__ == '__main__':
    uri = os.environ.get('API_TREE_DATABASE_URI')
    if not uri:
        raise SystemExit('Set API_TREE_DATABASE_URI to the intended database explicitly')
    application = Flask(__name__)
    application.config['SQLALCHEMY_DATABASE_URI'] = uri
    db.init_app(application)
    with application.app_context():
        migrate_api_tree_ordering_schema()
    print('API tree ordering schema ready (existing data unchanged)')
