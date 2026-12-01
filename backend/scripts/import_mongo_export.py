"""One-time, non-destructive importer for mongoexport JSON files.

Reads JSON arrays or newline-delimited JSON; never connects to or modifies MongoDB.
"""
from __future__ import annotations
import argparse
from datetime import UTC, datetime
import json
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.core.paths import PROJECT_ROOT
from app.database.catalog import ensure_catalog_indexes
from app.database.sqlite import SQLiteDatabase


ORDER = ("series", "seasons", "chapters", "episodes", "external_ids", "aliases",
         "metadata_sources", "source_status", "imdb_source_records", "jobs", "job_schedules", "import_jobs",
         "approval_queue", "media_assets", "audit_logs", "user_settings", "local_worker_status",
         "schema_migrations")


def convert_extended(value: Any) -> Any:
    if isinstance(value, list): return [convert_extended(item) for item in value]
    if isinstance(value, dict):
        if set(value) == {"$oid"}: return str(value["$oid"])
        if set(value) == {"$date"}:
            raw = value["$date"]
            if isinstance(raw, dict): raw = int(raw.get("$numberLong", "0"))
            if isinstance(raw, (int, float)): return datetime.fromtimestamp(raw / 1000, UTC)
            return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        for key, cast in (("$numberInt", int), ("$numberLong", int), ("$numberDouble", float), ("$numberDecimal", str)):
            if set(value) == {key}: return cast(value[key])
        if set(value) == {"$timestamp"}: return value["$timestamp"]
        return {key: convert_extended(item) for key, item in value.items()}
    return value


def read_export(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8-sig")
    try: raw = json.loads(text)
    except json.JSONDecodeError: raw = [json.loads(line) for line in text.splitlines() if line.strip()]
    if isinstance(raw, dict): raw = [raw]
    if not isinstance(raw, list) or any(not isinstance(item, dict) for item in raw):
        raise ValueError(f"Expected JSON documents in {path.name}")
    return [convert_extended(item) for item in raw]


def import_directory(source: Path, database: SQLiteDatabase) -> dict:
    ensure_catalog_indexes(database)
    report = {"imported": {}, "skipped_existing": {}, "missing_files": [], "errors": []}
    with database.transaction():
        for name in ORDER:
            path = source / f"{name}.json"
            if not path.is_file(): report["missing_files"].append(path.name); continue
            documents = read_export(path); inserted = skipped = 0
            collection = database[name]
            for document in documents:
                if "_id" not in document: raise ValueError(f"Document in {path.name} has no _id")
                identifier = str(document["_id"])
                if collection.find_one({"_id": identifier}): skipped += 1; continue
                document["_id"] = identifier
                collection.insert_one(document); inserted += 1
            report["imported"][name] = inserted
            report["skipped_existing"][name] = skipped
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Import preserved MongoDB JSON exports into local SQLite")
    parser.add_argument("export_dir", type=Path, help="Directory of <collection>.json files from mongoexport")
    args = parser.parse_args(); source = args.export_dir.resolve()
    if not source.is_dir(): raise SystemExit("Export directory was not found; no data was changed.")
    settings = get_settings(); path = Path(settings.catalogdesk_sqlite_path)
    if not path.is_absolute(): path = PROJECT_ROOT / path
    database = SQLiteDatabase(path)
    try:
        database.connect(); print(json.dumps(import_directory(source, database), indent=2))
    finally: database.close()

if __name__ == "__main__": main()
