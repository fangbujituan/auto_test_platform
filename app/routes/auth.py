"""Configurable browser authentication; both providers share the same session."""
import hmac
import secrets
from datetime import timedelta

from flask import current_app, g, jsonify, redirect, request
from flask.views import MethodView
from flask_smorest import Blueprint
from sqlalchemy import update
from werkzeug.security import check_password_hash, generate_password_hash

from app.models.base import db
from app.models.auth import AuthSession, AuthLoginAttempt
from app.models.user import User
from app.models.project_member import ProjectMember
from app.schemas.auth import LoginRequestSchema, UpdateProfileRequestSchema, ChangePasswordRequestSchema
from app.services.auth.providers import get_provider, SSOAuthenticationError, SSOUnavailableError
from app.services.auth.identity import get_or_create_user
from app.services.auth.session import (
    AuthError, SESSION_COOKIE, BROWSER_COOKIE, audit, now, digest,
    settings, get_session_user, create_session, clear_cookies, csrf_response,
    safe_return_to, reserve_login_attempt, revoke_user_sessions, set_cookie,
)

auth_blp = Blueprint("auth", __name__, url_prefix="/api/auth", description="身份验证相关接口")
_DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_urlsafe(32))


def user_data(user):
    memberships = ProjectMember.query.filter_by(user_id=user.id).all()
    return {
        "id": user.id, "username": user.username, "email": user.email,
        "display_name": user.display_name, "status": user.is_active,
        "roles": sorted({m.role.name for m in memberships if m.role}),
        "is_platform_admin": bool(user.is_platform_admin),
        "auth_mode": settings("AUTH_MODE", "local"),
        "can_change_password": settings("AUTH_MODE", "local") == "local" and bool(user.password_hash),
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "last_login": user.last_login_at.isoformat() if user.last_login_at else None,
    }


def require_user():
    user = get_session_user()
    if not user:
        raise AuthError("未登录或登录已过期")
    return user


@auth_blp.route("/config")
class AuthConfigView(MethodView):
    def get(self):
        local = settings("AUTH_MODE", "local") == "local"
        result = {"mode": settings("AUTH_MODE", "local"), "password_login_enabled": local,
                  "sso_login_enabled": not local, "sso_flow": None, "sso_login_url": None}
        if not local:
            result.update(get_provider().public_config())
        return jsonify(code=0, data=result)


@auth_blp.route("/csrf")
class CSRFView(MethodView):
    def get(self):
        return csrf_response()


@auth_blp.route("/login")
class LoginView(MethodView):
    @auth_blp.arguments(LoginRequestSchema)
    def post(self, json_data):
        username, password = json_data["username"], json_data["password"]
        reserve_login_attempt(username)
        user = User.query.filter_by(username=username).first()
        password_hash = user.password_hash if user and user.password_hash else _DUMMY_PASSWORD_HASH
        valid = check_password_hash(password_hash, password)
        if not valid or not user or not user.password_hash or user.is_active != 1:
            audit.info("login_failed provider=local")
            raise AuthError("账号或密码错误，或账号不可用", "INVALID_CREDENTIALS")
        response = jsonify(code=0, message="登录成功", data={"user": user_data(user)})
        create_session(user, response, expected_password_hash=password_hash)
        return response


@auth_blp.route("/logout")
class LogoutView(MethodView):
    def post(self):
        user = require_user()
        g.auth_session.revoked_at = now()
        db.session.commit()
        response = jsonify(code=0, message="退出成功")
        clear_cookies(response)
        audit.info("logout user_id=%s", user.id)
        return response


@auth_blp.route("/current")
class CurrentUserView(MethodView):
    def get(self):
        return jsonify(code=0, data=user_data(require_user()))


@auth_blp.route("/profile")
class ProfileUpdateView(MethodView):
    @auth_blp.arguments(UpdateProfileRequestSchema)
    def put(self, json_data):
        user = require_user()
        if settings("AUTH_MODE", "local") != "local":
            raise AuthError("SSO 同步资料不可在此修改", "SSO_PROFILE_READ_ONLY", 403)
        user.email = json_data.get("email")
        db.session.commit()
        return jsonify(code=0, message="更新成功", data=user_data(user))


