"""Bounded file retention cleanup. Read-only unless --apply is explicitly passed."""
import argparse
import json

from app.migrations.file_service_migration import maintenance_app
from app.services.file_service import cleanup_files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--apply', action='store_true', help='Remove only eligible unreferenced expired/trash files')
    mode.add_argument('--dry-run', action='store_true', help='Preview eligible objects (default)')
    parser.add_argument('--limit', type=int, default=100, help='Maximum objects per invocation (1–1000)')
    args = parser.parse_args()
    if not 1 <= args.limit <= 1000:
        parser.error('--limit must be between 1 and 1000')
    with maintenance_app().app_context():
        result = cleanup_files(dry_run=not args.apply, limit=args.limit)
        print(json.dumps(result, ensure_ascii=False))
    if result.get('errors'):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
