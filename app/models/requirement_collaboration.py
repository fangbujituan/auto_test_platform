"""Saved views, requirement discussion, explicit coverage and idempotent bulk edits."""
from app.models.base import BaseModel, db


class RequirementView(BaseModel):
    __tablename__ = "requirement_views"
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id"), nullable=False, index=True)
    owner_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    name = db.Column(db.String(100), nullable=False)
    visibility = db.Column(db.String(20), nullable=False, default="personal")
    config = db.Column(db.JSON, nullable=False, default=dict)
    revision = db.Column(db.Integer, nullable=False, default=1)
    __mapper_args__ = {"version_id_col": revision}
    owner = db.relationship("User")


class RequirementComment(BaseModel):
    __tablename__ = "requirement_comments"
    requirement_id = db.Column(db.Integer, db.ForeignKey("requirements.id"), nullable=False, index=True)
    author_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    content = db.Column(db.Text, nullable=False)
    request_key = db.Column(db.String(100), nullable=False)
    author = db.relationship("User")
    requirement = db.relationship("Requirement", backref=db.backref("_comments", cascade="all, delete-orphan"))
    __table_args__ = (db.UniqueConstraint("requirement_id", "author_id", "request_key", name="uq_requirement_comment_request"),)


class RequirementRelation(BaseModel):
    __tablename__ = "requirement_relations"
    requirement_id = db.Column(db.Integer, db.ForeignKey("requirements.id"), nullable=False, index=True)
    kind = db.Column(db.String(20), nullable=False)
    target_id = db.Column(db.Integer, nullable=False)
    creator_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    requirement = db.relationship("Requirement", backref=db.backref("_relations", cascade="all, delete-orphan"))
    __table_args__ = (db.UniqueConstraint("requirement_id", "kind", "target_id", name="uq_requirement_relation"),)


class RequirementBatchRequest(BaseModel):
    __tablename__ = "requirement_batch_requests"
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id"), nullable=False)
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    request_key = db.Column(db.String(100), nullable=False)
    fingerprint = db.Column(db.String(64), nullable=False)
    # Persist the item identity set: an existing key cannot be used for newly selected items.
    item_ids = db.Column(db.JSON, nullable=False)
    __table_args__ = (db.UniqueConstraint("project_id", "actor_id", "request_key", name="uq_requirement_batch_request"),)


class RequirementBatchItem(BaseModel):
    __tablename__ = "requirement_batch_items"
    batch_id = db.Column(db.Integer, db.ForeignKey("requirement_batch_requests.id"), nullable=False)
    requirement_id = db.Column(db.Integer, nullable=False)
    requirement_number = db.Column(db.String(20), nullable=False)
    response = db.Column(db.JSON, nullable=False)
    __table_args__ = (db.UniqueConstraint("batch_id", "requirement_id", name="uq_requirement_batch_item"),)
