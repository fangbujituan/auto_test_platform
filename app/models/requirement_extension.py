"""Optional requirement organization, personal marks and real status history."""
from datetime import datetime

from flask import g, has_request_context
from sqlalchemy import event, inspect

from app.models.base import db
from app.models.requirement import Requirement


class RequirementSettings(db.Model):
    __tablename__ = "requirement_settings"
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id"), primary_key=True)
    revision = db.Column(db.Integer, nullable=False, default=1, server_default="1")
    fields = db.Column(db.JSON, nullable=False, default=list)
    workflow = db.Column(db.JSON, nullable=False, default=dict)
    __mapper_args__ = {"version_id_col": revision}


class RequirementExtension(db.Model):
    __tablename__ = "requirement_extensions"
    requirement_id = db.Column(db.Integer, db.ForeignKey("requirements.id", ondelete="CASCADE"), primary_key=True)
    parent_id = db.Column(db.Integer, db.ForeignKey("requirements.id", ondelete="SET NULL"), index=True)
    custom_values = db.Column(db.JSON, nullable=False, default=dict)


class RequirementPersonalMark(db.Model):
    __tablename__ = "requirement_personal_marks"
    requirement_id = db.Column(db.Integer, db.ForeignKey("requirements.id", ondelete="CASCADE"), primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), primary_key=True)
    followed = db.Column(db.Boolean, nullable=False, default=False)
    favorited = db.Column(db.Boolean, nullable=False, default=False)


class RequirementStatusEvent(db.Model):
    __tablename__ = "requirement_status_events"
    id = db.Column(db.Integer, primary_key=True)
    requirement_id = db.Column(db.Integer, db.ForeignKey("requirements.id", ondelete="CASCADE"), nullable=False, index=True)
    from_status = db.Column(db.String(20))
    to_status = db.Column(db.String(20), nullable=False)
    operator_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    occurred_at = db.Column(db.DateTime, nullable=False, default=datetime.now)


def _record_status(connection, requirement, previous):
    user = g.get("current_user") if has_request_context() else None
    connection.execute(RequirementStatusEvent.__table__.insert().values(
        requirement_id=requirement.id, from_status=previous, to_status=requirement.status or "draft",
        operator_id=user.id if user else None, occurred_at=datetime.now(),
    ))


@event.listens_for(Requirement, "after_insert")
def record_initial_status(mapper, connection, requirement):
    _record_status(connection, requirement, None)


@event.listens_for(Requirement, "after_update")
def record_status_transition(mapper, connection, requirement):
    history = inspect(requirement).attrs.status.history
    if history.has_changes():
        _record_status(connection, requirement, history.deleted[0] if history.deleted else None)


@event.listens_for(Requirement, "before_delete")
def remove_requirement_extensions(mapper, connection, requirement):
    # SQLite deployments may not enable FK actions; keep identity reuse safe there too.
    table = RequirementExtension.__table__
    connection.execute(table.update().where(table.c.parent_id == requirement.id).values(parent_id=None))
    for model in (RequirementExtension, RequirementPersonalMark, RequirementStatusEvent):
        table = model.__table__
        connection.execute(table.delete().where(table.c.requirement_id == requirement.id))
