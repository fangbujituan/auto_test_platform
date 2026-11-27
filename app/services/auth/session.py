"""Database-backed sessions, CSRF and default-deny HTTP authentication."""
import hashlib
import hmac
import logging
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote, urlsplit

from flask import current_app, g, jsonify, request
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.models.auth import AuthSession, AuthLoginAttempt, AuthLoginThrottle, AuthPolicy
from app.models.base import db
from app.models.user import User

SESSION_COOKIE = "atp_session"
BROWSER_COOKIE = "atp_auth_browser"
audit = logging.getLogger("auth.audit")


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class AuthError(Exception):
    def __init__(self, message, error_code="AUTH_REQUIRED", status_code=401):
        self.message, self.error_code, self.status_code = message, error_code, status_code
        super().__init__(message)


def auth_error_response(error):
    db.session.rollback()
    return jsonify(code=error.status_code, message=error.message, error_code=error.error_code), error.status_code


def settings(key, default):
    return current_app.config.get(key, default)


def check_policy(*, lock=False):
    query = select(AuthPolicy).where(AuthPolicy.id == 1).execution_options(populate_existing=True)
    if lock:
        query = query.with_for_update()
    policy = db.session.execute(query).scalar_one_or_none()
    if policy and (policy.mode != settings("AUTH_MODE", "local")
                   or policy.epoch != settings("AUTH_SESSION_EPOCH", 1)):
        raise AuthError("认证配置已变更，请联系管理员完成部署", "AUTH_POLICY_CHANGED", 503)


def activate_policy():
    """Called on startup, never automatically accepts a rollback of auth epochs."""
    mode, epoch = settings("AUTH_MODE", "local"), settings("AUTH_SESSION_EPOCH", 1)
    policy = db.session.get(AuthPolicy, 1)
    if not policy:
        try:
            with db.session.begin_nested():
                db.session.add(AuthPolicy(id=1, mode=mode, epoch=epoch))
                db.session.flush()
        except IntegrityError:
            db.session.expire_all()
        db.session.commit()
        policy = db.session.get(AuthPolicy, 1)
    if epoch < policy.epoch or (mode != policy.mode and epoch <= policy.epoch):
        raise ValueError("Authentication mode changes require a strictly increased AUTH_SESSION_EPOCH")
    if epoch > policy.epoch:
        result = db.session.execute(update(AuthPolicy).where(
            AuthPolicy.id == 1, AuthPolicy.epoch == policy.epoch, AuthPolicy.mode == policy.mode,
        ).values(mode=mode, epoch=epoch))
        if result.rowcount != 1:
            db.session.rollback()
            raise ValueError("Concurrent authentication configuration change; restart with the current epoch")
        timestamp = now()
        AuthSession.query.filter(AuthSession.revoked_at.is_(None)).update({"revoked_at": timestamp})
        AuthLoginAttempt.query.filter(AuthLoginAttempt.consumed_at.is_(None)).update({"consumed_at": timestamp})
        db.session.commit()
        audit.info("authentication_policy_changed mode=%s epoch=%s", mode, epoch)


def get_session_user():
    if getattr(g, "_auth_session_checked", False):
        return g.get("current_user")
    g._auth_session_checked = True
    g.current_user = g.user = None
    g.auth_session = None
    raw = request.cookies.get(SESSION_COOKIE, "")
    if not raw or len(raw) > 128:
        return None
    check_policy()
    session = db.session.get(AuthSession, digest(raw))
    timestamp = now()
    if (not session or session.revoked_at or session.expires_at <= timestamp
            or session.last_seen_at + timedelta(seconds=settings("AUTH_SESSION_IDLE_TIMEOUT_SECONDS", 3600)) <= timestamp
            or session.provider != settings("AUTH_MODE", "local")
            or session.epoch != settings("AUTH_SESSION_EPOCH", 1)
            or not session.user or session.user.is_active != 1
            or session.auth_version != session.user.auth_version):
        return None
    # Touch using a guarded SQL update: never resurrect a concurrently revoked session.
    if session.last_seen_at < timestamp - timedelta(seconds=30):
        db.session.execute(update(AuthSession).where(
            AuthSession.session_hash == session.session_hash, AuthSession.revoked_at.is_(None),
        ).values(last_seen_at=timestamp))
        db.session.commit()
    g.current_user = g.user = session.user
    g.auth_session = session
    return session.user


