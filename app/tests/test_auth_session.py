"""Authentication integration tests use disposable databases and real cookies."""
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from flask import Flask, jsonify
from flask_smorest import Api
from sqlalchemy import inspect, text

from app.models.base import db
from app.models.user import User
from app.models.auth import AuthSession, AuthLoginAttempt, AuthPolicy
from app.services.auth import init_auth
from app.services.auth.session import activate_policy, digest, now, safe_return_to
from app.routes.auth import auth_blp


@pytest.fixture
def app(tmp_path, monkeypatch):
    for name in ("AUTH_MODE", "AUTH_PUBLIC_BASE_URL", "AUTH_COOKIE_SECURE", "AUTH_SESSION_EPOCH"):
        monkeypatch.delenv(name, raising=False)
    app = Flask(__name__)
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'auth.sqlite'}",
                      API_TITLE="Auth test", API_VERSION="1", OPENAPI_VERSION="3.0.3")
    db.init_app(app)
    init_auth(app)
    Api(app).register_blueprint(auth_blp)

    @app.get("/api/protected")
    def protected():
        return jsonify(code=0)

    @app.post("/api/write")
    def write():
        return jsonify(code=0)

    with app.app_context():
        db.create_all()
        for name in ("alice", "bob"):
            user = User(username=name)
            user.set_password("password-for-test")
            db.session.add(user)
        db.session.commit()
        activate_policy()
    yield app
    with app.app_context():
        db.session.remove()
        db.drop_all()


def csrf(client):
    response = client.get("/api/auth/csrf")
    assert response.status_code == 200
    return {"X-CSRF-Token": response.json["data"]["csrf_token"], "Origin": "http://localhost"}


def login(client, username="alice"):
    response = client.post("/api/auth/login", json={"username": username, "password": "password-for-test"}, headers=csrf(client))
    assert response.status_code == 200, response.json
    return response


def test_default_local_and_untrusted_headers_rejected(app):
    client = app.test_client()
    config = client.get("/api/auth/config")
    assert config.json["data"]["mode"] == "local"
    assert config.headers["Cache-Control"] == "no-store"
    assert client.get("/api/protected", headers={"Authorization": "Bearer arbitrary", "X-Username": "alice"}).status_code == 401
    assert client.get("/api/auth/sso/login").status_code == 403
    assert client.post("/api/auth/sso/exchange", json={"username": "alice"}).status_code == 403
    assert client.post("/api/auth/init").status_code == 403


def test_new_local_account_with_assigned_id_can_authenticate(app):
    with app.app_context():
        user = User(id=42, username="assigned-id")
        user.set_password("password-for-test")
        db.session.add(user)
        db.session.commit()
    assert login(app.test_client(), "assigned-id").json["data"]["user"]["id"] == 42


def test_login_cookie_rotation_and_logout_revokes(app):
    client = app.test_client()
    response = login(client)
    assert "token" not in response.json["data"]
    assert response.json["data"]["user"]["roles"] == []
    assert "HttpOnly" in response.headers["Set-Cookie"]
    assert "SameSite=Lax" in response.headers["Set-Cookie"]
    raw = client.get_cookie("atp_session").value
    assert client.get("/api/auth/current").json["data"]["username"] == "alice"
    with app.app_context():
        assert db.session.get(AuthSession, raw) is None
        assert db.session.get(AuthSession, digest(raw)) is not None
    assert client.post("/api/auth/logout", headers=csrf(client)).status_code == 200
    client.set_cookie("atp_session", raw)
    assert client.get("/api/protected").status_code == 401


def test_csrf_binding_origin_and_login_rotation(app):
    client, other = app.test_client(), app.test_client()
    before = csrf(client)
    assert other.post("/api/auth/login", json={"username": "alice", "password": "password-for-test"}, headers=before).status_code == 403
    assert client.post("/api/auth/login", json={"username": "alice", "password": "password-for-test"}, headers={**before, "Origin": "https://evil.example"}).status_code == 403
    response = client.post("/api/auth/login", json={"username": "alice", "password": "password-for-test"}, headers=before)
    assert response.status_code == 200
    assert client.post("/api/write", headers=before).status_code == 403
    assert client.post("/api/write", headers=csrf(client)).status_code == 200


