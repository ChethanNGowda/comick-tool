from datetime import UTC, datetime, timedelta
import os

from app.database.sqlite import SQLiteDatabase

from app.core.config import Settings
from app.core.storage_cleanup import (OwnershipLock, cleanup_storage, storage_usage, owned_job_staging,
                                      job_staging_lock_path, temporary_storage_lock_path)
from app.jobs.queue import claim_job, create_job, ensure_job_indexes, fail_job, finish_job


def fixture(tmp_path):
    db = SQLiteDatabase(":memory:")
    db.connect()
    ensure_job_indexes(db)
    settings = Settings(local_temp_storage_limit_gb=1, local_cache_ttl_seconds=100,
                        local_temp_retention_seconds=200, local_failed_staging_retention_seconds=100)
    root = tmp_path / "data"
    for name in ("temp", "cache", "jobs/staging", "logs", "storage", "backups"):
        (root / name).mkdir(parents=True, exist_ok=True)
    return db, settings, root


def old_file(path, now, age=500, content=b"old"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    stamp = now.timestamp() - age
    os.utime(path, (stamp, stamp))
    return path


def test_expired_temp_and_cache_removed_but_permanent_storage_is_untouched(tmp_path):
    db, settings, root = fixture(tmp_path)
    now = datetime.now(UTC)
    temp = old_file(root / "temp" / "partial.part", now)
    cache = old_file(root / "cache" / "provider" / "response.json", now)
    asset = old_file(root / "storage" / "authorised_media" / "keep.png", now)
    backup = old_file(root / "backups" / "keep.zip", now)
    result = cleanup_storage(db, root=root, settings=settings, now=now)
    assert not temp.exists() and not cache.exists()
    assert asset.exists() and backup.exists()
    assert result["deleted_files"] == 2
    assert result["reclaimed_bytes"] == 6
    assert (root / "logs" / "cleanup.jsonl").exists()


def test_dry_run_reports_without_deleting_and_usage_report_counts_bytes(tmp_path):
    db, settings, root = fixture(tmp_path)
    now = datetime.now(UTC)
    target = old_file(root / "temp" / "old.bin", now, content=b"012345")
    report = storage_usage(root)
    assert report["temp"]["bytes"] == 6
    result = cleanup_storage(db, root=root, settings=settings, dry_run=True, now=now)
    assert result["would_delete_files"] == 1
    assert result["reclaimed_bytes"] == 6
    assert target.exists()


def test_active_job_reference_and_live_staging_lock_are_protected(tmp_path):
    db, settings, root = fixture(tmp_path)
    now = datetime.now(UTC)
    active = create_job(db, "imdb.bulk_import", {"path": str(root / "temp" / "active.bin")})
    target = old_file(root / "temp" / "active.bin", now)
    orphan = root / "jobs" / "staging" / "old-orphan"
    old_file(orphan / "partial.sqlite", now)
    stamp = now.timestamp() - 1000
    os.utime(orphan, (stamp, stamp))
    active_stage = root / "jobs" / "staging" / "locked-orphan"
    old_file(active_stage / "partial.sqlite", now)
    os.utime(active_stage, (stamp, stamp))
    lock_context = OwnershipLock(job_staging_lock_path(root, active_stage.name))
    lock_context.__enter__()
    try:
        os.utime(active_stage, (stamp, stamp))
        result = cleanup_storage(db, root=root, settings=settings, now=now)
    finally:
        lock_context.__exit__(None, None, None)
    assert target.exists()
    assert not orphan.exists()
    assert (active_stage / "partial.sqlite").exists()
    assert result["skipped_active"] >= 2


def test_failed_staging_retained_until_policy_and_retryable_jobs_never_cleaned(tmp_path):
    db, settings, root = fixture(tmp_path)
    now = datetime.now(UTC)
    failed = create_job(db, "imdb.bulk_import", {}, max_attempts=1)
    failed_running = claim_job(db, "worker")
    fail_job(db, failed_running, RuntimeError("expected"))
    failed_dir = root / "jobs" / "staging" / failed["id"]
    (failed_dir / "imdb-extraction" / "partial.sqlite").parent.mkdir(parents=True)
    (failed_dir / "imdb-extraction" / "partial.sqlite").write_bytes(b"failed")
    retryable = create_job(db, "imdb.bulk_import", {"dataset_dir": "retry"})
    retry_dir = root / "jobs" / "staging" / retryable["id"]
    (retry_dir / "partial.sqlite").parent.mkdir(parents=True)
    (retry_dir / "partial.sqlite").write_bytes(b"retry")
    # Failed work is retained during the policy window; expired failures can be removed.
    db.jobs.update_one({"_id": failed["id"]}, {"$set": {"updated_at": now - timedelta(seconds=30)}})
    cleanup_storage(db, root=root, settings=settings, now=now)
    assert failed_dir.exists()
    db.jobs.update_one({"_id": failed["id"]}, {"$set": {"updated_at": now - timedelta(seconds=300)}})
    result = cleanup_storage(db, root=root, settings=settings, now=now)
    assert not failed_dir.exists()
    assert retry_dir.exists()
    assert result["skipped_active"] >= 1


def test_success_staging_deleted_only_after_completed_job_record(tmp_path):
    db, settings, root = fixture(tmp_path)
    job = create_job(db, "imdb.bulk_import", {})
    staging = root / "jobs" / "staging" / job["id"]
    with owned_job_staging(root, job["id"]) as owned:
        (owned / "imdb-extraction").mkdir()
        (owned / "imdb-extraction" / "staging.sqlite3").write_bytes(b"committed only after result")
    pending = cleanup_storage(db, root=root, settings=settings)
    assert staging.exists()
    running = claim_job(db, "worker")
    assert finish_job(db, running, result={"episodes": 1})
    cleaned = cleanup_storage(db, root=root, settings=settings)
    assert not staging.exists()
    assert cleaned["deleted_directories"] == 1
    assert cleaned["deleted_files"] == 1


def test_symlink_outside_designated_storage_is_not_followed_or_removed(tmp_path):
    db, settings, root = fixture(tmp_path)
    now = datetime.now(UTC)
    outside = old_file(tmp_path / "outside.txt", now)
    link = root / "temp" / "outside-link"
    try:
        link.symlink_to(outside)
    except OSError:
        return
    result = cleanup_storage(db, root=root, settings=settings, now=now)
    assert outside.exists()
    assert link.exists()


def test_quota_overage_is_reported_without_evicting_fresh_or_retained_data(tmp_path):
    db, settings, root = fixture(tmp_path)
    settings = settings.model_copy(update={"local_temp_storage_limit_gb": 0})
    fresh = root / "temp" / "still-in-retention.part"
    fresh.parent.mkdir(parents=True, exist_ok=True)
    fresh.write_bytes(b"must retain")
    result = cleanup_storage(db, root=root, settings=settings)
    assert fresh.exists()
    assert any("quota" in item["error"] for item in result["errors"])


def test_designated_root_symlink_to_permanent_data_is_rejected(tmp_path):
    db, settings, root = fixture(tmp_path)
    old_backup = old_file(root / "backups" / "preserve.zip", datetime.now(UTC))
    (root / "cache").rmdir()
    try:
        (root / "cache").symlink_to(root / "backups", target_is_directory=True)
    except OSError:
        return
    try:
        cleanup_storage(db, root=root, settings=settings)
    except ValueError:
        pass
    else:
        raise AssertionError("cleanup must reject a temporary-root symlink")
    assert old_backup.exists()


def test_temporary_writer_lock_protects_files_from_cleanup(tmp_path):
    db, settings, root = fixture(tmp_path)
    now = datetime.now(UTC)
    temp = old_file(root / "temp" / "active-download.part", now)
    stamp = now.timestamp() - 1000
    os.utime(temp, (stamp, stamp))
    with OwnershipLock(temporary_storage_lock_path(root)):
        result = cleanup_storage(db, root=root, settings=settings, now=now)
    assert temp.exists()
    assert result["skipped_active"] >= 1


def test_expired_worker_job_staging_survives_restart_and_can_be_reclaimed(tmp_path):
    db, settings, root = fixture(tmp_path)
    now = datetime.now(UTC)
    job = create_job(db, "imdb.bulk_import", {"dataset_dir": "data/imdb"}, max_attempts=3)
    first_owner = claim_job(db, "worker-before-restart", lease_seconds=20)
    staging = root / "jobs" / "staging" / job["id"]
    with owned_job_staging(root, job["id"]) as stage:
        (stage / "imdb-extraction").mkdir()
        (stage / "imdb-extraction" / "resume.sqlite").write_bytes(b"resume state")
    db.jobs.update_one({"_id": job["id"]}, {"$set": {"lease_expires_at": now - timedelta(seconds=1)}})
    cleanup_storage(db, root=root, settings=settings, now=now)
    assert (staging / "imdb-extraction" / "resume.sqlite").exists()
    recovered = claim_job(db, "worker-after-restart", lease_seconds=20)
    assert recovered["_id"] == first_owner["_id"]
    with owned_job_staging(root, job["id"]) as stage:
        assert (stage / "imdb-extraction" / "resume.sqlite").exists()

