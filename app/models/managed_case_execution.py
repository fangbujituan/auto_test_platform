"""Append-only manual evidence for managed cases; separate from API results."""
from datetime import datetime
from app.models.base import db


class ManagedCaseExecutionRound(db.Model):
    __tablename__ = "managed_case_execution_rounds"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    project_id = db.Column(db.Integer, nullable=False, index=True)
    name = db.Column(db.String(100), nullable=False)
    environment_id = db.Column(db.Integer)
    environment_name = db.Column(db.String(200), nullable=False)
    environment_created_at = db.Column(db.DateTime)
    actor_id = db.Column(db.Integer, nullable=False)
    actor_name = db.Column(db.String(200), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)
    request_key = db.Column(db.String(100), nullable=False)
    fingerprint = db.Column(db.String(64), nullable=False)
    __table_args__ = (db.UniqueConstraint("project_id", "actor_id", "request_key", name="uq_managed_round_request"),)


class ManagedCaseExecution(db.Model):
    __tablename__ = "managed_case_executions"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    project_id = db.Column(db.Integer, nullable=False, index=True)
    case_id = db.Column(db.Integer, nullable=False)
    case_identity = db.Column(db.String(32), nullable=False)
    case_no = db.Column(db.String(50), nullable=False)
    case_title = db.Column(db.String(200), nullable=False)
    round_id = db.Column(db.Integer, db.ForeignKey("managed_case_execution_rounds.id"), nullable=False)
    status = db.Column(db.String(20), nullable=False)
    notes = db.Column(db.Text, nullable=False, default="")
    actor_id = db.Column(db.Integer, nullable=False)
    actor_name = db.Column(db.String(200), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)
    request_key = db.Column(db.String(100), nullable=False)
    fingerprint = db.Column(db.String(64), nullable=False)
    round = db.relationship("ManagedCaseExecutionRound", lazy="joined")
    __table_args__ = (
        db.UniqueConstraint("project_id", "actor_id", "request_key", name="uq_managed_execution_request"),
        db.Index("ix_managed_execution_case_latest", "project_id", "case_id", "case_identity", "created_at", "id"),
    )