def set_cookie(response, name, value, seconds):
    response.set_cookie(name, value, max_age=seconds, httponly=True,
                        secure=settings("AUTH_COOKIE_SECURE", False), samesite="Lax", path="/")


def clear_cookies(response):
    for name in (SESSION_COOKIE, BROWSER_COOKIE):
        response.delete_cookie(name, path="/", secure=settings("AUTH_COOKIE_SECURE", False),
                               httponly=True, samesite="Lax")


def create_session(user, response, *, expected_password_hash=None):
    check_policy(lock=True)
    timestamp = now()
    user_id, auth_version = user.id, user.auth_version
    conditions = [User.id == user_id, User.auth_version == auth_version, User.is_active == 1]
    if expected_password_hash is not None:
        conditions.append(User.password_hash == expected_password_hash)
    # Serializes with password reset/disable and verifies the credentials used for
    # this in-flight login still belong to the active account before issuing a session.
    result = db.session.execute(update(User).where(*conditions).values(last_login_at=timestamp)
                                .execution_options(synchronize_session=False))
    if result.rowcount != 1:
        raise AuthError("账号状态或凭据已变化，请重新登录", "CREDENTIALS_CHANGED")
    raw, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    previous = request.cookies.get(SESSION_COOKIE)
    if previous:
        AuthSession.query.filter_by(session_hash=digest(previous), revoked_at=None).update({"revoked_at": timestamp})
    ttl = settings("AUTH_SESSION_TTL_SECONDS", 28800)
    row = AuthSession(session_hash=digest(raw), user_id=user_id, auth_version=auth_version,
                      provider=settings("AUTH_MODE", "local"), epoch=settings("AUTH_SESSION_EPOCH", 1),
                      csrf_token=csrf, created_at=timestamp, last_seen_at=timestamp,
                      expires_at=timestamp + timedelta(seconds=ttl))
    db.session.add(row)
    user.last_login_at = timestamp
    browser = request.cookies.get(BROWSER_COOKIE)
    if browser:
        AuthLoginAttempt.query.filter_by(browser_hash=digest(browser), consumed_at=None).update({"consumed_at": timestamp})
    db.session.commit()
    set_cookie(response, SESSION_COOKIE, raw, ttl)
    response.delete_cookie(BROWSER_COOKIE, path="/", secure=settings("AUTH_COOKIE_SECURE", False), httponly=True, samesite="Lax")
    audit.info("login_succeeded user_id=%s provider=%s", user.id, row.provider)
    return row


def revoke_user_sessions(user_id):
    AuthSession.query.filter_by(user_id=user_id, revoked_at=None).update({"revoked_at": now()})


def browser_attempt():
    raw = request.cookies.get(BROWSER_COOKIE, "")
    if not raw or len(raw) > 128:
        return None
    row = db.session.get(AuthLoginAttempt, digest(raw))
    if (not row or row.purpose != "csrf" or row.consumed_at or row.expires_at <= now()
            or row.provider != settings("AUTH_MODE", "local") or row.epoch != settings("AUTH_SESSION_EPOCH", 1)):
        return None
    return row


def csrf_response():
    check_policy()
    user = get_session_user()
    if user:
        return jsonify(code=0, data={"csrf_token": g.auth_session.csrf_token})
    row = browser_attempt()
    raw = None
    if not row:
        raw = secrets.token_urlsafe(32)
        timestamp = now()
        row = AuthLoginAttempt(token_hash=digest(raw), browser_hash=digest(raw), purpose="csrf",
                               provider=settings("AUTH_MODE", "local"), epoch=settings("AUTH_SESSION_EPOCH", 1),
                               csrf_token=secrets.token_urlsafe(32), created_at=timestamp,
                               expires_at=timestamp + timedelta(minutes=10))
        db.session.add(row)
        db.session.commit()
    response = jsonify(code=0, data={"csrf_token": row.csrf_token})
    if raw:
        set_cookie(response, BROWSER_COOKIE, raw, 600)
    return response


