"""Idempotent additive migration for automation workflow nodes.

AUTOMATION_DATABASE_URI=... python -m app.migrations.automation_steps_migration
"""
import os
from flask import Flask
from sqlalchemy import inspect, text
from app.models.base import db


def migrate_automation_steps_schema():
    with db.engine.begin() as connection:
        columns = {column['name'] for column in inspect(connection).get_columns('automation_task_cases')}
        additions = {
            'enabled': 'BOOLEAN NOT NULL DEFAULT 1',
            'step_type': 'VARCHAR(20) NULL',
            'name': 'VARCHAR(200) NULL',
            'config': 'JSON NULL',
            'parent_id': 'INTEGER NULL',
            'branch': "VARCHAR(20) NOT NULL DEFAULT 'children'",
        }
        for name, definition in additions.items():
            if name not in columns:
                connection.execute(text(f'ALTER TABLE automation_task_cases ADD COLUMN {name} {definition}'))
        indexes = {index['name'] for index in inspect(connection).get_indexes('automation_task_cases')}
        if 'ix_automation_task_cases_parent_id' not in indexes:
            connection.execute(text('CREATE INDEX ix_automation_task_cases_parent_id ON automation_task_cases (parent_id)'))


if __name__ == '__main__':
    uri = os.environ.get('AUTOMATION_DATABASE_URI')
    if not uri:
        raise SystemExit('Set AUTOMATION_DATABASE_URI to the intended database explicitly')
    application = Flask(__name__)
    application.config['SQLALCHEMY_DATABASE_URI'] = uri
    db.init_app(application)
    with application.app_context():
        migrate_automation_steps_schema()
    print('Automation step schema ready')
