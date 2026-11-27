"""Explicit, idempotent auth migration. Does not grant privileges or create users."""
from sqlalchemy import inspect, text
from app.models.base import db
from app.models.user import User
from app.models.auth import UserIdentity, AuthSession, AuthLoginAttempt, AuthLoginThrottle, AuthPolicy


def check_auth_schema():
    columns = {c["name"]: c for c in inspect(db.engine).get_columns("users")}
    if not {"display_name", "last_login_at", "is_platform_admin", "auth_version"}.issubset(columns) or not columns["password_hash"]["nullable"]:
        raise RuntimeError("Authentication schema requires migration: python -m app.manage_auth migrate")
    inspector = inspect(db.engine)
    if inspector.has_table("auth_sessions") and "auth_version" not in {c["name"] for c in inspector.get_columns("auth_sessions")}:
        raise RuntimeError("Authentication sessions require migration: python -m app.manage_auth migrate")


def migrate_auth_schema():
    User.__table__.create(db.engine, checkfirst=True)
    columns = {c["name"]: c for c in inspect(db.engine).get_columns("users")}
    for name, definition in {
        "display_name": "VARCHAR(200) NULL", "last_login_at": "DATETIME NULL",
        "is_platform_admin": "BOOLEAN NOT NULL DEFAULT 0",
        "auth_version": "INTEGER NOT NULL DEFAULT 1",
    }.items():
        if name not in columns:
            db.session.execute(text(f"ALTER TABLE users ADD COLUMN {name} {definition}"))
            db.session.commit()
    if not columns["password_hash"]["nullable"]:
        if db.engine.dialect.name in {"mysql", "mariadb"}:
            db.session.execute(text("ALTER TABLE users MODIFY COLUMN password_hash VARCHAR(255) NULL"))
            db.session.commit()
        elif db.engine.dialect.name == "sqlite":
            _sqlite_nullable_password()
        else:
            raise RuntimeError("Auth migration supports MySQL/MariaDB and SQLite only")
    for model in (UserIdentity, AuthSession, AuthLoginAttempt, AuthLoginThrottle, AuthPolicy):
        model.__table__.create(db.engine, checkfirst=True)
    if "auth_version" not in {c["name"] for c in inspect(db.engine).get_columns("auth_sessions")}:
        db.session.execute(text("ALTER TABLE auth_sessions ADD COLUMN auth_version INTEGER NOT NULL DEFAULT 1"))
        db.session.commit()
    check_auth_schema()


def _sqlite_nullable_password():
    """Rebuild only users while preserving its original schema, indexes and IDs."""
    import re
    db.session.remove()
    with db.engine.connect() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        connection.commit()
        try:
            with connection.begin():
                definition = connection.exec_driver_sql("SELECT sql FROM sqlite_master WHERE type='table' AND name='users'").scalar_one()
                # Only the known column constraint changes; unknown columns remain intact.
                replacement, count = re.subn(
                    r'(?i)(["`\[]?password_hash["`\]]?\s+VARCHAR\(255\))\s+NOT\s+NULL',
                    r'\1', definition,
                )
                if count != 1:
                    raise RuntimeError("Unrecognized SQLite users schema; migrate password_hash manually")
                replacement = re.sub(r'(?i)^CREATE TABLE\s+["`\[]?users["`\]]?', "CREATE TABLE users_auth_migration", replacement, count=1)
                extra = connection.exec_driver_sql("SELECT sql FROM sqlite_master WHERE tbl_name='users' AND type IN ('index','trigger') AND sql IS NOT NULL").scalars().all()
                columns = [row[1] for row in connection.exec_driver_sql("PRAGMA table_info(users)")]
                names = ", ".join('"' + name.replace('"', '""') + '"' for name in columns)
                connection.exec_driver_sql(replacement)
                connection.exec_driver_sql(f"INSERT INTO users_auth_migration ({names}) SELECT {names} FROM users")
                connection.exec_driver_sql("DROP TABLE users")
                connection.exec_driver_sql("ALTER TABLE users_auth_migration RENAME TO users")
                for statement in extra:
                    connection.exec_driver_sql(statement)
                if connection.exec_driver_sql("PRAGMA foreign_key_check").fetchone():
                    raise RuntimeError("Foreign key validation failed; auth migration rolled back")
        finally:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.commit()


if __name__ == "__main__":
    from app.manage_auth import main
    main(["migrate"])
