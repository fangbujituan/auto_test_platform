"""Project-independent evaluation jobs and their persisted execution results."""
from datetime import datetime, timezone

from app.models.base import BaseModel, db


EVALUATION_TYPES = ("skill", "agent", "cli")
EVALUATION_STATUSES = ("pending", "queued", "running", "completed", "failed", "cancelled")
TERMINAL_STATUSES = ("completed", "failed", "cancelled")


def utcnow():
    """Store UTC without a timezone for compatibility with MySQL DATETIME."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def iso_utc(value):
    return value.replace(tzinfo=timezone.utc).isoformat() if value else None


class Evaluation(BaseModel):
    """One immutable configuration snapshot and one execution attempt."""

    __tablename__ = "evaluations"

    name = db.Column(db.String(200), nullable=False)
    evaluation_type = db.Column(db.String(16), nullable=False)
    object_value = db.Column(db.String(2000), nullable=False)
    suite_id = db.Column(db.String(100), nullable=False)
    # Trusted server configuration only. Never include this in an API response.
    suite_snapshot = db.Column(db.JSON, nullable=False, default=dict)
    source = db.Column(db.JSON, nullable=False, default=dict)
    agent_id = db.Column(db.String(100))
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="pending")
    stages = db.Column(db.JSON, nullable=False, default=list)
    summary = db.Column(db.JSON, nullable=False, default=dict)
    error_message = db.Column(db.Text)
    started_at = db.Column(db.DateTime)
    finished_at = db.Column(db.DateTime)
    cancel_requested = db.Column(db.Boolean, nullable=False, default=False)
    worker_token = db.Column(db.String(100))
    lease_expires_at = db.Column(db.DateTime)
    is_deleted = db.Column(db.Boolean, nullable=False, default=False)
    is_demo = db.Column(db.Boolean, nullable=False, default=False, server_default="0")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    creator = db.relationship("User", foreign_keys=[created_by_id], lazy="joined")

    __table_args__ = (
        db.Index("ix_evaluations_owner_type_created", "created_by_id", "evaluation_type", "created_at"),
        db.Index("ix_evaluations_queue", "status", "is_deleted", "lease_expires_at"),
        db.CheckConstraint("evaluation_type IN ('skill', 'agent', 'cli')", name="ck_evaluations_type"),
        db.CheckConstraint(
            "status IN ('pending', 'queued', 'running', 'completed', 'failed', 'cancelled')",
            name="ck_evaluations_status",
        ),
    )

    def to_dict(self, include_details=False):
        data = {
            "id": self.id,
            "isDemo": bool(self.is_demo),
            "name": self.name,
            "type": self.evaluation_type,
            "objectType": {"skill": "Skill", "agent": "Agent", "cli": "CLI"}[self.evaluation_type],
            "objectValue": self.object_value,
            "suiteId": self.suite_id,
            "source": {key: value for key, value in (self.source or {}).items()
                       if key in ("type", "value", "ref", "subdir")},
            "agentId": self.agent_id,
            "agentName": (self.suite_snapshot or {}).get("agent", {}).get("name"),
            "status": self.status,
            "createdBy": self.creator.username if self.creator else "—",
            "createdAt": iso_utc(self.created_at),
            "startedAt": iso_utc(self.started_at),
            "finishedAt": iso_utc(self.finished_at),
            "cancelRequested": bool(self.cancel_requested),
            "summary": self.summary or {},
            "errorMessage": self.error_message,
        }
        if include_details:
            data["stages"] = self.stages or []
        return data
