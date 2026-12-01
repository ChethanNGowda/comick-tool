"""Single-process worker for the SQLite-backed local queue."""

from __future__ import annotations

import logging
import signal
import socket
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

from app.core.config import get_settings
from app.core.paths import PROJECT_ROOT, data_root
from app.core.storage_cleanup import cleanup_storage, owned_job_staging
from app.database.catalog import ensure_catalog_indexes
from app.database.sqlite import SQLiteDatabase
from app.jobs.queue import (cancellation_requested, claim_job, ensure_job_indexes,
                            fail_job, finish_job, recover_exhausted_jobs, renew_lease, update_progress)

logger = logging.getLogger("catalogdesk.worker")
stopping = threading.Event()


def run_imdb_bulk_import(database, job: dict, staging_dir: Path) -> dict:
    from app.connectors.anime.imdb.connector import IMDbConnector
    from app.connectors.anime.imdb.datasets import DATASET_FILES
    from app.connectors.anime.imdb.licensing import bulk_mode_ready
    from app.connectors.anime.imdb.repository import IMDbSQLiteSink
    from app.jobs.queue import cancellation_requested, update_progress

    settings = get_settings()
    ready, reason = bulk_mode_ready(settings)
    if not ready:
        raise RuntimeError(reason or "IMDb bulk connector is disabled")
    data_dir = Path(job["payload"].get("dataset_dir") or settings.imdb_dataset_dir)
    if not data_dir.is_absolute():
        data_dir = PROJECT_ROOT / data_dir
    files = {name: data_dir / filename for name, filename in DATASET_FILES.items()
             if (data_dir / filename).is_file()}
    missing = [name for name in ("basics", "episodes", "akas") if name not in files]
    if missing:
        raise FileNotFoundError(f"Missing required IMDb dataset files in {data_dir}: {', '.join(missing)}")
    if not settings.imdb_include_ratings:
        files.pop("ratings", None)
    update_progress(database, job, 0, None, "Streaming official IMDb files", settings.local_worker_lease_seconds)
    sink = IMDbSQLiteSink(database)
    class JobSink:
        def __init__(self): self.count = 0
        def __call__(self, row):
            sink(row)
            self.count += 1
            if self.count % 1000 == 0:
                update_progress(database, job, self.count, None, "Imported IMDb observations", settings.local_worker_lease_seconds)
                if cancellation_requested(database, job):
                    raise InterruptedError("IMDb import cancelled")
    try:
        summary = IMDbConnector(settings).import_bulk_files(
            files, JobSink(), temporary_root=staging_dir, retain_staging=True)
    finally:
        sink.flush()
    if cancellation_requested(database, job):
        raise InterruptedError("IMDb import cancelled")
    database["source_status"].update_one(
        {"source_id": "imdb", "mode": "bulk"},
        {"$set": {"source_id": "imdb", "mode": "bulk", "status": "success",
                  "coverage_status": "complete" if summary.coverage_complete else "partial",
                  "pagination_status": "complete", "returned_record_count": summary.emitted_episodes + summary.emitted_series,
                  "returned_episode_count": summary.emitted_episodes, "returned_series_count": summary.emitted_series,
                  "skipped_unjoined_episodes": summary.skipped_unjoined_episodes,
                  "last_successful_request": summary.imported_at, "last_failed_request": None,
                  "rows": summary.rows, "field_coverage": summary.field_coverage}}, upsert=True)
    return {"series": summary.emitted_series, "episodes": summary.emitted_episodes,
            "skipped_unjoined_episodes": summary.skipped_unjoined_episodes,
            "coverage_complete": summary.coverage_complete}


