"""Explicit, repeatable upgrade from folder-bound bugs to the bug workbench.

Set ``BUG_WORKBENCH_DATABASE_URI`` and run this module. ``--dry-run`` only
describes pending work; ``--check`` verifies readiness without writing. This
module never loads .env or picks the application's database implicitly.

Existing bugs, IDs, fields and audit timestamps are preserved. Folder IDs and
paths are archived on each bug before its obsolete foreign key is detached;
API folders and interfaces are never changed by this migration.
"""
import argparse
import json
import os

from flask import Flask
from sqlalchemy import inspect, text

from app.models.base import db
from app.models.bug import Bug
from app.models.bug_workbench import (
    BugActivity, BugComment, BugCreateRequest, BugPersonalMark, BugView,
)


ADDED_COLUMNS = {
    "revision": "INTEGER NOT NULL DEFAULT 1",
    "verifier_id": "INTEGER NULL",
    "terminal_type": "VARCHAR(50) NULL",
    "issue_type": "VARCHAR(50) NULL",
    "discovery_stage": "VARCHAR(50) NULL",
    "discovery_method": "VARCHAR(50) NULL",
    "planned_start_date": "DATE NULL",
    "planned_end_date": "DATE NULL",
    "root_cause": "TEXT NULL",
    "developer_result": "TEXT NULL",
    "verification_result": "TEXT NULL",
    "closed_at": "DATETIME NULL",
    "status_changed_at": "DATETIME NULL",
    "legacy_folder_id": "INTEGER NULL",
    "legacy_folder_path": "TEXT NULL",
}
WORKBENCH_MODELS = (BugPersonalMark, BugComment, BugActivity, BugView, BugCreateRequest)
MIGRATION_HINT = (
    "set BUG_WORKBENCH_DATABASE_URI and run "
    "python -m app.migrations.bug_workbench_migration"
)


def bug_workbench_migration_plan():
    """Return the pending additive changes and detach count, without any writes."""
    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())
    missing_base = sorted({"bugs", "projects", "users", "api_folders"} - tables)
    if missing_base:
        raise RuntimeError("Initialize the platform schema before migration; missing tables: "
                           + ", ".join(missing_base))
    columns = {column["name"] for column in inspector.get_columns("bugs")}
    # Do not report success for a partial unrelated or hand-crafted bugs table.
    original = set(Bug.__table__.columns.keys()) - set(ADDED_COLUMNS)
    missing_original = sorted(original - columns)
    if missing_original:
        raise RuntimeError("Existing bugs table is incomplete; missing original columns: "
                           + ", ".join(missing_original))
    indexes = {index["name"] for index in inspector.get_indexes("bugs")}
    with db.engine.connect() as connection:
        pending = connection.execute(text("SELECT COUNT(*) FROM bugs WHERE folder_id IS NOT NULL")).scalar_one()
    return {
        "add_columns": [name for name in ADDED_COLUMNS if name not in columns],
        "create_tables": [model.__tablename__ for model in WORKBENCH_MODELS if model.__tablename__ not in tables],
        "create_indexes": sorted(index.name for index in Bug.__table__.indexes if index.name not in indexes),
        "detach_folder_links": pending,
    }


def check_bug_workbench_schema():
    """Read-only startup/upgrade diagnostic; never silently upgrades old data."""
    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())
    missing = []
    for model in (Bug, *WORKBENCH_MODELS):
        name = model.__tablename__
        if name not in tables:
            missing.append(name)
            continue
        actual = {column["name"] for column in inspector.get_columns(name)}
        missing.extend(f"{name}.{column}" for column in sorted(set(model.__table__.columns.keys()) - actual))
    if missing:
        raise RuntimeError("Bug workbench schema requires migration: " + MIGRATION_HINT
                           + "; missing " + ", ".join(missing))
    with db.engine.connect() as connection:
        attached = connection.execute(text("SELECT COUNT(*) FROM bugs WHERE folder_id IS NOT NULL")).scalar_one()
    if attached:
        raise RuntimeError("Bug workbench still has legacy folder links: " + MIGRATION_HINT)


def _archived_folder_path(folder_id, project_id, folders):
    """Preserve hierarchy with a bounded walk even for damaged imported trees."""
    segments, visited = [], set()
    current_id = folder_id
    while current_id is not None:
        if current_id in visited:
            segments.append(f"[cycle:{current_id}]")
            break
        visited.add(current_id)
        folder = folders.get(current_id)
        if folder is None:
            segments.append(f"[missing:{current_id}]")
            break
        if folder["project_id"] != project_id:
            # Do not copy another project's folder name into this project's bug.
            segments.append(f"[unavailable:{current_id}]")
            break
        segments.append(folder["name"] or f"[folder:{current_id}]")
        current_id = folder["parent_id"]
    return " / ".join(reversed(segments))


