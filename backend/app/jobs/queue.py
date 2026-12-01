from __future__ import annotations

from datetime import UTC, datetime, timedelta
import hashlib
import json
from typing import Any
from uuid import uuid4

from app.database.sqlite import ASCENDING, DESCENDING, ReturnDocument, DuplicateKeyError


def ensure_job_indexes(db) -> None:
    jobs = db["jobs"]
    jobs.create_index([("state", ASCENDING), ("priority", DESCENDING), ("run_at", ASCENDING), ("created_at", ASCENDING)])
    jobs.create_index([("state", ASCENDING), ("lease_expires_at", ASCENDING)])
    jobs.create_index([("idempotency_key", ASCENDING)], unique=True, sparse=True)
    jobs.create_index([("active_dedupe_key", ASCENDING)], unique=True, sparse=True)
    db["job_schedules"].create_index([("name", ASCENDING)], unique=True)


def public_job(job: dict | None) -> dict | None:
    if not job:
        return None
    result = dict(job)
    result["id"] = str(result.pop("_id"))
    result.pop("lease_token", None)
    result.pop("idempotency_key", None)
    result.pop("request_fingerprint", None)
    result.pop("active_dedupe_key", None)
    return result


def create_job(db, job_type: str, payload: dict[str, Any], *, priority: int = 0,
               max_attempts: int = 3, run_at: datetime | None = None,
               idempotency_key: str | None = None, tool_id: str | None = None) -> dict:
    if job_type not in {"imdb.bulk_import", "comick.library_batch"}:
        raise ValueError("Unsupported local job type")
    now = datetime.now(UTC)
    request_fingerprint = hashlib.sha256(json.dumps({"type": job_type, "tool_id": tool_id, "payload": payload,
                                                    "run_at": run_at.isoformat() if run_at else None}, sort_keys=True,
                                                    separators=(",", ":")).encode("utf-8")).hexdigest()
    active_key = f"{job_type}:{request_fingerprint}"
    document = {"_id": str(uuid4()), "type": job_type, "payload": payload, "state": "pending",
                "priority": max(-10, min(10, priority)), "attempts": 0,
                "max_attempts": max(1, min(10, max_attempts)), "progress": {"current": 0, "total": None, "message": "Queued"},
                "created_at": now, "updated_at": now, "run_at": run_at or now,
                "lease_token": None, "lease_expires_at": None, "worker_id": None,
                "cancel_requested": False, "error": None, "request_fingerprint": request_fingerprint,
                "active_dedupe_key": active_key}
    if tool_id:
        document["tool_id"] = tool_id
    if job_type == "comick.library_batch":
        document["item_results"] = [{"index": index, "hid": item["hid"], "status": "pending"}
                                    for index, item in enumerate(payload.get("items", []))]
    if idempotency_key:
        document["idempotency_key"] = idempotency_key
    try:
        db["jobs"].insert_one(document)
    except DuplicateKeyError:
        existing = db["jobs"].find_one({"idempotency_key": idempotency_key}) if idempotency_key else None
        if existing:
            if existing.get("request_fingerprint") != request_fingerprint:
                raise ValueError("Idempotency-Key was already used for a different job request")
            return public_job(existing)
        existing = db["jobs"].find_one({"active_dedupe_key": active_key})
        if existing:
            return public_job(existing)
        raise
    return public_job(document)


def claim_job(db, worker_id: str, lease_seconds: int = 60) -> dict | None:
    now = datetime.now(UTC)
    token = str(uuid4())
    job = db["jobs"].find_one_and_update(
        {"$or": [
            {"state": "pending", "run_at": {"$lte": now}, "cancel_requested": {"$ne": True}},
            {"state": "running", "lease_expires_at": {"$lte": now}, "cancel_requested": {"$ne": True}},
        ]},
        {"$set": {"state": "running", "worker_id": worker_id, "lease_token": token,
                  "lease_expires_at": now + timedelta(seconds=lease_seconds), "updated_at": now,
                  "progress.message": "Running"}, "$inc": {"attempts": 1}},
        sort=[("priority", DESCENDING), ("created_at", ASCENDING)], return_document=ReturnDocument.AFTER)
    return job


def update_progress(db, job: dict, current: int, total: int | None, message: str,
                    lease_seconds: int = 60) -> bool:
    now = datetime.now(UTC)
    result = db["jobs"].update_one({"_id": job["_id"], "state": "running", "lease_token": job["lease_token"]},
        {"$set": {"progress": {"current": max(0, current), "total": total, "message": message[:200]},
                  "lease_expires_at": now + timedelta(seconds=lease_seconds), "updated_at": now}})
    return result.modified_count == 1


def renew_lease(db, job: dict, lease_seconds: int) -> bool:
    now = datetime.now(UTC)
    result = db["jobs"].update_one({"_id": job["_id"], "state": "running", "lease_token": job["lease_token"]},
        {"$set": {"lease_expires_at": now + timedelta(seconds=lease_seconds), "updated_at": now}})
    return result.modified_count == 1


def cancellation_requested(db, job: dict) -> bool:
    current = db["jobs"].find_one({"_id": job["_id"], "lease_token": job["lease_token"]}, {"cancel_requested": 1})
    return not current or bool(current.get("cancel_requested"))


