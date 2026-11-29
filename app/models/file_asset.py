"""Opaque, permission-scoped files and transactional business references."""
from datetime import datetime, timezone
import uuid

from app.models.base import db


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def iso(value):
    return value.isoformat() + "Z" if value else None


class FileAsset(db.Model):
    __tablename__ = "file_assets"

    id = db.Column(db.String(32), primary_key=True, default=lambda: uuid.uuid4().hex)
    owner_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id"), nullable=True, index=True)
    name = db.Column(db.String(255), nullable=False)
    size = db.Column(db.BigInteger, nullable=False)
    sha256 = db.Column(db.String(64), nullable=False)
    content_type = db.Column(db.String(150), nullable=False)
    purpose = db.Column(db.String(32), nullable=False, index=True)
    storage_key = db.Column(db.String(80), nullable=False, unique=True)
    status = db.Column(db.String(16), nullable=False, default="ready", index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    expires_at = db.Column(db.DateTime, nullable=True, index=True)
    trashed_at = db.Column(db.DateTime, nullable=True, index=True)
    purged_at = db.Column(db.DateTime, nullable=True)
    lock_revision = db.Column(db.Integer, nullable=False, default=0)

    def to_dict(self):
        return {"id": self.id, "name": self.name, "size": self.size, "sha256": self.sha256,
                "contentType": self.content_type, "purpose": self.purpose, "projectId": self.project_id,
                "createdAt": iso(self.created_at), "expiresAt": iso(self.expires_at), "status": self.status,
                "downloadUrl": f"/api/files/{self.id}/download",
                "referenceCount": FileReference.query.filter_by(file_id=self.id).count()}


class FileReference(db.Model):
    __tablename__ = "file_references"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    file_id = db.Column(db.String(32), db.ForeignKey("file_assets.id"), nullable=False, index=True)
    resource_type = db.Column(db.String(64), nullable=False)
    resource_id = db.Column(db.String(128), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    __table_args__ = (db.UniqueConstraint("file_id", "resource_type", "resource_id", name="uq_file_reference"),)
