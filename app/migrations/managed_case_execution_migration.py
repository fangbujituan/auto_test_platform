"""Explicitly add manual execution storage without inventing historical results."""
from uuid import uuid4
from sqlalchemy import inspect, text
from app.models.base import db
from app.models.test_case import TestCaseManagement
from app.models.managed_case_execution import ManagedCaseExecution, ManagedCaseExecutionRound


def migrate_managed_case_executions():
    TestCaseManagement.__table__.create(bind=db.engine, checkfirst=True)
    columns = {column["name"] for column in inspect(db.engine).get_columns("test_case_management")}
    if "execution_identity" not in columns:
        db.session.execute(text("ALTER TABLE test_case_management ADD COLUMN execution_identity VARCHAR(32) NULL"))
        db.session.commit()
    for (identifier,) in db.session.execute(text("SELECT id FROM test_case_management WHERE execution_identity IS NULL OR execution_identity = ''")):
        db.session.execute(text("UPDATE test_case_management SET execution_identity = :identity, updated_at = updated_at WHERE id = :id"),
                           {"identity": uuid4().hex, "id": identifier})
    db.session.commit()
    for model in (ManagedCaseExecutionRound, ManagedCaseExecution):
        model.__table__.create(bind=db.engine, checkfirst=True)
