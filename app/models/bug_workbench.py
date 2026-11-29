"""Independent collaboration and saved views for the bug workbench."""
from app.models.base import BaseModel, db
from sqlalchemy import event


class BugPersonalMark(BaseModel):
    __tablename__ = "bug_personal_marks"
    bug_id = db.Column(db.Integer, db.ForeignKey("bugs.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    followed = db.Column(db.Boolean, nullable=False, default=False)
    favorited = db.Column(db.Boolean, nullable=False, default=False)
    viewed_at = db.Column(db.DateTime)
    bug = db.relationship("Bug", backref=db.backref("_personal_marks", cascade="all, delete-orphan"))
    __table_args__ = (db.UniqueConstraint("bug_id", "user_id", name="uq_bug_personal_mark"),)


class BugComment(BaseModel):
    __tablename__ = "bug_comments"
    bug_id = db.Column(db.Integer, db.ForeignKey("bugs.id"), nullable=False, index=True)
    author_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    content = db.Column(db.Text, nullable=False)
    request_key = db.Column(db.String(100), nullable=False)
    author = db.relationship("User")
    bug = db.relationship("Bug", backref=db.backref("_comments", cascade="all, delete-orphan"))
    __table_args__ = (db.UniqueConstraint("bug_id", "author_id", "request_key", name="uq_bug_comment_request"),)


class BugActivity(BaseModel):
    __tablename__ = "bug_activities"
    bug_id = db.Column(db.Integer, db.ForeignKey("bugs.id"), nullable=False, index=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    action = db.Column(db.String(30), nullable=False)
    changes = db.Column(db.JSON, nullable=False, default=list)
    actor = db.relationship("User")
    bug = db.relationship("Bug", backref=db.backref("_activities", cascade="all, delete-orphan"))


class BugView(BaseModel):
    __tablename__ = "bug_views"
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id"), nullable=False, index=True)
    owner_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    name = db.Column(db.String(100), nullable=False)
    visibility = db.Column(db.String(20), nullable=False, default="personal")
    config = db.Column(db.JSON, nullable=False, default=dict)
    revision = db.Column(db.Integer, nullable=False, default=1)
    __mapper_args__ = {"version_id_col": revision}
    owner = db.relationship("User")


class BugCreateRequest(BaseModel):
    __tablename__ = "bug_create_requests"
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id"), nullable=False)
    creator_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    request_key = db.Column(db.String(100), nullable=False)
    fingerprint = db.Column(db.String(64), nullable=False)
    bug_id = db.Column(db.Integer)
    __table_args__ = (db.UniqueConstraint("project_id", "creator_id", "request_key", name="uq_bug_create_request"),)


from app.models.bug import Bug


@event.listens_for(Bug, "before_delete")
def _retire_bug_creation_identity(mapper, connection, target):
    # Keep the idempotency claim, but sever its numeric target identity. SQLite
    # can reuse a deleted primary key; a retry must not return that later Bug.
    table = BugCreateRequest.__table__
    connection.execute(table.update().where(table.c.project_id == target.project_id,
                                           table.c.bug_id == target.id).values(bug_id=None))
