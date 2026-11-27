"""Additive API engine v2 schema; no historical evidence is invented.

Run explicitly with API_ENGINE_DATABASE_URI pointing at the intended database:
``python -m app.migrations.api_engine_migration``. No .env is loaded here.
"""
import os

from flask import Flask, current_app
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.models.base import db
from app.models.api_engine_run import ApiEngineHostState, ApiEngineRun, ApiEngineStep, ApiEngineAttempt


def migrate_api_engine_schema():
    for model in (ApiEngineHostState, ApiEngineRun, ApiEngineStep, ApiEngineAttempt):
        model.__table__.create(bind=db.engine, checkfirst=True)
        existing = {column["name"] for column in inspect(db.engine).get_columns(model.__tablename__)}
        missing = set(model.__table__.columns.keys()) - existing
        if missing:
            raise RuntimeError(f"Incompatible API engine schema: {model.__tablename__}; missing {sorted(missing)}")
        actual_unique = {tuple(item["column_names"]) for item in inspect(db.engine).get_unique_constraints(model.__tablename__)}
        actual_unique.update(tuple(item["column_names"]) for item in inspect(db.engine).get_indexes(model.__tablename__) if item.get("unique"))
        from sqlalchemy import UniqueConstraint
        for constraint in model.__table__.constraints:
            if isinstance(constraint, UniqueConstraint) and tuple(column.name for column in constraint.columns) not in actual_unique:
                raise RuntimeError(f"Missing API engine unique constraint: {model.__tablename__}")
    if db.engine.dialect.name in {"mysql", "mariadb"}:
        from sqlalchemy.dialects.mysql import MEDIUMTEXT, LONGTEXT
        column = next(item for item in inspect(db.engine).get_columns("api_engine_runs") if item["name"] == "input_ciphertext")
        if not isinstance(column["type"], (MEDIUMTEXT, LONGTEXT)):
            db.session.execute(text("ALTER TABLE api_engine_runs MODIFY COLUMN input_ciphertext MEDIUMTEXT NOT NULL"))
            db.session.commit()
    domain = current_app.config.get("API_ENGINE_DOMAIN", "atp")
    if db.session.get(ApiEngineHostState, domain) is None:
        db.session.add(ApiEngineHostState(domain=domain, inflight=0, running=0))
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()  # Another application initialized the same host domain.


def run_migration():
    uri = os.environ.get("API_ENGINE_DATABASE_URI")
    if not uri:
        raise SystemExit("API_ENGINE_DATABASE_URI is required; no implicit development database fallback")
    app = Flask(__name__)
    app.config.update(SQLALCHEMY_DATABASE_URI=uri, SQLALCHEMY_TRACK_MODIFICATIONS=False,
                      API_ENGINE_DOMAIN=os.environ.get("API_ENGINE_DOMAIN", "atp"))
    db.init_app(app)
    with app.app_context():
        migrate_api_engine_schema()
    print("API engine schema ready (historical tables unchanged)")


if __name__ == "__main__":
    run_migration()
