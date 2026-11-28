"""Explicit, additive migration for cases derived from an API definition.

Run with ``API_CASE_DATABASE_URI`` pointing at the intended database:
``python -m app.migrations.api_case_migration``. This module never loads .env
or the web application, and never selects a development database implicitly.
"""
import os

from flask import Flask
from sqlalchemy import inspect, text

from app.models.base import db


def _api_foreign_key(inspector):
    for foreign_key in inspector.get_foreign_keys("test_cases"):
        if foreign_key.get("constrained_columns") == ["api_id"]:
            ondelete = foreign_key.get("options", {}).get("ondelete") or "RESTRICT"
            if inspector.bind.dialect.name == "sqlite":
                # SQLite reflection may omit options for ALTER-added inline FKs.
                rows = inspector.bind.execute(text("PRAGMA foreign_key_list(test_cases)")).mappings()
                ondelete = next(row["on_delete"] for row in rows if row["from"] == "api_id")
            if (foreign_key.get("referred_table") != "apis"
                    or foreign_key.get("referred_columns") != ["id"]
                    or ondelete.upper() not in {"RESTRICT", "NO ACTION"}):
                raise RuntimeError("test_cases.api_id has an incompatible foreign key; review it before migration")
            return foreign_key
    return None


def migrate_api_case_schema():
    """Add nullable inheritance columns without changing existing case data.

    SQLite can add a nullable REFERENCES column, but cannot attach a foreign key
    to an already-existing column. Such a partial/custom schema is rejected
    explicitly instead of reporting success without the required constraint.
    """
    dialect = db.engine.dialect.name
    if dialect not in {"sqlite", "mysql", "mariadb"}:
        raise RuntimeError(f"API case migration does not support database dialect: {dialect}")

    with db.engine.begin() as connection:
        inspector = inspect(connection)
        missing = [table for table in ("apis", "test_cases") if not inspector.has_table(table)]
        if missing:
            raise RuntimeError(f"Initialize the platform schema before migration; missing tables: {', '.join(missing)}")

        columns = {column["name"] for column in inspector.get_columns("test_cases")}
        foreign_key = _api_foreign_key(inspector)
        if dialect == "sqlite" and "api_id" in columns and foreign_key is None:
            raise RuntimeError("SQLite test_cases.api_id already exists without its foreign key; "
                               "a reviewed table rebuild is required before migration")

        if "api_id" not in columns:
            declaration = "api_id INTEGER NULL"
            if dialect == "sqlite":
                declaration += " REFERENCES apis(id) ON DELETE RESTRICT"
            connection.execute(text(f"ALTER TABLE test_cases ADD COLUMN {declaration}"))

        for column in ("request_overrides", "response_snapshot"):
            if column not in columns:
                connection.execute(text(f"ALTER TABLE test_cases ADD COLUMN {column} JSON NULL"))

        inspector = inspect(connection)
        if dialect in {"mysql", "mariadb"} and _api_foreign_key(inspector) is None:
            connection.execute(text(
                "ALTER TABLE test_cases ADD CONSTRAINT fk_test_cases_api_id "
                "FOREIGN KEY (api_id) REFERENCES apis(id) ON DELETE RESTRICT"
            ))

        indexes = inspect(connection).get_indexes("test_cases")
        if not any(index.get("column_names") == ["api_id"] for index in indexes):
            connection.execute(text("CREATE INDEX ix_test_cases_api_id ON test_cases (api_id)"))


def run_migration():
    uri = os.environ.get("API_CASE_DATABASE_URI")
    if not uri:
        raise SystemExit("API_CASE_DATABASE_URI is required; no implicit development database fallback")
    app = Flask(__name__)
    app.config.update(SQLALCHEMY_DATABASE_URI=uri, SQLALCHEMY_TRACK_MODIFICATIONS=False)
    db.init_app(app)
    with app.app_context():
        migrate_api_case_schema()
    print("API case schema ready (existing cases and results unchanged)")


if __name__ == "__main__":
    run_migration()
