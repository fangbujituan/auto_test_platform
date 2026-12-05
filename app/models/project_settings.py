"""Project-wide defaults, isolated from the existing project table."""
from datetime import datetime

from app.models.base import db


class ProjectSettings(db.Model):
    __tablename__ = "project_settings"

    project_id = db.Column(db.Integer, db.ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    revision = db.Column(db.Integer, nullable=False, default=1, server_default="1")
    icon = db.Column(db.String(20), nullable=False, default="folder", server_default="folder")
    color = db.Column(db.String(7), nullable=False, default="#6366f1", server_default="#6366f1")
    default_environment_id = db.Column(
        db.Integer, db.ForeignKey("environments.id", ondelete="SET NULL"), nullable=True,
    )
    request_timeout = db.Column(db.Integer, nullable=False, default=30, server_default="30")
    follow_redirects = db.Column(db.Boolean, nullable=False, default=False, server_default="0")
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.now, onupdate=datetime.now)

    __mapper_args__ = {"version_id_col": revision}
