from concurrent.futures import ThreadPoolExecutor
import json
import sqlite3

import pytest

from app.core.config import Settings
from app.database.catalog import ensure_catalog_indexes
from app.database.sqlite import ReferentialIntegrityError, SQLiteDatabase
from app.jobs.queue import claim_job, create_job, ensure_job_indexes
from scripts.backup_sqlite import create_backup, validate_backup
from scripts.import_mongo_export import import_directory
from scripts.restore_sqlite import restore


def test_file_database_persists_and_foreign_keys_protect_catalog(tmp_path):
    path = tmp_path / "catalogdesk.sqlite3"
    db = SQLiteDatabase(path); db.connect(); ensure_catalog_indexes(db)
    db.series.insert_one({"_id": "series-1", "title": "Persistent", "content_kind": "anime"})
    db.episodes.insert_one({"_id": "episode-1", "series_id": "series-1", "episode_number": "1"})
    with pytest.raises(ReferentialIntegrityError):
        db.series.delete_one({"_id": "series-1"})
    assert db.health()
    db.close()
    reopened = SQLiteDatabase(path); reopened.connect()
    assert reopened.series.find_one({"_id": "series-1"})["title"] == "Persistent"
    assert reopened.episodes.count_documents({"series_id": "series-1"}) == 1
    reopened.close()


def test_schema_index_setup_is_idempotent_and_sort_handles_mixed_values():
    db = SQLiteDatabase(":memory:"); db.connect(); ensure_catalog_indexes(db)
    index_count = db._execute_read(lambda connection: connection.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%'").fetchone()[0])
    ensure_catalog_indexes(db)
    assert db._execute_read(lambda connection: connection.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%'").fetchone()[0]) == index_count
    db.mixed.insert_many([{"_id": "number", "value": 2}, {"_id": "text", "value": "a"}, {"_id": "date", "value": None}])
    assert [item["_id"] for item in db.mixed.find().sort("value")] == ["date", "number", "text"]
    db.close()


def test_two_sqlite_workers_cannot_claim_one_job(tmp_path):
    db = SQLiteDatabase(tmp_path / "jobs.sqlite3"); db.connect(); ensure_job_indexes(db)
    create_job(db, "imdb.bulk_import", {"dataset_dir": "data/imdb"})
    def attempt(name): return claim_job(db, name)
    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(attempt, ("worker-a", "worker-b")))
    assert sum(item is not None for item in claims) == 1
    db.close()


def test_backup_validation_restore_and_storage_merge(tmp_path, monkeypatch):
    root = tmp_path / "project-data"; database_path = root / "database" / "catalogdesk.sqlite3"
    root.mkdir(); (root / "storage" / "covers").mkdir(parents=True)
    (root / "storage" / "covers" / "saved.jpg").write_bytes(b"asset")
    db = SQLiteDatabase(database_path); db.connect(); ensure_catalog_indexes(db)
    db.series.insert_one({"_id": "saved", "title": "Before", "content_kind": "anime"}); db.close()
    monkeypatch.setattr("scripts.backup_sqlite.get_settings", lambda: Settings(_env_file=None, app_env="test", catalogdesk_sqlite_path=str(database_path), catalogdesk_data_dir=str(root)))
    monkeypatch.setattr("scripts.restore_sqlite.get_settings", lambda: Settings(_env_file=None, app_env="test", catalogdesk_sqlite_path=str(database_path), catalogdesk_data_dir=str(root)))
    archive = create_backup()
    assert validate_backup(archive)["database_integrity"] == "ok"
    db = SQLiteDatabase(database_path); db.connect(); db.series.update_one({"_id": "saved"}, {"$set": {"title": "Changed"}}); db.close()
    assert restore(archive)["applied"] is False
    assert restore(archive, apply=True)["applied"] is True
    reopened = SQLiteDatabase(database_path); reopened.connect()
    assert reopened.series.find_one({"_id": "saved"})["title"] == "Before"
    reopened.close()
    assert (root / "storage" / "covers" / "saved.jpg").read_bytes() == b"asset"
    assert len(list((root / "backups").glob("*.zip"))) >= 2


def test_mongo_json_export_import_is_non_destructive(tmp_path):
    exports = tmp_path / "exports"; exports.mkdir()
    (exports / "series.json").write_text(json.dumps([{"_id": {"$oid": "0123456789abcdef01234567"}, "title": "Imported", "content_kind": "anime"}]), encoding="utf-8")
    db = SQLiteDatabase(tmp_path / "destination.sqlite3"); db.connect(); ensure_catalog_indexes(db)
    first = import_directory(exports, db)
    second = import_directory(exports, db)
    assert first["imported"]["series"] == 1
    assert second["skipped_existing"]["series"] == 1
    assert db.series.find_one({"_id": "0123456789abcdef01234567"})["title"] == "Imported"
    db.close()
