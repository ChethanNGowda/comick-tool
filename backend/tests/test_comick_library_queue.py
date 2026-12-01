from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

import app.jobs.comick_library as batch
import app.connectors.comick.client as connector
from app.api.routes import router
from app.core.config import Settings
from app.database.sqlite import SQLiteDatabase
from app.jobs.queue import claim_job, create_job, ensure_job_indexes, resume_job


def make_db():
    db = SQLiteDatabase(":memory:"); db.connect()
    ensure_job_indexes(db); connector.ensure_comick_indexes(db)
    db["comick_connections"].insert_one({"_id": connector.CONNECTION_ID,
        "granted_scopes": ["library:read", "library:write"], "status": "connected"})
    return db


class MemoryComicK:
    entries = {"Existing": {"hid": "Existing", "status": 1}}
    calls = []

    def __init__(self, settings, database):
        self.database = database

    def library_entry(self, hid):
        from app.connectors.comick.client import ComicKAPIError
        if hid not in self.entries:
            raise ComicKAPIError(404, "Not followed")
        return {"data": dict(self.entries[hid])}

    def write_library(self, hid, values, *, add):
        from app.connectors.comick.client import ComicKAPIError
        self.calls.append((hid, dict(values), add))
        if hid == "Fails":
            raise ComicKAPIError(400, "Invalid value")
        self.entries[hid] = {"hid": hid, **values}
        if hid == "Unclear":
            raise ComicKAPIError(504, "Timed out")
        return {"data": dict(self.entries[hid])}


def test_batch_processes_sequentially_continues_after_failure_and_verifies_ambiguous_result(monkeypatch):
    db = make_db()
    MemoryComicK.calls = []
    monkeypatch.setattr(batch, "ComicKClient", MemoryComicK)
    job = create_job(db, "comick.library_batch", {"items": [
        {"hid": "First", "operation": "add", "values": {"status": 1}},
        {"hid": "Fails", "operation": "add", "values": {"status": 1}},
        {"hid": "Unclear", "operation": "add", "values": {"status": 1}},
        {"hid": "Existing", "operation": "add", "values": {"status": 1}},
        {"hid": "Last", "operation": "add", "values": {"status": 1}},
    ]}, max_attempts=5)
    claimed = claim_job(db, "worker")
    result = batch.process_comick_library_batch(db, claimed, SimpleNamespace(comick_client_id="registered"))
    statuses = [row["status"] for row in db.jobs.find_one({"_id": job["id"]})["item_results"]]
    assert statuses == ["added_successfully", "failed", "added_successfully", "already_exists", "added_successfully"]
    assert [call[0] for call in MemoryComicK.calls] == ["First", "Fails", "Unclear", "Last"]
    assert result["summary"]["added_successfully"] == 3
    assert result["summary"]["failed"] == 1
    assert result["summary"]["already_exists"] == 1


def test_uncertain_outcome_is_not_retried_and_is_separately_marked(monkeypatch):
    db = make_db()
    class Uncertain(MemoryComicK):
        entries = {"Unclear": {"hid": "Unclear", "status": 5}}
        calls = []
        reads = 0
        def write_library(self, hid, values, *, add):
            self.calls.append(hid)
            raise connector.ComicKAPIError(504, "Timeout")
        def library_entry(self, hid):
            self.reads += 1
            if self.reads == 1:
                return {"data": {"hid": hid, "status": 5}}
            raise connector.ComicKAPIError(503, "Read unavailable")
    monkeypatch.setattr(batch, "ComicKClient", Uncertain)
    job = create_job(db, "comick.library_batch", {"items": [
        {"hid": "Unclear", "operation": "update", "values": {"status": 2}},
    ]})
    claimed = claim_job(db, "worker")
    batch.process_comick_library_batch(db, claimed, SimpleNamespace(comick_client_id="registered"))
    item = db.jobs.find_one({"_id": job["id"]})["item_results"][0]
    assert item["status"] == "outcome_uncertain"
    assert Uncertain.calls == ["Unclear"]


def test_unfollow_requires_verified_absence_and_skips_titles_already_missing(monkeypatch):
    db = make_db()
    class UnfollowClient(MemoryComicK):
        entries = {"Existing": {"hid": "Existing", "status": 1}}
        calls = []
        def delete_library(self, hid):
            self.calls.append(hid)
            self.entries.pop(hid, None)
    monkeypatch.setattr(batch, "ComicKClient", UnfollowClient)
    job = create_job(db, "comick.library_batch", {"items": [
        {"hid": "Existing", "operation": "unfollow", "values": {}},
        {"hid": "Absent", "operation": "unfollow", "values": {}},
    ]})
    claimed = claim_job(db, "worker")
    result = batch.process_comick_library_batch(db, claimed, SimpleNamespace(comick_client_id="registered"))
    statuses = [row["status"] for row in db.jobs.find_one({"_id": job["id"]})["item_results"]]
    assert statuses == ["removed_successfully", "already_absent"]
    assert result["summary"]["removed_successfully"] == 1
    assert UnfollowClient.calls == ["Existing"]


