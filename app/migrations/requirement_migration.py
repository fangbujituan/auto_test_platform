"""Explicit, repeatable requirement schema upgrade.

Run ``REQUIREMENT_DATABASE_URI=... python -m app.migrations.requirement_migration``.
There is no implicit database fallback and application startup never runs this migration.
Existing descriptions and audit timestamps are preserved; search text is derived safely.
"""
import os
import re

from flask import Flask
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.models.base import db
from app.models.requirement import Requirement, RequirementCreateRequest, RequirementNumberSequence
from app.models.requirement_collaboration import (RequirementView, RequirementComment, RequirementRelation,
    RequirementBatchRequest, RequirementBatchItem)
from app.models.operation_log import OperationLog
from app.models.managed_case_execution import ManagedCaseExecution, ManagedCaseExecutionRound
from app.models.requirement_extension import (RequirementSettings, RequirementExtension,
    RequirementPersonalMark, RequirementStatusEvent)
from app.services.requirement_content import description_plain_text, sanitize_description


def check_requirement_schema():
    """Read-only schema diagnostic used by explicit upgrade verification."""
    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())
    required = {
        "requirements": {"revision", "description_text", "owner_id", "planned_start_date", "planned_end_date"},
        "requirement_number_sequence": set(RequirementNumberSequence.__table__.columns.keys()),
        "requirement_create_requests": set(RequirementCreateRequest.__table__.columns.keys()),
        "test_case_management": {"execution_identity"},
    }
    for model in (RequirementView, RequirementComment, RequirementRelation, RequirementBatchRequest, RequirementBatchItem,
                  RequirementSettings, RequirementExtension, RequirementPersonalMark, RequirementStatusEvent,
                  ManagedCaseExecution, ManagedCaseExecutionRound):
        required[model.__tablename__] = set(model.__table__.columns.keys())
    missing = []
    for table, columns in required.items():
        if table not in tables:
            missing.append(table)
            continue
        actual = {column["name"] for column in inspector.get_columns(table)}
        missing.extend(f"{table}.{column}" for column in sorted(columns - actual))
    if missing:
        raise RuntimeError(
            "Requirement schema requires migration: set REQUIREMENT_DATABASE_URI and run "
            "python -m app.migrations.requirement_migration; missing " + ", ".join(missing)
        )


def migrate_requirement_schema():
    if db.engine.dialect.name not in {"sqlite", "mysql", "mariadb"}:
        raise RuntimeError("Requirement migration supports SQLite and MySQL/MariaDB")
    Requirement.__table__.create(bind=db.engine, checkfirst=True)
    columns = {column["name"] for column in inspect(db.engine).get_columns("requirements")}
    for name, definition in {"revision": "INTEGER NOT NULL DEFAULT 1", "description_text": "TEXT NULL",
                             "owner_id": "INTEGER NULL", "planned_start_date": "DATE NULL", "planned_end_date": "DATE NULL"}.items():
        if name not in columns:
            db.session.execute(text(f"ALTER TABLE requirements ADD COLUMN {name} {definition}"))
            db.session.commit()
    for model in (RequirementCreateRequest, RequirementNumberSequence, RequirementView, RequirementComment,
                  RequirementRelation, RequirementBatchRequest, RequirementBatchItem, OperationLog):
        model.__table__.create(bind=db.engine, checkfirst=True)
    if db.engine.dialect.name in {"mysql", "mariadb"}:
        detail_type = next(column["type"] for column in inspect(db.engine).get_columns("operation_logs") if column["name"] == "detail")
        if str(detail_type).upper() not in {"MEDIUMTEXT", "LONGTEXT"}:
            db.session.execute(text("ALTER TABLE operation_logs MODIFY COLUMN detail MEDIUMTEXT NULL"))
            db.session.commit()
    claim_columns = {column["name"] for column in inspect(db.engine).get_columns("requirement_create_requests")}
    if "requirement_number" not in claim_columns:
        db.session.execute(text("ALTER TABLE requirement_create_requests ADD COLUMN requirement_number VARCHAR(20) NULL"))
        db.session.commit()
    for index in Requirement.__table__.indexes:
        index.create(bind=db.engine, checkfirst=True)
    pending = db.session.execute(text("SELECT id, description FROM requirements WHERE description_text IS NULL OR description_text = ''"))
    for identifier, description in pending:
        plain = description_plain_text(sanitize_description(description))
        # MySQL may define updated_at with ON UPDATE CURRENT_TIMESTAMP.
        # Explicit self-assignment preserves the historical business timestamp.
        db.session.execute(text("UPDATE requirements SET description_text = :plain, updated_at = updated_at WHERE id = :id"),
                           {"plain": plain, "id": identifier})
    maximum = 0
    for (number,) in db.session.execute(text("SELECT req_number FROM requirements")):
        if re.fullmatch(r"ATP[0-9]{1,17}", number or ""):
            maximum = max(maximum, int(number[3:]))
    state = db.session.get(RequirementNumberSequence, 1)
    if state is None:
        try:
            with db.session.begin_nested():
                db.session.add(RequirementNumberSequence(id=1, value=maximum))
                db.session.flush()
        except IntegrityError:
            pass
    db.session.execute(text("UPDATE requirement_number_sequence SET value = CASE WHEN value < :maximum THEN :maximum ELSE value END WHERE id = 1"),
                       {"maximum": maximum})
    db.session.commit()
    from app.migrations.requirement_extension_migration import migrate_requirement_extensions
    migrate_requirement_extensions()
    from app.migrations.managed_case_execution_migration import migrate_managed_case_executions
    migrate_managed_case_executions()
    check_requirement_schema()


def run_migration():
    uri = os.environ.get("REQUIREMENT_DATABASE_URI")
    if not uri:
        raise SystemExit("REQUIREMENT_DATABASE_URI is required; no implicit database fallback")
    app = Flask(__name__)
    app.config.update(SQLALCHEMY_DATABASE_URI=uri, SQLALCHEMY_TRACK_MODIFICATIONS=False)
    db.init_app(app)
    with app.app_context():
        migrate_requirement_schema()
    print("Requirement schema is ready")


if __name__ == "__main__":
    run_migration()
