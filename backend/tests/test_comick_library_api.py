from datetime import UTC, datetime, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.api.comick_routes as routes
import app.connectors.comick.client as connector
from app.api.routes import router
from app.core.config import Settings
from app.database.catalog import ensure_catalog_indexes, create_record
from app.database.sqlite import SQLiteDatabase


def make_api(monkeypatch, scopes=("library:read", "library:write")):
    monkeypatch.setattr(connector.secure_store, "protect", lambda data: data)
    monkeypatch.setattr(connector.secure_store, "unprotect", lambda data: data)
    db = SQLiteDatabase(":memory:")
    db.connect(); ensure_catalog_indexes(db); connector.ensure_comick_indexes(db)
    app = FastAPI(); app.state.database = db; app.state.settings = Settings(comick_client_id="test-client")
    app.include_router(router, prefix="/api")
    token = connector.install_tokens(db, {"access_token": "hidden-token", "refresh_token": "hidden-refresh",
        "expires_in": 900, "scope": " ".join(scopes)}, list(scopes))
    token["expires_at"] = datetime.now(UTC) + timedelta(minutes=10)
    token["profile"] = {"id": "public-id", "username": "owner"}
    db.comick_connections.replace_one({"_id": connector.CONNECTION_ID}, token)
    return TestClient(app), db


def test_library_reads_search_and_title_lookup_use_documented_client(monkeypatch):
    api, _ = make_api(monkeypatch)
    monkeypatch.setattr(connector.ComicKClient, "library", lambda self, **kwargs:
        {"items": [{"hid": "AnimeHid", "media_type": "anime"}], "complete": True, "pages": 1})
    monkeypatch.setattr(connector.ComicKClient, "search_titles", lambda self, q, media_type, limit:
        [{"hid": "TitleHid", "title": q, "media_type": media_type}])
    monkeypatch.setattr(connector.ComicKClient, "title", lambda self, hid: {"data": {"hid": hid, "title": "Title"}})
    assert api.get("/api/comick/library?media_type=anime").json()["items"][0]["hid"] == "AnimeHid"
    assert api.get("/api/comick/search", params={"q": "Example", "media_type": "manga"}).json()[0]["hid"] == "TitleHid"
    assert api.get("/api/comick/titles/TitleHid").json()["data"]["hid"] == "TitleHid"
    assert api.get("/api/comick/titles/invalid.id").status_code == 422


def test_universal_search_combines_local_and_documented_comick_catalog_results(monkeypatch):
    api, db = make_api(monkeypatch, scopes=("library:read",))
    monkeypatch.setattr(connector.ComicKClient, "search_titles", lambda self, q, media_type, limit: [{
        "hid": "Stable-HID", "title": q, "media_type": media_type,
        "titles": [{"title": "Example", "lang": "en", "is_default": True}],
        "description": "Provider description", "cover_url": "https://images.example/cover.jpg",
        "year": 2024, "url": "https://comick.dev/manga/example",
    }])
    response = api.get("/api/search", params={"q": "Example", "source": "all", "media_type": "manga"})
    assert response.status_code == 200
    payload = response.json()
    assert "comick" in payload["sources_checked"]
    assert payload["sources_not_checked"] == ["imdb"]
    result = next(item for item in payload["results"] if item["source"] == "comick_catalog")
    assert result["provider_record_id"] == "Stable-HID"
    assert result["source_title"] == "Example"
    assert result["cover_image"] == "https://images.example/cover.jpg"
    assert result["provenance"]["provider"] == "ComicK"
    assert db["source_status"].find_one({"source_id": "comick", "mode": "catalog_search"})["status"] == "success"