@pytest.mark.parametrize("cause", ["absolute", "idle", "disabled", "epoch", "provider"])
def test_session_expiry_and_revalidation(app, cause):
    client = app.test_client()
    login(client)
    with app.app_context():
        row = AuthSession.query.one()
        if cause == "absolute":
            row.expires_at = now() - timedelta(seconds=1)
        elif cause == "idle":
            row.last_seen_at = now() - timedelta(hours=2)
        elif cause == "disabled":
            row.user.is_active = 0
        elif cause == "epoch":
            row.epoch = 0
        else:
            row.provider = "sso"
        db.session.commit()
    assert client.get("/api/protected").status_code == 401


def test_password_change_revokes_all_sessions(app):
    first, second = app.test_client(), app.test_client()
    login(first)
    login(second)
    assert first.put("/api/auth/password", json={"current_password": "password-for-test", "new_password": "another-password"}, headers=csrf(first)).status_code == 200
    assert first.get("/api/protected").status_code == 401
    assert second.get("/api/protected").status_code == 401


def test_inflight_old_password_login_cannot_create_session_after_reset(app, monkeypatch):
    from app.routes import auth
    original = auth.check_password_hash
    old_check = False

    def concurrent_reset(password_hash, password):
        nonlocal old_check
        accepted = original(password_hash, password)
        if accepted and not old_check:
            old_check = True
            # A separate DB transaction commits after old-password validation,
            # while the request still holds its previously loaded User instance.
            from werkzeug.security import generate_password_hash
            with db.engine.begin() as connection:
                connection.execute(text("UPDATE users SET password_hash=:password, auth_version=auth_version+1 WHERE username='alice'"),
                                   {"password": generate_password_hash("new-password-after-reset")})
        return accepted

    monkeypatch.setattr(auth, "check_password_hash", concurrent_reset)
    client = app.test_client()
    result = client.post("/api/auth/login", json={"username": "alice", "password": "password-for-test"}, headers=csrf(client))
    assert result.status_code == 401
    assert result.json["error_code"] == "CREDENTIALS_CHANGED"
    with app.app_context():
        assert AuthSession.query.count() == 0


def test_shared_login_throttle_and_no_user_enumeration(app):
    app.config["AUTH_LOGIN_MAX_ATTEMPTS"] = 2
    client = app.test_client()
    headers = csrf(client)
    existing = client.post("/api/auth/login", json={"username": "alice", "password": "wrong"}, headers=headers)
    missing = client.post("/api/auth/login", json={"username": "missing", "password": "wrong"}, headers=headers)
    assert existing.json == missing.json
    client.post("/api/auth/login", json={"username": "alice", "password": "wrong"}, headers=headers)
    second = app.test_client()
    assert second.post("/api/auth/login", json={"username": "alice", "password": "password-for-test"}, headers=csrf(second)).status_code == 429


def test_untrusted_forwarded_ip_cannot_evade_limits(app):
    app.config["AUTH_LOGIN_MAX_ATTEMPTS"] = 1
    client = app.test_client()
    headers = csrf(client)
    for index in range(5):
        assert client.post("/api/auth/login", json={"username": f"missing-{index}", "password": "wrong"},
                           headers={**headers, "X-Forwarded-For": f"192.0.2.{index + 1}"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "alice", "password": "password-for-test"}, headers=csrf(client)).status_code == 429


def test_trusted_single_proxy_clients_have_separate_limits(app):
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=0, x_host=0, x_port=0, x_prefix=0)
    app.config["AUTH_LOGIN_MAX_ATTEMPTS"] = 1
    first, second = app.test_client(), app.test_client()
    headers = csrf(first)
    for index in range(5):
        assert first.post("/api/auth/login", json={"username": f"missing-{index}", "password": "wrong"},
                          headers={**headers, "X-Forwarded-For": "192.0.2.1"}).status_code == 401
    assert second.post("/api/auth/login", json={"username": "alice", "password": "password-for-test"},
                       headers={**csrf(second), "X-Forwarded-For": "192.0.2.2"}).status_code == 200


def test_policy_monotonic_switch_and_no_old_session_revival(app):
    client = app.test_client()
    login(client)
    with app.app_context():
        app.config.update(AUTH_MODE="sso", AUTH_SESSION_EPOCH=2)
        activate_policy()
        assert AuthSession.query.one().revoked_at is not None
        app.config.update(AUTH_MODE="local", AUTH_SESSION_EPOCH=1)
        with pytest.raises(ValueError):
            activate_policy()
        app.config.update(AUTH_MODE="local", AUTH_SESSION_EPOCH=3)
        activate_policy()
    assert client.get("/api/protected").status_code == 401


