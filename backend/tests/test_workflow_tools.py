from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.tools.routes as tool_routes
import app.connectors.comick.client as comick_client
from app.providers.comick import ComicKProviderAdapter
from app.api.routes import router
from app.core.config import Settings
from app.database.catalog import ensure_catalog_indexes
from app.database.sqlite import SQLiteDatabase


def make_client(settings=None):
    db = SQLiteDatabase(":memory:")
    db.connect()
    ensure_catalog_indexes(db)
    app = FastAPI()
    app.state.database = db
    app.state.settings = settings or Settings()
    app.include_router(router, prefix="/api")
    return TestClient(app), db


class MockComicK:
    current = {"hid": "One", "title": "One", "status": 1}
    def __init__(self, settings, db): pass
    def library_entry(self, hid):
        if hid == "One" and self.current is not None:
            return {"data": dict(self.current)}
        raise comick_client.ComicKAPIError(404, "Not followed")
    def delete_library(self, hid):
        if hid == "One":
            self.current = None
    def write_library(self, hid, values, *, add):
        return {"data": {"hid": hid, **values}}


def test_registry_only_exposes_validated_descriptions_and_dynamic_availability():
    api, _ = make_client(Settings(comick_client_id=""))
    result = api.get("/api/tools")
    assert result.status_code == 200
    tools = {row["id"]: row for row in result.json()["items"]}
    assert set(tools) == {"comick.library_batch", "comick.library_mass_management", "imdb.bulk_import", "catalog.scan_completeness"}
    assert tools["comick.library_batch"]["availability"]["state"] == "not_configured"
    assert tools["catalog.scan_completeness"]["availability"]["enabled"] is True
    assert all("handler" in row for row in tools.values())


def test_comick_tool_preview_and_approved_run_persist_one_use_job(monkeypatch):
    api, db = make_client(Settings(comick_client_id="registered-client"))
    db["comick_connections"].insert_one({"_id": comick_client.CONNECTION_ID,
        "status": "connected", "granted_scopes": ["library:read", "library:write"]})
    monkeypatch.setattr(tool_routes, "_build_comick_provider", lambda settings, database, scopes:
                        ComicKProviderAdapter(MockComicK(settings, database), scopes))
    preview = api.post("/api/tools/comick.library_batch/preview", json={"inputs": {"items": [
        {"hid": "One", "operation": "add", "values": {"status": 1}},
        {"hid": "Two", "operation": "add", "values": {"status": 1}},
    ]}})
    assert preview.status_code == 200
    data = preview.json()
    assert [item["status"] for item in data["plan"]] == ["already_followed_skip", "will_add"]
    unapproved = api.post("/api/tools/comick.library_batch/run", json={"preview_id": data["preview_id"]})
    assert unapproved.status_code == 409
    started = api.post("/api/tools/comick.library_batch/run", json={"preview_id": data["preview_id"], "approved": True})
    assert started.status_code == 202
    assert started.json()["job"]["tool_id"] == "comick.library_batch"
    duplicate = api.post("/api/tools/comick.library_batch/run", json={"preview_id": data["preview_id"], "approved": True})
    assert duplicate.status_code == 409
    assert db.jobs.count_documents({"tool_id": "comick.library_batch"}) == 1


def test_tool_preview_rejects_invalid_hids_and_provider_preflight_failures(monkeypatch):
    api, db = make_client(Settings(comick_client_id="registered-client"))
    db["comick_connections"].insert_one({"_id": comick_client.CONNECTION_ID,
        "status": "connected", "granted_scopes": ["library:read", "library:write"]})
    invalid = api.post("/api/tools/comick.library_batch/preview", json={"inputs": {"items": [
        {"hid": "bad hid", "operation": "add", "values": {"status": 1}},
    ]}})
    assert invalid.status_code == 422
    class RateLimited(MockComicK):
        def library_entry(self, hid): raise comick_client.ComicKAPIError(429, "Too many requests", retry_after="30")
    monkeypatch.setattr(tool_routes, "_build_comick_provider", lambda settings, database, scopes:
                        ComicKProviderAdapter(RateLimited(settings, database), scopes))
    blocked = api.post("/api/tools/comick.library_batch/preview", json={"inputs": {"items": [
        {"hid": "Two", "operation": "add", "values": {"status": 1}},
    ]}})
    assert blocked.status_code == 429
    assert db.tool_previews.count_documents({}) == 0


def test_mass_management_preview_distinguishes_unfollow_and_already_absent(monkeypatch):
    api, db = make_client(Settings(comick_client_id="registered-client"))
    db["comick_connections"].insert_one({"_id": comick_client.CONNECTION_ID,
        "status": "connected", "granted_scopes": ["library:read", "library:write"]})
    monkeypatch.setattr(tool_routes, "_build_comick_provider", lambda settings, database, scopes:
                        ComicKProviderAdapter(MockComicK(settings, database), scopes))
    preview = api.post("/api/tools/comick.library_mass_management/preview", json={"inputs": {"items": [
        {"hid": "One", "operation": "unfollow", "values": {}},
        {"hid": "Two", "operation": "unfollow", "values": {}},
    ]}})
    assert preview.status_code == 200
    assert [item["status"] for item in preview.json()["plan"]] == ["will_unfollow", "already_absent_skip"]
    queued = api.post("/api/tools/comick.library_mass_management/run", json={
        "preview_id": preview.json()["preview_id"], "approved": True})
    assert queued.status_code == 202
    assert queued.json()["job"]["tool_id"] == "comick.library_mass_management"


def test_scan_completeness_tool_runs_read_only_from_saved_preview():
    api, db = make_client()
    series = api.post("/api/catalog", json={"title": "Title", "content_kind": "manga"}).json()
    chapter = api.post("/api/chapters", json={"series_id": series["id"], "number": "1"}).json()
    api.post("/api/scan/manifests", json={"chapter_id": chapter["id"], "provider": "authorized-export",
        "expected_page_count": 2, "pages": [{"number": 1}]})
    preview = api.post("/api/tools/catalog.scan_completeness/preview", json={"inputs": {"series_id": series["id"]}})
    assert preview.status_code == 200 and preview.json()["total"] == 1
    result = api.post("/api/tools/catalog.scan_completeness/run", json={"preview_id": preview.json()["preview_id"]})
    assert result.status_code == 200 and result.json()["status"] == "completed"
    assert db["tool_run_history"].count_documents({"tool_id": "catalog.scan_completeness"}) == 1
    assert db.chapters.count_documents({"series_id": series["id"]}) == 1