def _verifier_foreign_key(inspector):
    return next((fk for fk in inspector.get_foreign_keys("bugs")
                 if fk.get("constrained_columns") == ["verifier_id"]), None)


def migrate_bug_workbench_schema():
    """Add schema, then archive/detach legacy links in a single data transaction."""
    dialect = db.engine.dialect.name
    if dialect not in {"sqlite", "mysql", "mariadb"}:
        raise RuntimeError(f"Bug workbench migration does not support database dialect: {dialect}")
    plan = bug_workbench_migration_plan()
    with db.engine.begin() as connection:
        inspector = inspect(connection)
        columns = {column["name"] for column in inspector.get_columns("bugs")}
        foreign_key = _verifier_foreign_key(inspector)
        if dialect == "sqlite" and "verifier_id" in columns and foreign_key is None:
            raise RuntimeError("SQLite bugs.verifier_id exists without its foreign key; "
                               "a reviewed table rebuild is required before migration")
        if foreign_key and (foreign_key.get("referred_table") != "users"
                            or foreign_key.get("referred_columns") != ["id"]):
            raise RuntimeError("bugs.verifier_id has an incompatible foreign key")
        for name, definition in ADDED_COLUMNS.items():
            if name not in columns:
                if name == "verifier_id" and dialect == "sqlite":
                    definition += " REFERENCES users(id)"
                connection.execute(text(f"ALTER TABLE bugs ADD COLUMN {name} {definition}"))
        if dialect in {"mysql", "mariadb"} and foreign_key is None:
            connection.execute(text("ALTER TABLE bugs ADD CONSTRAINT fk_bugs_verifier_id "
                                    "FOREIGN KEY (verifier_id) REFERENCES users(id)"))
        for model in WORKBENCH_MODELS:
            model.__table__.create(bind=connection, checkfirst=True)
        for index in Bug.__table__.indexes:
            index.create(bind=connection, checkfirst=True)

    # DDL may auto-commit on MySQL. All business-row changes occur together only
    # after schema additions complete, and a rerun safely resumes partial DDL.
    with db.engine.begin() as connection:
        folders = {row["id"]: row for row in connection.execute(text(
            "SELECT id, name, project_id, parent_id FROM api_folders"
        )).mappings()}
        rows = connection.execute(text(
            "SELECT id, project_id, folder_id, legacy_folder_id, legacy_folder_path "
            "FROM bugs WHERE folder_id IS NOT NULL"
        )).mappings().all()
        for row in rows:
            if row["legacy_folder_id"] not in {None, row["folder_id"]}:
                raise RuntimeError(f"Bug {row['id']} has conflicting legacy folder IDs; resolve before migration")
            path = row["legacy_folder_path"] or _archived_folder_path(row["folder_id"], row["project_id"], folders)
            connection.execute(text(
                "UPDATE bugs SET legacy_folder_id = :folder_id, legacy_folder_path = :path, "
                "folder_id = NULL, updated_at = updated_at WHERE id = :id"
            ), {"folder_id": row["folder_id"], "path": path, "id": row["id"]})
    db.session.expire_all()
    check_bug_workbench_schema()
    return plan


def run_migration(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Report pending changes without writing")
    mode.add_argument("--check", action="store_true", help="Check upgraded schema without writing")
    args = parser.parse_args(argv)
    uri = os.environ.get("BUG_WORKBENCH_DATABASE_URI")
    if not uri:
        raise SystemExit("BUG_WORKBENCH_DATABASE_URI is required; no implicit database fallback")
    app = Flask("bug-workbench-migration")
    app.config.update(SQLALCHEMY_DATABASE_URI=uri, SQLALCHEMY_TRACK_MODIFICATIONS=False)
    db.init_app(app)
    with app.app_context():
        if args.dry_run:
            print(json.dumps(bug_workbench_migration_plan(), ensure_ascii=False, indent=2))
        elif args.check:
            check_bug_workbench_schema()
            print("Bug workbench schema is ready")
        else:
            migrate_bug_workbench_schema()
            print("Bug workbench schema is ready; existing bugs and API folders preserved")


if __name__ == "__main__":
    run_migration()
