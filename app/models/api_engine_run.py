"""Durable API execution state. Public results never expose the encrypted input."""
from datetime import datetime, timezone
from sqlalchemy.dialects.mysql import MEDIUMTEXT

from app.models.base import db


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def iso(value):
    return value.isoformat(timespec="milliseconds") + "Z" if value else None


class ApiEngineHostState(db.Model):
    __tablename__ = "api_engine_host_states"
    domain = db.Column(db.String(100), primary_key=True)
    inflight = db.Column(db.Integer, nullable=False, default=0)
    running = db.Column(db.Integer, nullable=False, default=0)


class ApiEngineRun(db.Model):
    __tablename__ = "api_engine_runs"
    run_id = db.Column(db.String(36), primary_key=True)
    domain = db.Column(db.String(100), nullable=False, index=True)
    project_id = db.Column(db.Integer, nullable=False, index=True)
    actor_key = db.Column(db.String(100), nullable=False)
    idempotency_hash = db.Column(db.String(64), nullable=False, unique=True)
    idempotency_expires_at = db.Column(db.DateTime, nullable=False)
    spec_hash = db.Column(db.String(64), nullable=False)
    input_ciphertext = db.Column(db.Text().with_variant(MEDIUMTEXT(), "mysql"), nullable=False)
    schema_version = db.Column(db.String(20), nullable=False, default="2.0")
    effective_mode = db.Column(db.String(20), nullable=False)
    state = db.Column(db.String(24), nullable=False, default="queued", index=True)
    version = db.Column(db.Integer, nullable=False, default=1)
    cancel_requested = db.Column(db.Boolean, nullable=False, default=False)
    worker_token = db.Column(db.String(36))
    lease_expires_at = db.Column(db.DateTime, index=True)
    deadline_at = db.Column(db.DateTime)
    capacity_reserved = db.Column(db.Boolean, nullable=False, default=True)
    task_id = db.Column(db.Integer, index=True)
    legacy_execution_id = db.Column(db.Integer, unique=True)
    source = db.Column(db.JSON, nullable=False, default=dict)
    trigger_source = db.Column(db.String(20), nullable=False, default="manual")
    result = db.Column(db.JSON)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
    started_at = db.Column(db.DateTime)
    finished_at = db.Column(db.DateTime)

    def to_dict(self, *, include_result=False):
        result = self.result or {}
        if self.state in {"queued", "running", "cancelling"}:
            # Incremental report data is provisional until the host's final CAS commits.
            result = {**result, "lifecycle": self.state, "gate": "blocked", "report_status": "pending"}
        value = {
            "run_id": self.run_id, "project_id": self.project_id,
            "task_id": self.task_id, "legacy_execution_id": self.legacy_execution_id,
            "state": self.state, "status": self.state, "version": self.version,
            "cancel_requested": self.cancel_requested,
            "lifecycle": result.get("lifecycle", self.state),
            "verdict": result.get("verdict", "incomplete"),
            "report_status": result.get("report_status", "pending"),
            "gate": result.get("gate", "blocked"),
            "effective_mode": self.effective_mode,
            "trigger_source": self.trigger_source,
            "source": self.source, "spec_hash": self.spec_hash,
            "created_at": iso(self.created_at), "started_at": iso(self.started_at),
            "finished_at": iso(self.finished_at),
            "idempotency_expires_at": iso(self.idempotency_expires_at),
        }
        if include_result:
            value["result"] = result or None
        return value


class ApiEngineStep(db.Model):
    __tablename__ = "api_engine_steps"
    id = db.Column(db.Integer, primary_key=True)
    run_id = db.Column(db.String(36), db.ForeignKey("api_engine_runs.run_id"), nullable=False, index=True)
    instance_id = db.Column(db.String(250), nullable=False)
    position = db.Column(db.Integer, nullable=False)
    payload = db.Column(db.JSON, nullable=False)
    legacy_result_id = db.Column(db.Integer, unique=True)
    __table_args__ = (db.UniqueConstraint("run_id", "instance_id", name="uq_api_engine_step_instance"),)


class ApiEngineAttempt(db.Model):
    __tablename__ = "api_engine_attempts"
    id = db.Column(db.Integer, primary_key=True)
    run_id = db.Column(db.String(36), db.ForeignKey("api_engine_runs.run_id"), nullable=False, index=True)
    attempt_id = db.Column(db.String(250), nullable=False)
    instance_id = db.Column(db.String(250), nullable=False)
    state = db.Column(db.String(20), nullable=False)
    payload = db.Column(db.JSON, nullable=False)
    __table_args__ = (db.UniqueConstraint("run_id", "attempt_id", name="uq_api_engine_attempt"),)
