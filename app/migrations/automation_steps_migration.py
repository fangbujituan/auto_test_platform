"""Idempotent additive migration for automation step switches.

AUTOMATION_DATABASE_URI=... python -m app.migrations.automation_steps_migration
"""
import os
from flask import Flask
from sqlalchemy import inspect, text
from app.models.base import db


def migrate_automation_steps_schema():
    with db.engine.begin() as connection:
        columns = {column['name'] for column in inspect(connection).get_columns('automation_task_cases')}
        if 'enabled' not in columns:
            connection.execute(text('ALTER TABLE automation_task_cases ADD COLUMN enabled BOOLEAN NOT NULL DEFAULT 1'))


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
