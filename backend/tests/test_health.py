from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import router
from app.core.config import Settings


class HealthyService:
    class Database:
        class EmptyCursor:
            def sort(self, *args): return self
            def skip(self, *args): return self
            def limit(self, *args): return self
            def __iter__(self): return iter([])
        def __getitem__(self, name):
            return self
        def find_one(self, query):
            return None
        def find(self, query): return self.EmptyCursor()
        def count_documents(self, query): return 0

    database = Database()

    def health(self) -> bool:
        return True


class UnhealthyService:
    def health(self) -> bool:
        return False
    database = None


def make_client(mongo):
    app = FastAPI()
    app.state.database = mongo.database if getattr(mongo, "database", None) is not None else mongo
    if not hasattr(app.state.database, "health"):
        app.state.database.health = mongo.health
    app.state.settings = Settings(comick_client_id="")
    app.include_router(router, prefix="/api")
    return TestClient(app)


def test_api_health_reports_ready_services():
    response = make_client(HealthyService()).get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "services": {"database": "sqlite", "job_queue": "sqlite"}}


def test_api_health_reports_degraded_services():
    response = make_client(UnhealthyService()).get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "degraded", "services": {"database": "unavailable", "job_queue": "sqlite"}}


def test_phase_one_routes_exist():
    client = make_client(HealthyService())
    sources = client.get("/api/sources").json()
    assert [source["provider"] for source in sources] == ["IMDb", "MangaDex", "ComicK"]
    assert sources[1]["status"] == "available_not_checked"
    assert "catalog.chapters" in sources[1]["capabilities"]
    assert sources[2]["status"] == "not_configured"
    assert client.get("/api/catalog").json()["items"] == []


def test_imdb_source_monitor_and_search_report_disabled_not_missing():
    client = make_client(HealthyService())
    status = client.get("/api/sources/imdb").json()
    assert status["status"] == "disabled"
    assert status["bulk_enabled"] is False and status["graphql_enabled"] is False
    response = client.get("/api/search", params={"q":"tt123"})
    assert response.status_code == 200
    assert response.json()["sources_not_checked"] == ["imdb"]
    assert response.json()["results"] == []


def test_bulk_search_reports_partial_import_as_not_checked():
    class Cursor:
        def sort(self, *args): return self
        def limit(self, *args): return self
        def __iter__(self): return iter([])
    class Collection:
        def __init__(self):
            self.status = {"source_id":"imdb", "mode":"bulk", "status":"failed", "coverage_status":"partial"}
        def find_one(self, query): return self.status
        def find(self, query): return Cursor()
    class Database:
        status_collection = Collection()
        class Records:
            document = None
            def find_one(self, query, **kwargs):
                return self.document if self.document and query.get("tconst") == self.document["tconst"] else None
            def find(self, query): return Cursor()
        records = Records()
        def __getitem__(self, key): return self.status_collection if key == "source_status" else self.records
    class PartialImportService(HealthyService):
        database = Database()
    client = make_client(PartialImportService())
    client.app.state.settings = Settings(imdb_bulk_enabled=True,
        imdb_bulk_individual_personal_use_confirmed=True)
    response = client.get("/api/search", params={"q":"Episode"}).json()
    assert response["sources_not_checked"] == ["imdb_bulk"]
    assert "complete coverage" in response["errors"][0]["detail"]
    incomplete = client.get("/api/reconciliation/imdb/tt123/preview").json()
    assert incomplete["source_check_complete"] is False
    assert incomplete["issues"][0]["kind"] == "source_check_incomplete"
    assert incomplete["persisted"] is False
    client.app.state.database.status_collection.status.update(
        {"status":"success", "coverage_status":"complete", "pagination_status":"complete"})
    complete = client.get("/api/reconciliation/imdb/tt123/preview").json()
    assert complete["issues"][0]["kind"] == "imdb_observation_not_found"
    compared = client.get("/api/reconciliation/imdb/tt123/preview").json()
    assert compared["matched"] is False
    assert compared["issues"][0]["kind"] == "imdb_observation_not_found"
