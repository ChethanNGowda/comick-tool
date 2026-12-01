from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import router
from app.core.config import Settings
from app.database.catalog import ensure_catalog_indexes
from app.database.sqlite import SQLiteDatabase


def client():
    db = SQLiteDatabase(":memory:")
    db.connect()
    ensure_catalog_indexes(db)
    app = FastAPI()
    app.state.database = db
    app.state.settings = Settings()
    app.include_router(router, prefix="/api")
    return TestClient(app), db


def test_scan_manifest_comparison_distinguishes_possible_difference_from_missing_scans():
    api, db = client()
    series = api.post("/api/catalog", json={"title": "Series", "content_kind": "manga"}).json()
    chapter = api.post("/api/chapters", json={"series_id": series["id"], "number": "45"}).json()
    first = {"chapter_id": chapter["id"], "provider": "source-a", "edition": "standard", "language": "en",
             "expected_page_count": 3, "pages": [{"number": 1, "sha256": "0" * 64}, {"number": 2}, {"number": 3, "available": False}],
             "source_check_complete": True}
    assert api.post("/api/scan/manifests", json=first).status_code == 201
    second = {**first, "provider": "source-b", "expected_page_count": 5,
              "pages": [{"number": number, "sha256": f"{number:064x}"} for number in range(1, 6)]}
    assert api.post("/api/scan/manifests", json=second).status_code == 201
    report = api.get("/api/scan/completeness", params={"series_id": series["id"]}).json()
    item = report["items"][0]
    assert item["status"] == "possible_discrepancy"
    assert item["comparisons"][0]["possible_page_count_difference"] == 2
    assert item["comparisons"][0]["pages_with_different_hashes"] == [1]
    by_provider = {manifest["provider"]: manifest for manifest in item["manifests"]}
    assert by_provider["source-a"]["reported_unavailable_pages"] == [3]
    assert "do not confirm missing scans" in item["comparisons"][0]["note"]
    assert db.scan_manifests.count_documents({"chapter_id": chapter["id"]}) == 2


def test_scan_manifest_rejects_invalid_duplicate_pages_and_unknown_chapters():
    api, _ = client()
    assert api.post("/api/scan/manifests", json={"chapter_id": "missing", "provider": "source"}).status_code == 404
    series = api.post("/api/catalog", json={"title": "Series", "content_kind": "manga"}).json()
    chapter = api.post("/api/chapters", json={"series_id": series["id"], "number": "1"}).json()
    response = api.post("/api/scan/manifests", json={"chapter_id": chapter["id"], "provider": "source",
        "expected_page_count": 2, "pages": [{"number": 1}, {"number": 1}]})
    assert response.status_code == 422


def test_incomplete_source_manifest_is_unknown_for_coverage():
    api, _ = client()
    series = api.post("/api/catalog", json={"title": "Series", "content_kind": "manga"}).json()
    chapter = api.post("/api/chapters", json={"series_id": series["id"], "number": "1"}).json()
    response = api.post("/api/scan/manifests", json={"chapter_id": chapter["id"], "provider": "source",
        "expected_page_count": 4, "pages": [{"number": 1}], "source_check_complete": False})
    assert response.status_code == 201
    report = api.get("/api/scan/completeness").json()
    assert report["items"][0]["manifests"][0]["status"] == "incomplete_source_check"
    assert report["items"][0]["manifests"][0]["missing_page_numbers"] == []
    assert report["items"][0]["manifests"][0]["unconfirmed_page_number_gaps"] == [2, 3, 4]
