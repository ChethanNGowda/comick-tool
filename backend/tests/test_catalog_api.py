from app.database.sqlite import SQLiteDatabase
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import router
from app.core.config import Settings
from app.database.catalog import ensure_catalog_indexes


class LocalDatabase:
    def __init__(self):
        self.database = SQLiteDatabase(":memory:")
        self.database.connect()
        ensure_catalog_indexes(self.database)
    def health(self): return True


def client():
    app = FastAPI()
    app.state.database = LocalDatabase().database
    app.state.settings = Settings()
    app.include_router(router, prefix="/api")
    return TestClient(app), app.state.database


def test_series_episode_season_crud_relationships_and_history():
    api, db = client()
    created = api.post("/api/catalog", json={"title":"Example", "original_title":"原題", "content_kind":"anime",
                       "external_ids":[{"provider":"anilist", "external_id":"42"}], "verified_fields":["title"]})
    assert created.status_code == 201
    series_id = created.json()["id"]
    season = api.post("/api/seasons", json={"series_id":series_id, "season_number":1, "title":"Season 1"})
    assert season.status_code == 201
    season_id = season.json()["id"]
    episode = api.post("/api/episodes", json={"series_id":series_id, "season_id":season_id, "season_number":1,
                        "episode_number":"1", "title":"Pilot", "runtime_minutes":23,
                        "external_ids":[{"provider":"imdb", "external_id":"tt123"}],
                        "verified_fields":["title"]})
    assert episode.status_code == 201
    assert api.get(f"/api/catalog/{series_id}").json()["external_ids"] == [{"provider":"anilist", "external_id":"42"}]
    assert api.get("/api/episodes", params={"series_id":series_id}).json()["total"] == 1
    assert api.patch(f"/api/episodes/{episode.json()['id']}", json={"title":"Changed"}).status_code == 409
    corrected = api.patch(f"/api/episodes/{episode.json()['id']}", json={"title":"Owner correction", "correct_verified_fields":["title"]})
    assert corrected.status_code == 200 and corrected.json()["title"] == "Owner correction"
    assert api.delete(f"/api/episodes/{episode.json()['id']}").json()["archived"] is True
    assert api.get(f"/api/catalog/{series_id}/history").json()["total"] >= 1
    assert db.external_ids.find_one({"provider":"imdb", "external_id":"tt123"})["record_id"] == episode.json()["id"]


def test_external_id_duplicate_protection_and_source_provenance():
    api, _ = client()
    first = api.post("/api/catalog", json={"title":"A", "content_kind":"manga", "aliases":[{"title":"Alias Name", "language":"en"}], "external_ids":[{"provider":"mal", "external_id":"8"}]})
    second = api.post("/api/catalog", json={"title":"B", "content_kind":"anime", "external_ids":[{"provider":"mal", "external_id":"8"}]})
    assert first.status_code == 201 and second.status_code == 409
    sid = first.json()["id"]
    assert api.get("/api/catalog", params={"q":"Alias Name"}).json()["total"] == 1
    assert api.get("/api/catalog", params={"q":"8"}).json()["total"] == 1
    observation = api.post(f"/api/catalog/{sid}/metadata", json={"provider":"MAL", "provider_record_id":"8", "values":{"title":"A"}})
    assert observation.status_code == 201
    compare = api.get(f"/api/catalog/{sid}/compare").json()
    assert compare["fields"]["title"]["sources"][0]["value"] == "A"
    assert api.get(f"/api/sources/MAL/records/8").json()["observations"]
    duplicate_title = api.post("/api/catalog", json={"title":"A", "content_kind":"manga"})
    assert duplicate_title.status_code == 409


def test_chapter_duplicate_and_invalid_parent_rejected():
    api, _ = client()
    bad = api.post("/api/chapters", json={"series_id":"missing", "number":"1"})
    assert bad.status_code == 404
    series = api.post("/api/catalog", json={"title":"Manga", "content_kind":"manga"}).json()
    payload = {"series_id":series["id"], "number":"0.5", "page_count":20}
    assert api.post("/api/chapters", json=payload).status_code == 201
    assert api.post("/api/chapters", json=payload).status_code == 409


def test_imdb_reconciliation_uses_catalog_records_and_preserves_manual_values():
    api, db = client()
    api.app.state.settings = Settings(imdb_bulk_enabled=True, imdb_bulk_individual_personal_use_confirmed=True, imdb_catalog_private=True, imdb_catalog_single_owner=True)
    series = api.post("/api/catalog", json={"title":"Verified show", "original_title":"Verified show", "content_kind":"anime",
        "external_ids":[{"provider":"mal", "external_id":"77"}]}).json()
    episode = api.post("/api/episodes", json={"series_id":series["id"], "season_number":1, "episode_number":"1",
        "title":"Owner title", "runtime_minutes":24, "external_ids":[{"provider":"imdb", "external_id":"tt123"}],
        "verified_fields":["title", "runtime_minutes"]}).json()
    db.source_status.insert_one({"source_id":"imdb", "mode":"bulk", "status":"success", "coverage_status":"complete", "pagination_status":"complete"})
    db.imdb_source_records.insert_one({"record_type":"episode", "tconst":"tt123", "parent_tconst":"tt900",
        "parent_title":"Verified show", "parent_original_title":"Verified show", "parent_alternate_titles":[],
        "source_title":"Different source title", "original_title":"Different source title", "alternate_titles":[],
        "source_runtime_minutes":23, "release_year":2024, "genres":["Animation"], "season_number":1, "episode_number":1,
        "provenance":{"provider":"IMDb", "provider_id":"tt123", "observed_at":"2026-12-01T00:00:00+00:00"},
        "observed_at":"2026-12-01T00:00:00+00:00"})
    result = api.get("/api/reconciliation/imdb/tt123/preview").json()
    assert result["matched"] is True
    assert {issue["kind"] for issue in result["issues"]} == {"different_episode_title", "runtime_conflict"}
    assert result["proposal"]["proposed_values"] == {}
    assert result["proposal"]["manual_verified_values_preserved"] is True
    assert db.episodes.find_one({"_id":episode["id"]})["title"] == "Owner title"
