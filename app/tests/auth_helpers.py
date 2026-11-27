"""Real session fixtures for isolated HTTP tests, without mock identity headers."""
from datetime import timedelta
from http.cookies import SimpleCookie
import secrets

from app.models.auth import AuthSession
from app.models.base import db
from app.models.user import User
from app.services.auth.session import SESSION_COOKIE, digest, now


def session_headers():
    """Generate test credentials; seed_session must persist them before any request.

    Explicit Cookie headers require app.test_client(use_cookies=False). Keeping
    per-request headers lets ownership tests switch principals without cookie-jar
    state accidentally carrying authentication into an anonymous request.
    """
    return {
        "Cookie": f"{SESSION_COOKIE}={secrets.token_urlsafe(32)}",
        "X-CSRF-Token": secrets.token_urlsafe(32),
        "Origin": "http://localhost",
    }


def seed_session(app, username=None, *, user_id=None, headers=None):
    """Persist a real hashed server session and return its Cookie/CSRF headers."""
    headers = dict(headers) if headers is not None else session_headers()
    cookies = SimpleCookie()
    cookies.load(headers["Cookie"])
    raw = cookies[SESSION_COOKIE].value
    with app.app_context():
        user = db.session.get(User, user_id) if user_id is not None else User.query.filter_by(username=username).one()
        if user is None:
            raise ValueError("Test session requires an existing user")
        timestamp = now()
        db.session.add(AuthSession(
            session_hash=digest(raw), user_id=user.id,
            provider=app.config.get("AUTH_MODE", "local"),
            epoch=app.config.get("AUTH_SESSION_EPOCH", 1),
            auth_version=user.auth_version,
            csrf_token=headers["X-CSRF-Token"],
            created_at=timestamp, last_seen_at=timestamp,
            expires_at=timestamp + timedelta(seconds=app.config.get("AUTH_SESSION_TTL_SECONDS", 28800)),
        ))
        db.session.commit()
    return headers