def check_csrf():
    # Host fallback is only for local development; production has a fixed public origin.
    expected_origin = settings("AUTH_PUBLIC_BASE_URL", "") or request.host_url.rstrip("/")
    origin = request.headers.get("Origin")
    if not origin:
        referer = urlsplit(request.headers.get("Referer", ""))
        origin = f"{referer.scheme}://{referer.netloc}" if referer.scheme and referer.netloc else None
    if origin != expected_origin:
        raise AuthError("请求来源校验失败，请刷新页面重试", "CSRF_INVALID", 403)
    get_session_user()
    row = g.auth_session or browser_attempt()
    submitted = request.headers.get("X-CSRF-Token", "")
    if not row or not submitted or len(submitted) > 128 or not hmac.compare_digest(row.csrf_token, submitted):
        raise AuthError("页面凭据已过期，请刷新后重试", "CSRF_INVALID", 403)


def safe_return_to(value):
    if not isinstance(value, str) or not value or len(value) > 2048:
        return "/dashboard"
    decoded = value
    for _ in range(4):
        normalized = unquote(decoded)
        if normalized == decoded:
            break
        decoded = normalized
    else:
        return "/dashboard"
    try:
        parsed = urlsplit(decoded)
    except ValueError:
        return "/dashboard"
    if (not decoded.startswith("/") or decoded.startswith("//") or "\\" in decoded
            or any(ord(c) < 32 or ord(c) == 127 for c in decoded) or parsed.netloc or parsed.scheme
            or parsed.path.startswith(("/api", "/login"))):
        return "/dashboard"
    return value


def reserve_login_attempt(username):
    """Shared fixed-window limits; no dependence on untrusted forwarding headers."""
    timestamp = now()
    window = settings("AUTH_LOGIN_WINDOW_SECONDS", 300)
    for scope, value, multiplier in (("user", username, 1), ("ip", request.remote_addr or "unknown", 5)):
        key = digest(f"{scope}:{value}")
        db.session.execute(update(AuthLoginThrottle).where(
            AuthLoginThrottle.key_hash == key, AuthLoginThrottle.expires_at <= timestamp,
        ).values(attempts=0, expires_at=timestamp + timedelta(seconds=window)))
        if not db.session.get(AuthLoginThrottle, key):
            try:
                with db.session.begin_nested():
                    db.session.add(AuthLoginThrottle(key_hash=key, attempts=0,
                                                    expires_at=timestamp + timedelta(seconds=window)))
                    db.session.flush()
            except IntegrityError:
                pass
        limit = settings("AUTH_LOGIN_MAX_ATTEMPTS", 10) * multiplier
        result = db.session.execute(update(AuthLoginThrottle).where(
            AuthLoginThrottle.key_hash == key, AuthLoginThrottle.attempts < limit,
        ).values(attempts=AuthLoginThrottle.attempts + 1))
        db.session.commit()
        if not result.rowcount:
            raise AuthError("登录尝试过于频繁，请稍后重试", "LOGIN_RATE_LIMITED", 429)


def register_auth(app):
    @app.before_request
    def authenticate_request():
        if not request.path.startswith("/api/") or request.url_rule is None:
            return
        if request.method == "OPTIONS":
            return
        check_policy()
        path, method = request.path, request.method
        local = settings("AUTH_MODE", "local") == "local"
        if path in {"/api/auth/login", "/api/auth/password"} and not local:
            raise AuthError("当前登录方式已关闭", "AUTH_METHOD_DISABLED", 403)
        if path.startswith("/api/auth/sso/"):
            from .providers import get_provider
            provider = get_provider()
            if local or not provider or path not in {"/api/auth/sso/login", "/api/auth/sso/callback"}:
                raise AuthError("当前登录方式已关闭", "AUTH_METHOD_DISABLED", 403)
        if path in {"/api/auth/init", "/api/roles/init"}:
            raise AuthError("请使用服务端管理命令初始化账号和权限", "AUTH_METHOD_DISABLED", 403)
        public = {
            ("/api/auth/config", "GET"), ("/api/auth/csrf", "GET"),
            ("/api/auth/login", "POST"), ("/api/auth/sso/login", "GET"),
            ("/api/auth/sso/callback", "GET"),
        }
        # This exact route authenticates its own task token inside the handler.
        machine = request.endpoint == "webhook.WebhookTriggerView" and method == "POST"
        if not machine and (path, method) not in public and not get_session_user():
            raise AuthError("未登录或登录已过期")
        if not machine and method in {"POST", "PUT", "PATCH", "DELETE"}:
            check_csrf()

    @app.after_request
    def auth_response_headers(response):
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response