def test_unfollow_auth_failure_pauses_before_following_titles(monkeypatch):
    db = make_db()
    class UnauthorizedDelete(MemoryComicK):
        entries = {"Existing": {"hid": "Existing", "status": 1}}
        calls = []
        def delete_library(self, hid):
            self.calls.append(hid)
            raise connector.ComicKAPIError(403, "Permission denied")
    monkeypatch.setattr(batch, "ComicKClient", UnauthorizedDelete)
    job = create_job(db, "comick.library_batch", {"items": [
        {"hid": "Existing", "operation": "unfollow", "values": {}},
        {"hid": "Second", "operation": "unfollow", "values": {}},
    ]})
    claimed = claim_job(db, "worker")
    result = batch.process_comick_library_batch(db, claimed, SimpleNamespace(comick_client_id="registered"))
    stored = db.jobs.find_one({"_id": job["id"]})
    assert result["_job_state"] == "paused"
    assert stored["item_results"][0]["status"] == "blocked"
    assert stored["item_results"][1]["status"] == "pending"
    assert UnauthorizedDelete.calls == ["Existing"]


@pytest.mark.parametrize("status_code", [401, 403, 429])
def test_auth_permission_and_rate_limit_errors_pause_batch_without_submitting_following_items(monkeypatch, status_code):
    db = make_db()
    class StopOnError(MemoryComicK):
        entries = {}
        calls = []
        status_code = 429
        def library_entry(self, hid):
            self.calls.append(("read", hid))
            if hid == "First":
                raise connector.ComicKAPIError(self.status_code, "Provider blocked request", retry_after="30")
            return super().library_entry(hid)
        def write_library(self, hid, values, *, add):
            self.calls.append(("write", hid))
            return super().write_library(hid, values, add=add)
    StopOnError.status_code = status_code
    monkeypatch.setattr(batch, "ComicKClient", StopOnError)
    job = create_job(db, "comick.library_batch", {"items": [
        {"hid": "First", "operation": "add", "values": {"status": 1}},
        {"hid": "Second", "operation": "add", "values": {"status": 1}},
    ]})
    claimed = claim_job(db, "worker")
    outcome = batch.process_comick_library_batch(db, claimed, SimpleNamespace(comick_client_id="registered"))
    stored = db.jobs.find_one({"_id": job["id"]})
    assert outcome["_job_state"] == "paused"
    assert stored["state"] == "paused"
    assert stored["item_results"][0]["status"] == "blocked"
    assert stored["item_results"][1]["status"] == "pending"
    assert StopOnError.calls == [("read", "First")]


def test_worker_pause_after_item_and_resume_from_saved_progress(monkeypatch):
    db = make_db()
    class PauseAfterFirst(MemoryComicK):
        entries = {}
        calls = []
        def write_library(self, hid, values, *, add):
            result = super().write_library(hid, values, add=add)
            if hid == "First":
                job_id = db.jobs.find_one({"state": "running"})["_id"]
                db.jobs.update_one({"_id": job_id}, {"$set": {"pause_requested": True}})
            return result
    monkeypatch.setattr(batch, "ComicKClient", PauseAfterFirst)
    job = create_job(db, "comick.library_batch", {"items": [
        {"hid": "First", "operation": "add", "values": {"status": 1}},
        {"hid": "Second", "operation": "add", "values": {"status": 1}},
    ]})
    claimed = claim_job(db, "worker-a")
    paused = batch.process_comick_library_batch(db, claimed, SimpleNamespace(comick_client_id="registered"))
    stored = db.jobs.find_one({"_id": job["id"]})
    assert paused["_job_state"] == "paused" and stored["state"] == "paused"
    assert [row["status"] for row in stored["item_results"]] == ["added_successfully", "pending"]
    assert resume_job(db, job["id"])["state"] == "pending"
    resumed = claim_job(db, "worker-b")
    result = batch.process_comick_library_batch(db, resumed, SimpleNamespace(comick_client_id="registered"))
    assert result["summary"]["added_successfully"] == 2
    assert db.jobs.find_one({"_id": job["id"]})["item_results"][1]["status"] == "added_successfully"
    assert [hid for hid, _values, _add in PauseAfterFirst.calls].count("First") == 1


def test_comick_queue_requires_approval_detects_duplicates_and_retries_only_known_failures(monkeypatch):
    db = make_db()
    app = FastAPI(); app.state.database = db; app.state.settings = Settings(comick_client_id="registered-client")
    app.include_router(router, prefix="/api")
    client = TestClient(app)
    duplicate = {"confirmed": True, "items": [
        {"hid": "One", "operation": "add", "values": {"status": 1}},
        {"hid": "One", "operation": "add", "values": {"status": 1}},
    ]}
    assert client.post("/api/comick/queue", json=duplicate).status_code == 422
    unapproved = {"confirmed": False, "items": [{"hid": "One", "operation": "add", "values": {"status": 1}}]}
    assert client.post("/api/comick/queue", json=unapproved).status_code == 422
    created = client.post("/api/comick/queue", json={"confirmed": True, "items": [
        {"hid": "One", "operation": "add", "values": {"status": 1}},
        {"hid": "Two", "operation": "add", "values": {"status": 1}},
    ]})
    assert created.status_code == 202
    job_id = created.json()["id"]
    assert client.post(f"/api/comick/queue/{job_id}/pause").json()["state"] == "paused"
    assert client.post(f"/api/comick/queue/{job_id}/resume").json()["state"] == "pending"
    db.jobs.update_one({"_id": job_id}, {"$set": {"state": "completed", "item_results": [
        {"index": 0, "hid": "One", "status": "failed"},
        {"index": 1, "hid": "Two", "status": "outcome_uncertain"},
    ]}})
    uncertain_retry = client.post(f"/api/comick/queue/{job_id}/retry", json={"indexes": [1]})
    assert uncertain_retry.status_code == 409
    retry = client.post(f"/api/comick/queue/{job_id}/retry", json={"indexes": [0]})
    assert retry.status_code == 202
    assert retry.json()["payload"]["items"] == [{"hid": "One", "operation": "add", "values": {"status": 1}}]
