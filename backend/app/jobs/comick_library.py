"""Sequential, restart-safe jobs for explicitly approved ComicK library edits."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from app.connectors.comick.client import CONNECTION_ID, ComicKAPIError, ComicKClient, _connection, _open
from app.providers.comick import ComicKProviderAdapter, ProviderError
from app.jobs.queue import (cancellation_requested, pause_running_job, record_item_result,
                            update_progress)


class StopLibraryBatch(Exception):
    def __init__(self, status_code: int, message: str, retry_after: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


def _matches(remote: dict, values: dict) -> bool:
    remote = remote.get("data", remote)
    for field, value in values.items():
        current = remote.get(field)
        if field == "progress":
            if value is None:
                if current is not None:
                    return False
                continue
            if not isinstance(current, dict):
                return False
            for key in ("hid", "number", "volume"):
                if key in value and current.get(key) != value[key]:
                    return False
        elif current != value:
            return False
    return True


def _history(database, action: str, hid: str, values: dict, status: str,
             response: dict | None = None, error: str | None = None) -> None:
    database["comick_operation_history"].insert_one({
        "_id": str(uuid4()), "action": action, "hid": hid, "request": values,
        "response": response, "status": status, "error": error,
        "at": datetime.now(UTC),
    })


def _read_entry(client: ComicKClient, hid: str) -> tuple[dict | None, str | None]:
    try:
        response = client.library_entry(hid)
        return response.get("data", response), None
    except ProviderError as exc:
        if exc.status_code in {401, 403, 429}:
            raise StopLibraryBatch(exc.status_code, str(exc), exc.retry_after) from exc
        if exc.status_code == 404:
            return None, None
        return None, str(exc)


def _perform_item(client: ComicKClient, database, item: dict) -> dict:
    hid = item["hid"]
    operation = item["operation"]
    values = item["values"]
    existing, read_error = _read_entry(client, hid)
    if read_error:
        _history(database, f"library_{operation}", hid, values, "failed",
                 error=f"Could not check for a duplicate: {read_error}")
        return {"status": "failed", "error": read_error}
    if operation == "unfollow":
        if not existing:
            _history(database, "library_unfollow", hid, {}, "already_absent",
                     response={"hid": hid}, error="Title was already absent from the ComicK library.")
            return {"status": "already_absent", "message": "Title was not followed; nothing was changed."}
        try:
            client.delete_library(hid)
        except ProviderError as exc:
            if exc.status_code in {401, 403, 429}:
                raise StopLibraryBatch(exc.status_code, str(exc), exc.retry_after) from exc
            if exc.status_code in {408, 500, 502, 503, 504}:
                error = "ComicK may have processed this unfollow. The result was not retried; verify the library entry manually."
                _history(database, "library_unfollow", hid, {}, "outcome_uncertain", error=error)
                return {"status": "outcome_uncertain", "error": error}
            _history(database, "library_unfollow", hid, {}, "failed", error=f"HTTP {exc.status_code}: {exc}")
            return {"status": "failed", "error": f"HTTP {exc.status_code}: {exc}"}
        # A successful HTTP DELETE is not sufficient evidence for reporting success.
        remaining, verify_error = _read_entry(client, hid)
        if verify_error:
            if any(code in verify_error for code in ("HTTP 401", "HTTP 403", "HTTP 429")):
                status = next((code for code in (401, 403, 429) if f"HTTP {code}" in verify_error), 503)
                raise StopLibraryBatch(status, verify_error)
            error = "ComicK accepted the unfollow request, but the follow-up read failed; verify manually."
            _history(database, "library_unfollow", hid, {}, "outcome_uncertain", error=error)
            return {"status": "outcome_uncertain", "error": error}
        if remaining is not None:
            error = "ComicK still reports this title in the library after the unfollow request."
            _history(database, "library_unfollow", hid, {}, "outcome_uncertain", remaining, error)
            return {"status": "outcome_uncertain", "remote": remaining, "error": error}
        _history(database, "library_unfollow", hid, {}, "removed_successfully",
                 response={"hid": hid, "verified_absent": True})
        return {"status": "removed_successfully", "message": "ComicK confirmed the title is no longer followed."}
    if existing and operation == "add":
        _history(database, "library_add", hid, values, "already_exists", existing,
                 "Title is already followed; no ComicK data was changed.")
        return {"status": "already_exists", "remote": existing,
                "message": "This title is already in the ComicK library; nothing was changed."}
    if not existing and operation == "update":
        _history(database, "library_update", hid, values, "failed",
                 error="This title is not in the ComicK library.")
        return {"status": "failed", "error": "This title is not in the ComicK library."}
    if existing and _matches(existing, values):
        _history(database, f"library_{operation}", hid, values, "already_current", existing,
                 "ComicK already has the requested values.")
        return {"status": "already_exists", "remote": existing,
                "message": "The ComicK entry already has the requested values."}
    try:
        response = client.write_library(hid, values, add=operation == "add")
        remote = response.get("data", response) if isinstance(response, dict) else None
        _history(database, f"library_{operation}", hid, values, "confirmed_by_comick", remote)
        return {"status": "added_successfully", "remote": remote,
                "message": "ComicK returned a successful response."}
    except ProviderError as exc:
        if exc.status_code in {401, 403, 429}:
            raise StopLibraryBatch(exc.status_code, str(exc), exc.retry_after) from exc
        # A timeout or gateway failure can happen after ComicK accepted the write.
        # Read back once; never blindly send the write again.
        if exc.status_code in {500, 502, 503, 504}:
            verified, verify_error = _read_entry(client, hid)
            if verified and _matches(verified, values):
                _history(database, f"library_{operation}", hid, values,
                         "verified_after_uncertain_response", verified)
                return {"status": "added_successfully", "remote": verified,
                        "message": "ComicK confirmed the requested values on a follow-up read."}
            error = "The write result could not be confirmed. Do not retry until you review the ComicK entry."
            if verify_error:
                error += f" Verification read failed: {verify_error}"
            _history(database, f"library_{operation}", hid, values, "outcome_uncertain", error=error)
            return {"status": "outcome_uncertain", "error": error}
        _history(database, f"library_{operation}", hid, values, "failed",
                 error=f"HTTP {exc.status_code}: {exc}")
        return {"status": "failed", "error": f"HTTP {exc.status_code}: {exc}",
                "retry_after": exc.retry_after}


def process_comick_library_batch(database, job: dict, settings, lease_seconds: int = 60) -> dict:
    try:
        connection = _connection(database)
    except ComicKAPIError as exc:
        if exc.status_code in {401, 403}:
            database["jobs"].update_one({"_id": job["_id"], "state": "running", "lease_token": job["lease_token"]},
                {"$set": {"state": "paused", "pause_requested": False, "updated_at": datetime.now(UTC),
                          "lease_token": None, "lease_expires_at": None, "worker_id": None,
                          "progress.message": f"Paused: {exc}"}})
            return {"_job_state": "paused"}
        raise
    if "library:write" not in connection.get("granted_scopes", []):
        database["jobs"].update_one({"_id": job["_id"], "state": "running", "lease_token": job["lease_token"]},
            {"$set": {"state": "paused", "pause_requested": False, "updated_at": datetime.now(UTC),
                      "lease_token": None, "lease_expires_at": None, "worker_id": None,
                      "progress.message": "Paused: ComicK library:write permission is no longer granted; reconnect with write access."}})
        return {"_job_state": "paused"}
    client = ComicKProviderAdapter(ComicKClient(settings, database), set(connection.get("granted_scopes", [])))
    items = job["payload"].get("items", [])
    total = len(items)
    for index, item in enumerate(items):
        current_job = database["jobs"].find_one({"_id": job["_id"], "lease_token": job["lease_token"]})
        if not current_job:
            return {"_job_state": "lease_lost"}
        if current_job.get("pause_requested"):
            pause_running_job(database, job)
            return {"_job_state": "paused"}
        if cancellation_requested(database, job):
            results = list(current_job.get("item_results", []))
            for pending_index in range(index, total):
                results[pending_index] = {"index": pending_index,
                    "hid": items[pending_index]["hid"], "status": "skipped",
                    "message": "Cancelled before this item was sent to ComicK."}
            database["jobs"].update_one({"_id": job["_id"], "state": "running",
                                          "lease_token": job["lease_token"]},
                {"$set": {"state": "cancelled", "item_results": results,
                          "cancel_requested": True, "completed_at": datetime.now(UTC),
                          "updated_at": datetime.now(UTC), "lease_token": None,
                          "lease_expires_at": None, "worker_id": None,
                          "progress.message": "Remaining items cancelled"},
                 "$unset": {"active_dedupe_key": ""}})
            return {"_job_state": "cancelled"}
        current_results = current_job.get("item_results", [])
        if index < len(current_results) and current_results[index].get("status") in {
                "added_successfully", "removed_successfully", "already_absent", "already_exists",
                "skipped", "failed", "outcome_uncertain", "needs_manual_review"}:
            update_progress(database, job, index + 1, total,
                            f"Resuming after {index + 1} of {total}", lease_seconds)
            continue
        # Re-read persisted consent before every remote mutation. Revoked permissions
        # pause this batch before the next item is submitted.
        current_connection = database["comick_connections"].find_one({"_id": CONNECTION_ID})
        if not current_connection or "library:write" not in current_connection.get("granted_scopes", []):
            record_item_result(database, job, index, {"status": "blocked",
                "error": "ComicK library:write permission is no longer available; no request was sent."},
                lease_seconds=lease_seconds)
            pause_running_job(database, job)
            return {"_job_state": "paused"}
        record_item_result(database, job, index, {"status": "processing"}, lease_seconds=lease_seconds)
        try:
            result = _perform_item(client, database, item)
        except StopLibraryBatch as exc:
            result = {"status": "blocked", "http_status": exc.status_code,
                      "retry_after": exc.retry_after,
                      "error": f"HTTP {exc.status_code}: {exc}. Remaining titles were not submitted."}
            record_item_result(database, job, index, result, lease_seconds=lease_seconds)
            _history(database, f"library_{item.get('operation', 'update')}", item["hid"],
                     item.get("values", {}), "blocked", error=result["error"])
            update_progress(database, job, index + 1, total,
                            f"Paused after provider HTTP {exc.status_code}", lease_seconds)
            pause_running_job(database, job)
            return {"_job_state": "paused"}
        except Exception as exc:
            result = {"status": "failed", "error": f"Item failed ({type(exc).__name__})."}
            _history(database, f"library_{item.get('operation', 'update')}", item["hid"],
                     item.get("values", {}), "failed", error=result["error"])
        record_item_result(database, job, index, result, lease_seconds=lease_seconds)
        update_progress(database, job, index + 1, total,
                        f"Processed {index + 1} of {total}", lease_seconds)
    final = database["jobs"].find_one({"_id": job["_id"], "lease_token": job["lease_token"]})
    if final and final.get("cancel_requested"):
        database["jobs"].update_one({"_id": job["_id"], "state": "running", "lease_token": job["lease_token"]},
            {"$set": {"state": "cancelled", "completed_at": datetime.now(UTC),
                      "updated_at": datetime.now(UTC), "lease_token": None,
                      "lease_expires_at": None, "worker_id": None,
                      "progress.message": "Cancelled"}, "$unset": {"active_dedupe_key": ""}})
        return {"_job_state": "cancelled"}
    results = final.get("item_results", []) if final else []
    summary = {status: sum(row.get("status") == status for row in results)
        for status in ("added_successfully", "removed_successfully", "already_absent", "already_exists", "failed", "skipped",
                              "needs_manual_review", "outcome_uncertain")}
    return {"items": results, "summary": summary}
