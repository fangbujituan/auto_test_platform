"""Server-side browser identities, sessions and one-time login transactions."""
from app.models.base import db, BaseModel


class UserIdentity(BaseModel):
    __tablename__ = "user_identities"
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    provider = db.Column(db.String(32), nullable=False)
    identity_namespace = db.Column(db.String(255).with_variant(db.String(255, collation="utf8mb4_bin"), "mysql", "mariadb"), nullable=False)
    subject = db.Column(db.String(255).with_variant(db.String(255, collation="utf8mb4_bin"), "mysql", "mariadb"), nullable=False)
    profile_updated_at = db.Column(db.DateTime)
    user = db.relationship("User")
    __table_args__ = (db.UniqueConstraint("provider", "identity_namespace", "subject", name="uq_auth_identity"),)


class AuthSession(db.Model):
    __tablename__ = "auth_sessions"
    session_hash = db.Column(db.String(64), primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    provider = db.Column(db.String(32), nullable=False)
    epoch = db.Column(db.Integer, nullable=False)
    auth_version = db.Column(db.Integer, nullable=False, default=1, server_default="1")
    csrf_token = db.Column(db.String(64), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False, index=True)
    last_seen_at = db.Column(db.DateTime, nullable=False)
    revoked_at = db.Column(db.DateTime)
    user = db.relationship("User")


class AuthLoginAttempt(db.Model):
    __tablename__ = "auth_login_attempts"
    token_hash = db.Column(db.String(64), primary_key=True)
    purpose = db.Column(db.String(16), nullable=False)
    browser_hash = db.Column(db.String(64), nullable=False)
    provider = db.Column(db.String(32), nullable=False)
    epoch = db.Column(db.Integer, nullable=False)
    csrf_token = db.Column(db.String(64))
    nonce = db.Column(db.String(64))
    return_to = db.Column(db.String(2048))
    private_context = db.Column(db.JSON)
    created_at = db.Column(db.DateTime, nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False, index=True)
    consumed_at = db.Column(db.DateTime)


class AuthLoginThrottle(db.Model):
    __tablename__ = "auth_login_throttles"
    key_hash = db.Column(db.String(64), primary_key=True)
    attempts = db.Column(db.Integer, nullable=False, default=0)
    expires_at = db.Column(db.DateTime, nullable=False, index=True)


class AuthPolicy(db.Model):
    """Prevents epoch rollback and rejects requests from an obsolete deployment."""
    __tablename__ = "auth_policy"
    id = db.Column(db.Integer, primary_key=True)
    mode = db.Column(db.String(32), nullable=False)
    epoch = db.Column(db.Integer, nullable=False)