@auth_blp.route("/password")
class PasswordChangeView(MethodView):
    @auth_blp.arguments(ChangePasswordRequestSchema)
    def put(self, json_data):
        user = require_user()
        if not user.check_password(json_data["current_password"]):
            raise AuthError("当前密码错误", "INVALID_CREDENTIALS", 400)
        user.set_password(json_data["new_password"])
        revoke_user_sessions(user.id)
        db.session.commit()
        response = jsonify(code=0, message="密码已修改，请重新登录")
        clear_cookies(response)
        audit.info("password_changed user_id=%s", user.id)
        return response


@auth_blp.route("/init")
class InitUsersView(MethodView):
    def post(self):
        raise AuthError("请使用服务端管理命令初始化账号", "AUTH_METHOD_DISABLED", 403)


@auth_blp.route("/users")
class UsersListView(MethodView):
    def get(self):
        require_user()
        # Existing project member picker needs minimal directory information.
        users = User.query.filter_by(is_active=1).all()
        return jsonify(code=0, data=[{"id": u.id, "username": u.username, "email": u.email} for u in users])


@auth_blp.route("/sso/login")
class SSOLoginView(MethodView):
    def get(self):
        provider = get_provider()
        state, nonce, browser = (secrets.token_urlsafe(32) for _ in range(3))
        return_to = safe_return_to(request.args.get("next"))
        callback = current_app.config["AUTH_PUBLIC_BASE_URL"] + "/api/auth/sso/callback"
        try:
            result = provider.begin_login(state=state, nonce=nonce, redirect_uri=callback)
        except SSOAuthenticationError:
            raise
        except Exception:
            raise SSOUnavailableError() from None
        timestamp = now()
        db.session.add(AuthLoginAttempt(
            token_hash=digest(state), purpose="sso", browser_hash=digest(browser),
            provider="sso", epoch=settings("AUTH_SESSION_EPOCH", 1),
            nonce=nonce, return_to=return_to, private_context=result.context,
            created_at=timestamp, expires_at=timestamp + timedelta(minutes=5),
        ))
        db.session.commit()
        response = redirect(result.url)
        set_cookie(response, BROWSER_COOKIE, browser, 300)
        response.headers["Referrer-Policy"] = "no-referrer"
        return response


@auth_blp.route("/sso/callback")
class SSOCallbackView(MethodView):
    def get(self):
        state, browser = request.args.get("state", ""), request.cookies.get(BROWSER_COOKIE, "")
        if (len(request.args.getlist("state")) != 1 or not state or not browser
                or len(state) > 128 or len(browser) > 128):
            raise AuthError("登录事务无效，请重新登录", "SSO_TRANSACTION_INVALID", 400)
        row = db.session.get(AuthLoginAttempt, digest(state))
        timestamp = now()
        if (not row or row.purpose != "sso" or row.consumed_at or row.expires_at <= timestamp
                or row.provider != settings("AUTH_MODE", "local") or row.epoch != settings("AUTH_SESSION_EPOCH", 1)
                or not hmac.compare_digest(row.browser_hash, digest(browser))):
            raise AuthError("登录事务已失效，请重新登录", "SSO_TRANSACTION_INVALID", 400)
        context, target = {**(row.private_context or {}), "nonce": row.nonce}, row.return_to
        consumed = db.session.execute(update(AuthLoginAttempt).where(
            AuthLoginAttempt.token_hash == row.token_hash, AuthLoginAttempt.consumed_at.is_(None),
        ).values(consumed_at=timestamp))
        db.session.commit()
        if consumed.rowcount != 1:
            raise AuthError("登录事务已使用，请重新登录", "SSO_TRANSACTION_INVALID", 400)
        callback = current_app.config["AUTH_PUBLIC_BASE_URL"] + "/api/auth/sso/callback"
        try:
            identity = get_provider().complete_login(request.args, context, callback)
        except SSOAuthenticationError:
            raise
        except Exception:
            raise SSOUnavailableError() from None
        user = get_or_create_user(identity)
        response = redirect(safe_return_to(target))
        create_session(user, response)
        response.headers["Referrer-Policy"] = "no-referrer"
        return response


@auth_blp.route("/sso/exchange")
class SSOExchangeView(MethodView):
    def post(self):
        raise AuthError("尚未配置身份交换适配器", "AUTH_METHOD_DISABLED", 403)