@pytest.mark.parametrize("config", [
    {"AUTH_MODE": "unknown"}, {"AUTH_SESSION_EPOCH": 0},
    {"AUTH_ENV": "production"},
    {"AUTH_ENV": "production", "AUTH_PUBLIC_BASE_URL": "http://example.com"},
    {"AUTH_SESSION_TTL_SECONDS": 60, "AUTH_SESSION_IDLE_TIMEOUT_SECONDS": 61},
    {"AUTH_MODE": "sso", "AUTH_PUBLIC_BASE_URL": "https://example.com", "AUTH_COOKIE_SECURE": True},
])
def test_invalid_auth_configuration_fails_closed(config, monkeypatch):
    for name in ("AUTH_MODE", "AUTH_PUBLIC_BASE_URL", "AUTH_COOKIE_SECURE", "AUTH_SESSION_EPOCH", "SSO_CONFIG_FILE"):
        monkeypatch.delenv(name, raising=False)
    application = Flask(__name__)
    application.config.update(config)
    with pytest.raises(ValueError):
        init_auth(application)


@pytest.mark.parametrize("path", ["https://evil.example", "//evil.example", "/%2fexample.com", "/%5cevil", "/api/auth/login", "/login", "/%0aevil", "//[invalid"])
def test_unsafe_redirect_targets(path):
    assert safe_return_to(path) == "/dashboard"


def test_sso_callback_transaction_binds_browser_and_is_single_use(app):
    from app.services.auth.providers import SSOProvider, LoginRedirect, VerifiedIdentity

    class TenantryTestProvider(SSOProvider):
        calls = 0
        def validate_configuration(self):
            pass
        def begin_login(self, *, state, nonce, redirect_uri):
            return LoginRedirect("https://identity.example/login?state=" + state)
        def complete_login(self, callback_args, private_context, redirect_uri):
            self.calls += 1
            assert private_context["nonce"]
            return VerifiedIdentity("sso", "tenantry", "employee-1", "Alice")

    provider = TenantryTestProvider()
    app.extensions["atp_sso_provider"] = provider
    app.config.update(AUTH_MODE="sso", AUTH_SESSION_EPOCH=2, AUTH_PUBLIC_BASE_URL="https://localhost")
    with app.app_context():
        activate_policy()
    client = app.test_client()
    assert client.post("/api/auth/login").status_code == 403
    start = client.get("/api/auth/sso/login?next=%2Fprojects")
    state = parse_qs(urlsplit(start.location).query)["state"][0]
    url = "/api/auth/sso/callback?state=" + state
    assert app.test_client().get(url).status_code == 400
    success = client.get(url)
    assert success.status_code == 302 and success.location == "/projects"
    assert client.get(url).status_code == 400
    assert provider.calls == 1
    assert client.get("/api/auth/current").json["data"]["roles"] == []


def test_sqlite_migration_preserves_users_and_child_references(tmp_path):
    from app.migrations.auth_migration import migrate_auth_schema
    app = Flask(__name__)
    app.config.update(SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'old.sqlite'}")
    db.init_app(app)
    with app.app_context():
        db.session.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, username VARCHAR(50) UNIQUE NOT NULL, password_hash VARCHAR(255) NOT NULL, email VARCHAR(100), is_active INTEGER, created_at DATETIME, updated_at DATETIME)"))
        db.session.execute(text("INSERT INTO users (id,username,password_hash,is_active) VALUES (12,'existing','original-hash',1)"))
        db.session.execute(text("CREATE TABLE preserved_child (id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users(id))"))
        db.session.execute(text("INSERT INTO preserved_child VALUES (1,12)"))
        db.session.commit()
        migrate_auth_schema()
        migrate_auth_schema()
        user = db.session.get(User, 12)
        assert user.password_hash == "original-hash" and user.username == "existing"
        assert not user.is_platform_admin
        assert db.session.execute(text("SELECT user_id FROM preserved_child")).scalar_one() == 12
        assert db.session.execute(text("PRAGMA foreign_key_check")).all() == []
        assert next(c for c in inspect(db.engine).get_columns("users") if c["name"] == "password_hash")["nullable"]
