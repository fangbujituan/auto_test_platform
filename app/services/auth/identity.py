"""Map verified external identities to ATP users without implicit account linking."""
from datetime import datetime
import secrets

from flask import current_app
from sqlalchemy.exc import IntegrityError

from app.models.auth import UserIdentity
from app.models.base import db
from app.models.user import User
from app.services.auth.providers import SSOAuthenticationError, VerifiedIdentity


def _identity_query(identity: VerifiedIdentity):
    return UserIdentity.query.filter_by(
        provider=identity.provider,
        identity_namespace=identity.namespace,
        subject=identity.subject,
    )


def _sync_user(link, identity):
    user = db.session.get(User, link.user_id)
    if user is None or user.is_active != 1:
        raise SSOAuthenticationError("账号不可用，请联系管理员", error_code="ACCOUNT_DISABLED", status_code=403)
    if identity.display_name is not None:
        user.display_name = identity.display_name
    if identity.email is not None:
        user.email = identity.email
    user.last_login_at = datetime.now()
    link.profile_updated_at = user.last_login_at
    return user


def get_or_create_user(identity: VerifiedIdentity, *, auto_provision: bool | None = None) -> User:
    """Resolve a verified subject; the caller commits the authentication transaction.

    Local usernames, self-entered emails and display names are never used as linking
    keys. A first login creates only a user and identity, without project membership
    or platform privileges. An administrator must explicitly bind existing users.
    """
    if not isinstance(identity, VerifiedIdentity):
        raise SSOAuthenticationError()
    linked = _identity_query(identity).first()
    if linked is not None:
        return _sync_user(linked, identity)
    if auto_provision is None:
        auto_provision = current_app.config.get("AUTH_SSO_AUTO_PROVISION", True)
    if auto_provision is not True:
        raise SSOAuthenticationError("账号尚未开通，请联系管理员", error_code="SSO_ACCOUNT_NOT_PROVISIONED", status_code=403)
    try:
        # Both inserts are inside one savepoint: a losing concurrent first-login
        # must not leave an orphan user behind or roll back unrelated caller state.
        with db.session.begin_nested():
            user = User(
                username=f"sso_{secrets.token_hex(16)}",
                password_hash=None,
                display_name=identity.display_name,
                email=identity.email,
                is_active=1,
                is_platform_admin=False,
                last_login_at=datetime.now(),
            )
            db.session.add(user)
            db.session.flush()
            db.session.add(UserIdentity(
                user_id=user.id,
                provider=identity.provider,
                identity_namespace=identity.namespace,
                subject=identity.subject,
                profile_updated_at=user.last_login_at,
            ))
            db.session.flush()
        return user
    except IntegrityError:
        # A locking read sees the winner under MySQL REPEATABLE READ as well.
        linked = _identity_query(identity).with_for_update().first()
        if linked is None:
            raise SSOAuthenticationError("账号绑定冲突，请联系管理员", error_code="SSO_IDENTITY_CONFLICT", status_code=409) from None
        return _sync_user(linked, identity)
