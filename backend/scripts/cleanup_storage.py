from pathlib import Path
"""Manual temporary-storage cleanup and storage usage report."""

from __future__ import annotations

import argparse
import json

from app.core.config import get_settings
from app.core.paths import data_root
from app.core.storage_cleanup import cleanup_storage, storage_usage
from app.database.sqlite import SQLiteDatabase
from app.core.paths import PROJECT_ROOT


def main() -> int:
    parser = argparse.ArgumentParser(description="Clean CatalogDesk temporary storage safely")
    parser.add_argument("--dry-run", action="store_true", help="report eligible items without deleting them")
    parser.add_argument("--report", action="store_true", help="show storage usage without cleanup")
    args = parser.parse_args()
    settings = get_settings()
    root = data_root(settings.catalogdesk_data_dir or None)
    if args.report:
        print(json.dumps(storage_usage(root), indent=2))
        return 0
    database_path = Path(settings.catalogdesk_sqlite_path)
    if not database_path.is_absolute():
        database_path = PROJECT_ROOT / database_path
    database = SQLiteDatabase(database_path)
    try:
        database.connect()
        print(json.dumps(cleanup_storage(database, root=root, settings=settings, dry_run=args.dry_run),
                          default=str, indent=2))
        return 0
    finally:
        database.close()


if __name__ == "__main__":
    raise SystemExit(main())
