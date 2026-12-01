"""Add script columns explicitly: API_SCRIPT_DATABASE_URI=... python -m app.migrations.api_scripts_migration."""
import os
from flask import Flask
from sqlalchemy import inspect, text
from app.models.base import db


def migrate_api_scripts_schema():
    with db.engine.begin() as connection:
        columns = {item['name'] for item in inspect(connection).get_columns('apis')}
        for name in ('pre_script', 'post_script'):
            if name not in columns:
                connection.execute(text(f'ALTER TABLE apis ADD COLUMN {name} JSON NULL'))


def run_migration():
    uri = os.environ.get('API_SCRIPT_DATABASE_URI')
    if not uri: raise SystemExit('Set API_SCRIPT_DATABASE_URI to the intended database explicitly')
    application = Flask(__name__)
    application.config['SQLALCHEMY_DATABASE_URI'] = uri
    db.init_app(application)
    with application.app_context(): migrate_api_scripts_schema()
    print('API script columns ready')


if __name__ == '__main__': run_migration()
