"""Explicit, additive migration for project defaults; never loads deployment .env."""
import os

from flask import Flask
from sqlalchemy import inspect

from app.models.base import db
from app.models.project_settings import ProjectSettings


def migrate_project_settings_schema():
    """Create the new table once, preserving all existing project data."""
    with db.engine.begin() as connection:
        inspector = inspect(connection)
        missing = [table for table in ("projects", "environments") if not inspector.has_table(table)]
        if missing:
            raise RuntimeError("Initialize the platform schema first; missing: " + ", ".join(missing))
        ProjectSettings.__table__.create(bind=connection, checkfirst=True)
        columns = {column["name"] for column in inspect(connection).get_columns("project_settings")}
        required = set(ProjectSettings.__table__.columns.keys())
        if not required.issubset(columns):
            raise RuntimeError("project_settings has an incompatible partial schema; review it before migration")


def run_migration():
    uri = os.environ.get("PROJECT_SETTINGS_DATABASE_URI")
    if not uri:
        raise SystemExit("PROJECT_SETTINGS_DATABASE_URI is required; no implicit development database fallback")
    app = Flask(__name__)
    app.config.update(SQLALCHEMY_DATABASE_URI=uri, SQLALCHEMY_TRACK_MODIFICATIONS=False)
    db.init_app(app)
    with app.app_context():
        migrate_project_settings_schema()
    print("Project settings schema ready (existing project data unchanged)")


if __name__ == "__main__":
    run_migration()
