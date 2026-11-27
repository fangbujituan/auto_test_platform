"""Idempotently create the evaluations table; existing business tables are untouched.

Run with ``python -m app.migrations.evaluation_migration``. Normal application
startup also creates missing tables through the existing ``db.create_all``.
"""
import os

from flask import Flask
from sqlalchemy import inspect, text

from app.config.settings import config
from app.models.base import db
from app.models.evaluation import Evaluation


def migrate_evaluation_schema():
    """Also upgrade a table created by the development server during rollout."""
    Evaluation.__table__.create(bind=db.engine, checkfirst=True)
    columns = {column["name"]: column for column in inspect(db.engine).get_columns("evaluations")}
    if "is_demo" not in columns:
        db.session.execute(text("ALTER TABLE evaluations ADD COLUMN is_demo BOOLEAN NOT NULL DEFAULT 0"))
        db.session.commit()
    if "source" not in columns:
        db.session.execute(text("ALTER TABLE evaluations ADD COLUMN source JSON"))
        db.session.commit()
    if "agent_id" not in columns:
        db.session.execute(text("ALTER TABLE evaluations ADD COLUMN agent_id VARCHAR(100)"))
        db.session.commit()
    db.session.execute(text("UPDATE evaluations SET source = :empty WHERE source IS NULL"), {"empty": "{}"})
    db.session.commit()
    if db.engine.dialect.name in ("mysql", "mariadb"):
        if (getattr(columns["object_value"]["type"], "length", 0) or 0) < 2000:
            db.session.execute(text("ALTER TABLE evaluations MODIFY COLUMN object_value VARCHAR(2000) NOT NULL"))
            db.session.commit()
    # SQLite does not enforce VARCHAR length; no table rebuild is necessary.


def run_migration(config_name=None):
    app = Flask(__name__)
    app.config.from_object(config[config_name or os.getenv("FLASK_ENV") or "development"])
    db.init_app(app)
    with app.app_context():
        migrate_evaluation_schema()
    print("[OK] evaluations table is ready")


if __name__ == "__main__":
    run_migration()
