"""Server-only account administration. Passwords never appear in command arguments."""
import argparse
from getpass import getpass

from dotenv import load_dotenv
from flask import Flask

load_dotenv()
from app.models.base import db


def management_app():
    load_dotenv()
    # Import settings after dotenv so standalone commands use the deployment DB.
    from app.config.settings import config
    import os
    app = Flask(__name__)
    app.config.from_object(config[os.getenv("FLASK_ENV") or "development"])
    db.init_app(app)
    return app


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="Upgrade schema; no automatic administrator grants")
    create = commands.add_parser("create-local", help="Create a local account using a hidden password prompt")
    create.add_argument("username")
    create.add_argument("--platform-admin", action="store_true")
    for name in ("reset-password", "grant-admin", "revoke-admin", "disable", "enable"):
        command = commands.add_parser(name)
        command.add_argument("username")
    bind = commands.add_parser("bind-sso", help="Bind an independently verified official subject to an existing user")
    bind.add_argument("username")
    bind.add_argument("--namespace", required=True)
    bind.add_argument("--subject", required=True)
    bind.add_argument("--apply", action="store_true", help="Default is a dry run")
    commands.add_parser("cleanup", help="Remove expired sessions, transactions and login limits")
    args = parser.parse_args(argv)
    from app.utils.logger_config import setup_logging
    setup_logging()
    app = management_app()
    with app.app_context():
        from app.models.user import User
        from app.models.auth import UserIdentity, AuthSession, AuthLoginAttempt, AuthLoginThrottle
        from app.migrations.auth_migration import migrate_auth_schema, check_auth_schema
        from app.services.auth.session import now, revoke_user_sessions, audit
        if args.command == "migrate":
            migrate_auth_schema()
            print("Auth schema migrated. Existing accounts and privileges were not changed.")
            return
        check_auth_schema()
        if args.command == "cleanup":
            timestamp = now()
            counts = {
                "sessions": AuthSession.query.filter((AuthSession.expires_at <= timestamp) | (AuthSession.revoked_at.is_not(None))).delete(),
                "transactions": AuthLoginAttempt.query.filter(AuthLoginAttempt.expires_at <= timestamp).delete(),
                "limits": AuthLoginThrottle.query.filter(AuthLoginThrottle.expires_at <= timestamp).delete(),
            }
            db.session.commit()
            print(counts)
            return
        user = User.query.filter_by(username=args.username).first()
        if args.command == "create-local":
            if user or not 1 <= len(args.username) <= 50:
                parser.error("Username already exists or is invalid")
            user = User(username=args.username, is_active=1, is_platform_admin=args.platform_admin)
            db.session.add(user)
        elif user is None:
            parser.error("User not found")
        if args.command in {"create-local", "reset-password"}:
            password = getpass("Password (8+ characters): ")
            if not 8 <= len(password) <= 1024 or password != getpass("Confirm password: "):
                parser.error("Passwords do not match or have invalid length")
            user.set_password(password)
        elif args.command == "grant-admin":
            user.is_platform_admin = True
        elif args.command == "revoke-admin":
            user.is_platform_admin = False
        elif args.command in {"disable", "enable"}:
            user.is_active = int(args.command == "enable")
        elif args.command == "bind-sso":
            from app.services.auth.providers import VerifiedIdentity
            identity = VerifiedIdentity("sso", args.namespace, args.subject)
            existing = UserIdentity.query.filter_by(provider=identity.provider, identity_namespace=identity.namespace, subject=identity.subject).first()
            if existing and existing.user_id != user.id:
                parser.error("Identity is already linked to another user")
            print(f"Binding check passed for ATP user_id={user.id}; existing links are never overwritten.")
            if not args.apply:
                print("Dry run only. Add --apply after verifying the official identity independently.")
                return
            if not existing:
                db.session.add(UserIdentity(provider=identity.provider, identity_namespace=identity.namespace, subject=identity.subject, user_id=user.id))
        if args.command not in {"create-local", "reset-password"}:
            user.auth_version = User.auth_version + 1
        db.session.flush()
        revoke_user_sessions(user.id)
        db.session.commit()
        audit.info("account_administration action=%s user_id=%s", args.command, user.id)
        print(f"{args.command} completed for ATP user_id={user.id}; previous sessions revoked.")


if __name__ == "__main__":
    main()