def process_job(database, job: dict, lease_seconds: int = 60) -> None:
    settings = get_settings()
    root = data_root(settings.catalogdesk_data_dir or None)
    completed = False
    heartbeat_stop = threading.Event()
    def heartbeat() -> None:
        interval = max(2, lease_seconds // 3)
        while not heartbeat_stop.wait(interval):
            if not renew_lease(database, job, lease_seconds):
                return
            database["local_worker_status"].update_one({"_id": "local"}, {"$set": {
                "worker_id": job.get("worker_id"), "active": True, "last_seen": datetime.now(UTC)}}, upsert=True)
    heartbeat_thread = threading.Thread(target=heartbeat, name="job-lease-heartbeat", daemon=True)
    heartbeat_thread.start()
    try:
        with owned_job_staging(root, str(job["_id"])) as staging_dir:
            if job["type"] == "imdb.bulk_import":
                result = run_imdb_bulk_import(database, job, staging_dir)
            elif job["type"] == "comick.library_batch":
                from app.jobs.comick_library import process_comick_library_batch
                result = process_comick_library_batch(database, job, settings, lease_seconds)
            else:
                raise ValueError("Unsupported local job type")
            if result.get("_job_state") in {"paused", "cancelled", "lease_lost"}:
                return
            # Results are committed before the staging directory becomes eligible for cleanup.
            completed = finish_job(database, job, result=result)
    except InterruptedError:
        database["jobs"].update_one({"_id": job["_id"], "lease_token": job["lease_token"]},
            {"$set": {"state": "cancelled", "updated_at": datetime.now(UTC),
                      "completed_at": datetime.now(UTC), "lease_token": None,
                      "lease_expires_at": None, "worker_id": None,
                      "progress.message": "Cancelled"}, "$unset": {"active_dedupe_key": ""}})
    except Exception as exc:
        logger.warning("local_job_failed", extra={"job_id": job["_id"], "error_type": type(exc).__name__})
        if job.get("type") == "imdb.bulk_import":
            database["source_status"].update_one(
                {"source_id": "imdb", "mode": "bulk"},
                {"$set": {"source_id": "imdb", "mode": "bulk", "status": "failed",
                          "coverage_status": "unknown", "pagination_status": "incomplete",
                          "last_failed_request": datetime.now(UTC).isoformat(),
                          "error_details": f"IMDb bulk job failed: {type(exc).__name__}"}}, upsert=True)
        fail_job(database, job, exc)
    finally:
        heartbeat_stop.set()
        heartbeat_thread.join(timeout=2)
    if completed:
        cleanup_storage(database, root=root, settings=settings)


def worker_loop(database, *, worker_id: str, poll_seconds: float, lease_seconds: int,
                stop_event: threading.Event | None = None, stop_file: Path | None = None) -> None:
    event = stop_event or stopping
    recover_exhausted_jobs(database)
    last_cleanup = 0.0
    while not event.is_set():
        if stop_file and stop_file.exists():
            event.set()
            break
        database["local_worker_status"].update_one({"_id": "local"}, {"$set": {
            "worker_id": worker_id, "active": True, "last_seen": datetime.now(UTC)}}, upsert=True)
        if time.monotonic() - last_cleanup >= get_settings().local_cleanup_interval_seconds:
            try:
                cleanup_storage(database)
            except Exception as exc:
                logger.warning("scheduled_storage_cleanup_failed", extra={"error_type": type(exc).__name__})
            last_cleanup = time.monotonic()
        job = claim_job(database, worker_id, lease_seconds)
        if job:
            process_job(database, job, lease_seconds)
        else:
            event.wait(poll_seconds)
    database["local_worker_status"].update_one({"_id": "local", "worker_id": worker_id}, {"$set": {
        "active": False, "last_seen": datetime.now(UTC), "stopped_at": datetime.now(UTC)}})
    try:
        cleanup_storage(database)
    except Exception as exc:
        logger.warning("shutdown_storage_cleanup_failed", extra={"error_type": type(exc).__name__})


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = get_settings()
    database_path = Path(settings.catalogdesk_sqlite_path)
    if not database_path.is_absolute():
        database_path = PROJECT_ROOT / database_path
    database = SQLiteDatabase(database_path)
    database.connect()
    ensure_catalog_indexes(database)
    ensure_job_indexes(database)
    worker_id = f"{socket.gethostname()}:{Path.cwd()}:{__import__('os').getpid()}"
    stop_file = data_root(settings.catalogdesk_data_dir or None) / "jobs" / "worker.stop"
    stop_file.unlink(missing_ok=True)
    signal.signal(signal.SIGINT, lambda *_: stopping.set())
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, lambda *_: stopping.set())
    logger.info("local_worker_started worker_id=%s", worker_id)
    try:
        worker_loop(database, worker_id=worker_id, poll_seconds=settings.local_worker_poll_seconds,
                    lease_seconds=settings.local_worker_lease_seconds, stop_file=stop_file)
    finally:
        database.close()
        logger.info("local_worker_stopped worker_id=%s", worker_id)


if __name__ == "__main__":
    main()
