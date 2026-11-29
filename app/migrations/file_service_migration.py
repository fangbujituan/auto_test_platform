"""Add private file metadata and reference tables without changing permissions."""
import argparse
import json
import os
from pathlib import Path

from flask import Flask
from sqlalchemy import inspect

from app.models.base import db
from app.models.file_asset import FileAsset, FileReference


MODELS = (FileAsset, FileReference)


def migrate_file_service_schema(dry_run=False):
    existing = set(inspect(db.engine).get_table_names())
    missing = [model.__tablename__ for model in MODELS if model.__tablename__ not in existing]
    if not dry_run:
        for model in MODELS:
            model.__table__.create(bind=db.engine, checkfirst=True)
    return {'tablesToCreate' if dry_run else 'tablesCreated': missing,
            'permissionsChanged': False, 'existingFilesMoved': False}


def maintenance_app():
    # Avoid background workers, schedulers and unrelated startup migrations.
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parents[2] / '.env')
    from app.config.settings import config
    app = Flask('file-service-maintenance')
    app.config.from_object(config[os.getenv('FLASK_ENV') or 'development'])
    db.init_app(app)
    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true', help='Print the additive plan without writes')
    args = parser.parse_args()
    with maintenance_app().app_context():
        print(json.dumps(migrate_file_service_schema(dry_run=args.dry_run), ensure_ascii=False))


if __name__ == '__main__':
    main()
