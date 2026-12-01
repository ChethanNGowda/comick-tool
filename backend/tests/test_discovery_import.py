from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.api.discovery_routes as discovery
from app.api.routes import router
from app.connectors.comick.client import CONNECTION_ID, ComicKAPIError
from app.core.config import Settings
from app.database.catalog import ensure_catalog_indexes
from app.database.sqlite import SQLiteDatabase


def make_api(scopes=("library:read",)):
    db = SQLiteDatabase(":memory:")
    db.connect(); ensure_catalog_indexes(db)
    db["comick_connections"].insert_one({"_id": CONNECTION_ID, "granted_scopes": list(scopes), "status": "connected"})
    app = FastAPI(); app.state.database = db; app.state.settings = Settings(comick_client_id="registered-client")
    app.include_router(router, prefix="/api")
    return TestClient(app), db


class Provider:
    def __init__(self, result=None, error=None): self.result, self.error = result, error
    def title(self, hid):
        if self.error: raise self.error
        return self.result


def test_comick_import_persists_canonical_record_external_hid_aliases_and_observation(monkeypatch):
    api, db = make_api()
    source = {"data": {"hid": "StableHID", "title": "Original Work", "original_title": "原作",
        "titles": [{"title": "Original Work", "lang": "en", "is_default": True},
                   {"title": "作品", "lang": "ja", "is_default": False}],
        "description": "A provider synopsis", "cover_url": "https://images.example/cover.jpg",
        "year": 2023, "genres": [{"name": "Drama"}], "url": "https://comick.dev/anime/original-work"}}
    monkeypatch.setattr(discovery, "provider_adapter", lambda *args: Provider(source))
    response = api.post("/api/discovery/comick/StableHID/import", json={"media_type": "anime"})
    assert response.status_code == 201
    created = response.json()["item"]
    assert created["title"] == "Original Work"
    assert created["content_kind"] == "anime"
    assert db.aliases.find_one({"record_id": created["id"], "title": "作品"})
    assert db.external_ids.find_one({"record_id": created["id"], "provider": "comick", "external_id": "StableHID"})
    observation = db.metadata_sources.find_one({"record_id": created["id"]})
    assert observation["provider"] == "comick"
    assert observation["provider_record_id"] == "StableHID"
    assert observation["values"] == source["data"]
    duplicate = api.post("/api/discovery/comick/StableHID/import", json={"media_type": "anime"})
    assert duplicate.status_code == 409
    assert db.series.count_documents({}) == 1
    assert db.metadata_sources.count_documents({}) == 1


def test_comick_import_requires_read_scope_and_preserves_no_record_on_provider_failure(monkeypatch):
    api, db = make_api(scopes=())
    denied = api.post("/api/discovery/comick/StableHID/import", json={"media_type": "manga"})
    assert denied.status_code == 403
    assert db.series.count_documents({}) == 0

    api, db = make_api()
    monkeypatch.setattr(discovery, "provider_adapter", lambda *args: Provider(error=ComicKAPIError(429, "rate limit")))
    limited = api.post("/api/discovery/comick/StableHID/import", json={"media_type": "manga"})
    assert limited.status_code == 429
    assert db.series.count_documents({}) == 0
    assert db.metadata_sources.count_documents({}) == 0