def test_universal_search_reports_comick_permission_and_rate_limit_as_unchecked(monkeypatch):
    api, db = make_api(monkeypatch, scopes=("library:read",))
    db["comick_connections"].update_one({"_id": connector.CONNECTION_ID}, {"$set": {"granted_scopes": []}})
    no_scope = api.get("/api/search", params={"q": "Example", "source": "comick"})
    assert no_scope.json()["sources_checked"] == []
    assert no_scope.json()["sources_not_checked"] == ["comick"]
    db["comick_connections"].update_one({"_id": connector.CONNECTION_ID},
        {"$set": {"granted_scopes": ["library:read"]}})
    def limited(*args, **kwargs): raise connector.ComicKAPIError(429, "rate limit")
    monkeypatch.setattr(connector.ComicKClient, "search_titles", limited)
    limited_response = api.get("/api/search", params={"q": "Example", "source": "comick"})
    assert limited_response.status_code == 200
    assert limited_response.json()["sources_checked"] == []
    assert limited_response.json()["sources_not_checked"] == ["comick"]
    assert limited_response.json()["errors"][0]["source"] == "comick"


def test_remote_library_writes_require_scope_confirmation_and_record_confirmed_result(monkeypatch):
    api, db = make_api(monkeypatch)
    calls = []
    monkeypatch.setattr(connector.ComicKClient, "write_library", lambda self, hid, payload, add:
        (calls.append((hid, payload, add)) or {"data": {"hid": hid, **payload}}))
    response = api.put("/api/comick/library/Stable_HID", json={"confirmed": True, "status": 1})
    assert response.status_code == 200 and response.json()["data"]["hid"] == "Stable_HID"
    assert calls == [("Stable_HID", {"status": 1}, True)]
    update = api.patch("/api/comick/library/Stable_HID", json={"confirmed": True,
        "progress": {"number": "12.5", "volume": "4"}, "rating": 8})
    assert update.status_code == 200
    assert calls[-1][1] == {"progress": {"number": "12.5", "volume": "4"}, "rating": 8}
    assert api.patch("/api/comick/library/Stable_HID", json={"confirmed": True, "status": None}).status_code == 422
    audit = api.get("/api/comick/operations").json()["items"]
    assert len(audit) == 2
    assert all(item["status"] == "confirmed_by_comick" for item in audit)
    assert "hidden-token" not in str(audit)


def test_add_requires_status_and_library_changes_do_not_accept_unconfirmed_request(monkeypatch):
    api, _ = make_api(monkeypatch)
    missing_status = api.put("/api/comick/library/StableHID", json={"confirmed": True, "rating": 8})
    assert missing_status.status_code == 422
    missing_approval = api.patch("/api/comick/library/StableHID", json={"confirmed": False, "rating": 8})
    assert missing_approval.status_code == 422


def test_read_only_grant_cannot_write(monkeypatch):
    api, _ = make_api(monkeypatch, scopes=("library:read",))
    response = api.patch("/api/comick/library/StableHID", json={"confirmed": True, "rating": 8})
    assert response.status_code == 403


def test_sync_preview_matches_only_by_hid_and_never_mutates_local_records(monkeypatch):
    api, db = make_api(monkeypatch, scopes=("library:read",))
    local = create_record(db, "series", {"title": "Local Title", "content_kind": "manga"})
    api.post("/api/comick/links", json={"local_series_id": local["id"], "hid": "KnownHID"})
    monkeypatch.setattr(connector.ComicKClient, "library", lambda self, **kwargs: {"items": [
        {"hid": "KnownHID", "title": "Different remote title"}, {"hid": "RemoteOnly", "title": "Remote"}],
        "complete": True, "pages": 1})
    response = api.get("/api/comick/sync/preview")
    assert response.status_code == 200
    data = response.json()
    assert data["counts"] == {"matched": 1, "remote_unlinked": 1, "linked_not_followed_remotely": 0}
    assert data["matched"][0]["local"]["title"] == "Local Title"
    assert db.series.find_one({"_id": local["id"]})["title"] == "Local Title"


def test_disconnect_revokes_both_credentials_then_erases_local_tokens(monkeypatch):
    api, db = make_api(monkeypatch)
    calls = []
    monkeypatch.setattr(routes, "revoke", lambda settings, token, token_type: calls.append((token, token_type)))
    response = api.post("/api/comick/disconnect")
    assert response.status_code == 200 and response.json()["revocation"] == "complete"
    assert set(calls) == {("hidden-token", "access_token"), ("hidden-refresh", "refresh_token")}
    assert db.comick_connections.find_one({"_id": connector.CONNECTION_ID}) is None
    assert api.get("/api/comick/operations").json()["items"][0]["action"] == "disconnect"
