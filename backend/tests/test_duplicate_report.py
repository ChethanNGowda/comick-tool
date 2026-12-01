from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import router
from app.core.config import Settings
from app.database.catalog import ensure_catalog_indexes
from app.database.sqlite import SQLiteDatabase


def test_duplicate_report_groups_exact_episode_titles_without_mutating_records():
    database = SQLiteDatabase(":memory:")
    database.connect()
    ensure_catalog_indexes(database)
    app = FastAPI()
    app.state.database = database
    app.state.settings = Settings()
    app.include_router(router, prefix="/api")
    client = TestClient(app)
    series = client.post("/api/catalog", json={"title": "Example", "content_kind": "anime"}).json()
    first = client.post("/api/episodes", json={"series_id": series["id"], "season_number": 1,
                                "episode_number": "1", "title": "The Beginning"}).json()
    second = client.post("/api/episodes", json={"series_id": series["id"], "season_number": 1,
                                 "episode_number": "2", "title": "the beginning!"}).json()

    response = client.get("/api/duplicates")
    assert response.status_code == 200
    report = response.json()
    assert report["total"] == 1
    assert report["scan_complete"] is True
    group = report["items"][0]
    assert group["record_type"] == "episodes"
    assert {item["id"] for item in group["items"]} == {first["id"], second["id"]}
    assert database.episodes.count_documents({"archived": {"$ne": True}}) == 2


def test_duplicate_report_ignores_empty_titles_and_archived_records():
    database = SQLiteDatabase(":memory:")
    database.connect()
    ensure_catalog_indexes(database)
    app = FastAPI()
    app.state.database = database
    app.state.settings = Settings()
    app.include_router(router, prefix="/api")
    client = TestClient(app)
    series = client.post("/api/catalog", json={"title": "Example", "content_kind": "anime"}).json()
    one = client.post("/api/episodes", json={"series_id": series["id"], "season_number": 1,
                              "episode_number": "1", "title": "A title"}).json()
    client.post("/api/episodes", json={"series_id": series["id"], "season_number": 1,
                              "episode_number": "2"})
    client.delete(f"/api/episodes/{one['id']}")
    assert client.get("/api/duplicates").json()["total"] == 0
