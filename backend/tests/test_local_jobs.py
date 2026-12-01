from datetime import UTC, datetime, timedelta

from app.database.sqlite import SQLiteDatabase

from app.jobs.queue import (cancel_job, claim_job, create_job, ensure_job_indexes,
                            fail_job, finish_job, pause_job, public_job, recover_exhausted_jobs, resume_job)


def make_db():
    db = SQLiteDatabase(":memory:")
    db.connect()
    ensure_job_indexes(db)
    return db


def test_job_create_idempotency_and_duplicate_claim_protection():
    db = make_db()
    first = create_job(db, "imdb.bulk_import", {"dataset_dir": "data/imdb"}, idempotency_key="one")
    same = create_job(db, "imdb.bulk_import", {"dataset_dir": "data/imdb"}, idempotency_key="one")
    assert first["id"] == same["id"]
    claimed = claim_job(db, "worker-a", lease_seconds=20)
    assert claimed and claimed["state"] == "running"
    assert claim_job(db, "worker-b", lease_seconds=20) is None
    assert "lease_token" not in public_job(claimed)


def test_active_duplicate_jobs_are_suppressed_and_can_be_requeued_when_terminal():
    db = make_db()
    first = create_job(db, "imdb.bulk_import", {"dataset_dir": "data/imdb"})
    duplicate = create_job(db, "imdb.bulk_import", {"dataset_dir": "data/imdb"})
    assert first["id"] == duplicate["id"]
    claimed = claim_job(db, "worker")
    assert finish_job(db, claimed)
    later = create_job(db, "imdb.bulk_import", {"dataset_dir": "data/imdb"})
    assert later["id"] != first["id"]


def test_expired_worker_lease_recovers_job_and_old_owner_cannot_finish():
    db = make_db()
    created = create_job(db, "imdb.bulk_import", {})
    old = claim_job(db, "worker-a", lease_seconds=20)
    db.jobs.update_one({"_id": created["id"]}, {"$set": {"lease_expires_at": datetime.now(UTC) - timedelta(seconds=1)}})
    current = claim_job(db, "worker-b", lease_seconds=20)
    assert current["worker_id"] == "worker-b"
    assert current["lease_token"] != old["lease_token"]
    assert finish_job(db, old) is False
    assert finish_job(db, current, result={"episodes": 4}) is True
    assert db.jobs.find_one({"_id": created["id"]})["state"] == "completed"


def test_retry_backoff_and_final_failure():
    db = make_db()
    created = create_job(db, "imdb.bulk_import", {}, max_attempts=1)
    job = claim_job(db, "worker", lease_seconds=20)
    assert fail_job(db, job, RuntimeError("unavailable"))
    stored = db.jobs.find_one({"_id": created["id"]})
    assert stored["state"] == "failed"
    assert stored["error"]["type"] == "RuntimeError"
    retry = create_job(db, "imdb.bulk_import", {}, max_attempts=3)
    first = claim_job(db, "worker", lease_seconds=20)
    assert first["_id"] == retry["id"]
    fail_job(db, first, RuntimeError("temporary"))
    stored = db.jobs.find_one({"_id": retry["id"]})
    assert stored["state"] == "pending"
    assert stored["run_at"].replace(tzinfo=UTC) > datetime.now(UTC)
    assert claim_job(db, "worker-2", lease_seconds=20) is None


def test_pending_cancel_and_running_cancel_request():
    db = make_db()
    pending = create_job(db, "imdb.bulk_import", {})
    assert cancel_job(db, pending["id"])["state"] == "cancelled"
    running = create_job(db, "imdb.bulk_import", {})
    claimed = claim_job(db, "worker", lease_seconds=20)
    assert claimed["_id"] == running["id"]
    assert cancel_job(db, running["id"])["cancel_requested"] is True


def test_exhausted_expired_lease_is_marked_failed():
    db = make_db()
    job = create_job(db, "imdb.bulk_import", {}, max_attempts=1)
    claim_job(db, "worker", lease_seconds=20)
    db.jobs.update_one({"_id": job["id"]}, {"$set": {"lease_expires_at": datetime.now(UTC) - timedelta(seconds=1)}})
    assert recover_exhausted_jobs(db) == 1
    assert db.jobs.find_one({"_id": job["id"]})["state"] == "failed"


def test_sequential_queue_pause_resume_and_restart_claim_preserve_item_results():
    db = make_db()
    job = create_job(db, "comick.library_batch", {"items": [
        {"hid": "First", "operation": "add", "values": {"status": 1}},
        {"hid": "Second", "operation": "add", "values": {"status": 1}},
    ]})
    assert [row["status"] for row in job["item_results"]] == ["pending", "pending"]
    assert pause_job(db, job["id"])["state"] == "paused"
    assert claim_job(db, "worker") is None
    assert resume_job(db, job["id"])["state"] == "pending"
    claimed = claim_job(db, "worker")
    assert claimed["state"] == "running"
    results = db.jobs.find_one({"_id": job["id"]})["item_results"]
    results[0]["status"] = "added_successfully"
    db.jobs.update_one({"_id": job["id"]}, {"$set": {"item_results": results}})
    assert pause_job(db, job["id"])["pause_requested"] is True
    assert db.jobs.find_one({"_id": job["id"]})["item_results"][0]["status"] == "added_successfully"


def test_paused_batch_with_expired_worker_lease_recovers_as_paused():
    db = make_db()
    created = create_job(db, "comick.library_batch", {"items": [
        {"hid": "First", "operation": "add", "values": {"status": 1}},
    ]})
    claimed = claim_job(db, "worker-a")
    db.jobs.update_one({"_id": created["id"]}, {"$set": {
        "pause_requested": True,
        "lease_expires_at": datetime.now(UTC) - timedelta(seconds=1),
    }})
    assert recover_exhausted_jobs(db) == 1
    stored = db.jobs.find_one({"_id": created["id"]})
    assert stored["state"] == "paused" and stored["lease_token"] is None
    assert claim_job(db, "worker-b") is None