def finish_job(db, job: dict, *, result: dict | None = None) -> bool:
    now = datetime.now(UTC)
    response = db["jobs"].update_one({"_id": job["_id"], "state": "running", "lease_token": job["lease_token"]},
        {"$set": {"state": "completed", "result": result or {}, "completed_at": now, "updated_at": now,
                  "lease_token": None, "lease_expires_at": None, "worker_id": None,
                  "progress.message": "Completed"}, "$unset": {"active_dedupe_key": ""}})
    return response.modified_count == 1


def fail_job(db, job: dict, error: Exception) -> bool:
    now = datetime.now(UTC)
    retry = int(job.get("attempts", 1)) < int(job.get("max_attempts", 3))
    delay = min(3600, 2 ** min(10, int(job.get("attempts", 1))))
    state = "pending" if retry else "failed"
    update = {"$set": {"state": state, "error": {"type": type(error).__name__, "message": str(error)[:500]},
                  "run_at": now + timedelta(seconds=delay) if retry else now,
                  "updated_at": now, "lease_token": None, "lease_expires_at": None, "worker_id": None,
                  "progress.message": "Retry scheduled" if retry else "Failed"}}
    if not retry:
        update["$unset"] = {"active_dedupe_key": ""}
    response = db["jobs"].update_one({"_id": job["_id"], "state": "running", "lease_token": job["lease_token"]}, update)
    return response.modified_count == 1


def cancel_job(db, job_id: str) -> dict | None:
    now = datetime.now(UTC)
    db["jobs"].update_one({"_id": job_id, "state": "pending"},
        {"$set": {"state": "cancelled", "cancel_requested": True, "updated_at": now,
                  "completed_at": now, "progress.message": "Cancelled"}, "$unset": {"active_dedupe_key": ""}})
    db["jobs"].update_one({"_id": job_id, "state": "running"},
        {"$set": {"cancel_requested": True, "updated_at": now}})
    return public_job(db["jobs"].find_one({"_id": job_id}))


def pause_job(db, job_id: str) -> dict | None:
    now = datetime.now(UTC)
    db["jobs"].update_one({"_id": job_id, "state": "pending"},
        {"$set": {"state": "paused", "pause_requested": False, "updated_at": now,
                   "progress.message": "Paused"}})
    db["jobs"].update_one({"_id": job_id, "state": "running"},
        {"$set": {"pause_requested": True, "updated_at": now,
                   "progress.message": "Pausing after the current item"}})
    return public_job(db["jobs"].find_one({"_id": job_id}))


def pause_running_job(db, job: dict) -> bool:
    now = datetime.now(UTC)
    result = db["jobs"].update_one({"_id": job["_id"], "state": "running", "lease_token": job["lease_token"]},
        {"$set": {"state": "paused", "pause_requested": False, "updated_at": now,
                   "lease_token": None, "lease_expires_at": None, "worker_id": None,
                   "progress.message": "Paused"}})
    return result.modified_count == 1


def resume_job(db, job_id: str) -> dict | None:
    now = datetime.now(UTC)
    db["jobs"].update_one({"_id": job_id, "state": "paused"},
        {"$set": {"state": "pending", "pause_requested": False, "cancel_requested": False,
                   "run_at": now, "updated_at": now, "progress.message": "Resumed"}})
    return public_job(db["jobs"].find_one({"_id": job_id}))


def record_item_result(db, job: dict, index: int, result: dict, *, lease_seconds: int = 60) -> bool:
    current = db["jobs"].find_one({"_id": job["_id"], "state": "running", "lease_token": job["lease_token"]})
    if not current:
        return False
    items = list(current.get("item_results", []))
    if index < 0 or index >= len(items):
        return False
    items[index] = {"index": index, "hid": job["payload"]["items"][index]["hid"], **result}
    now = datetime.now(UTC)
    updated = db["jobs"].update_one({"_id": job["_id"], "state": "running", "lease_token": job["lease_token"]},
        {"$set": {"item_results": items, "updated_at": now,
                   "lease_expires_at": now + timedelta(seconds=lease_seconds)}})
    return updated.modified_count == 1


def recover_exhausted_jobs(db) -> int:
    now = datetime.now(UTC)
    cancelled = db["jobs"].update_many({"state": "running", "cancel_requested": True,
                                         "lease_expires_at": {"$lte": now}},
        {"$set": {"state": "cancelled", "updated_at": now, "completed_at": now, "lease_token": None,
                  "worker_id": None, "lease_expires_at": None, "progress.message": "Cancelled after worker lease expired"},
         "$unset": {"active_dedupe_key": ""}})
    paused = db["jobs"].update_many({"state": "running", "pause_requested": True,
                                      "lease_expires_at": {"$lte": now}, "cancel_requested": {"$ne": True}},
        {"$set": {"state": "paused", "pause_requested": False, "updated_at": now,
                  "lease_token": None, "worker_id": None, "lease_expires_at": None,
                  "progress.message": "Paused after worker restart"}})
    result = db["jobs"].update_many({"state": "running", "lease_expires_at": {"$lte": now},
                                      "$expr": {"$gte": ["$attempts", "$max_attempts"]}},
        {"$set": {"state": "failed", "updated_at": now, "lease_token": None,
                  "worker_id": None, "lease_expires_at": None,
                  "error": {"type": "WorkerLeaseExpired", "message": "Worker lease expired after final attempt"}},
         "$unset": {"active_dedupe_key": ""}})
    return cancelled.modified_count + paused.modified_count + result.modified_count
