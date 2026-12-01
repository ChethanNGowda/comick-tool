from app.database.sqlite import SQLiteDatabase
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import router
from app.core.config import Settings
from app.database.catalog import ensure_catalog_indexes


def make_client(*, enabled=True):
    app = FastAPI()
    database = SQLiteDatabase(":memory:")
    database.connect()
    ensure_catalog_indexes(database)
    class LocalDatabase:
        def __init__(self): self.database = database
        def health(self): return True
    app.state.database = LocalDatabase().database
    app.state.settings = Settings(imdb_bulk_enabled=enabled, imdb_bulk_individual_personal_use_confirmed=enabled)
    app.include_router(router, prefix="/api")
    return TestClient(app)


def test_imdb_import_job_queue_deduplicates_and_can_be_cancelled():
    client = make_client()
    body = {"run_at": "2099-01-01T00:00:00Z"}
    first = client.post("/api/jobs/imdb-bulk-import", json=body)
    assert first.status_code == 202
    duplicate = client.post("/api/jobs/imdb-bulk-import", json=body)
    assert duplicate.status_code == 202
    assert first.json()["id"] == duplicate.json()["id"]
    assert client.get("/api/jobs").json()["counts"]["pending"] == 1
    assert client.post(f"/api/jobs/{first.json()['id']}/cancel").json()["state"] == "cancelled"
    later = client.post("/api/jobs/imdb-bulk-import", json={})
    assert later.status_code == 202 and later.json()["id"] != first.json()["id"]


def test_imdb_import_job_obeys_license_gate_and_timezone_validation():
    client = make_client(enabled=False)
    assert client.post("/api/jobs/imdb-bulk-import", json={}).status_code == 403
    enabled = make_client()
    naive = enabled.post("/api/jobs/imdb-bulk-import", json={"run_at": "2099-01-01T00:00:00"})
    assert naive.status_code == 422
