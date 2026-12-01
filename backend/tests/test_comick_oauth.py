from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import router
from app.core.config import Settings
from app.database.catalog import ensure_catalog_indexes
from app.database.sqlite import SQLiteDatabase
import app.api.comick_routes as routes
import app.connectors.comick.client as comick_client


def api_client(settings=None):
    db = SQLiteDatabase(":memory:")
    db.connect()
    ensure_catalog_indexes(db)
    app = FastAPI()
    app.state.database = db
    app.state.settings = settings or Settings(comick_client_id="test-client")
    app.include_router(router, prefix="/api")
    return TestClient(app, follow_redirects=False), db


def test_authorization_code_uses_registered_callback_pkce_and_requested_scopes(monkeypatch):
    monkeypatch.setattr(comick_client.secure_store, "protect", lambda value: value)
    monkeypatch.setattr(comick_client.secure_store, "unprotect", lambda value: value)
    api, db = api_client(Settings(comick_client_id="registered-client"))
    response = api.post("/api/comick/oauth/start", json={"request_library_write": True})
    assert response.status_code == 200
    authorization = urlparse(response.json()["authorization_url"])
    parameters = parse_qs(authorization.query)
    assert authorization.netloc == "comick.dev"
    assert parameters["client_id"] == ["registered-client"]
    assert parameters["redirect_uri"] == ["http://127.0.0.1:8000/api/comick/oauth/callback"]
    assert parameters["code_challenge_method"] == ["S256"]
    assert set(parameters["scope"][0].split()) == {"library:read", "library:write", "offline_access"}
    assert len(db.comick_oauth_attempts.find({})) == 1
    assert "code_verifier" not in response.json()["authorization_url"]


def test_callback_validates_one_time_state_exchanges_code_and_hides_tokens(monkeypatch):
    monkeypatch.setattr(comick_client.secure_store, "protect", lambda value: value)
    monkeypatch.setattr(comick_client.secure_store, "unprotect", lambda value: value)
    monkeypatch.setattr(routes, "exchange_code", lambda settings, code, verifier: {
        "access_token": "ACCESS-SECRET", "refresh_token": "REFRESH-SECRET", "expires_in": 900,
        "scope": "library:read offline_access"})
    monkeypatch.setattr(comick_client.ComicKClient, "profile", lambda self: {
        "id": "public-id", "username": "reader", "avatar_url": None})
    api, db = api_client()
    start = api.post("/api/comick/oauth/start", json={}).json()
    values = parse_qs(urlparse(start["authorization_url"]).query)
    state = values["state"][0]
    response = api.get("/api/comick/oauth/callback", params={"state": state, "code": "one-time-code"})
    assert response.status_code == 303
    assert response.headers["location"].endswith("?connected=1")
    stored = db.comick_connections.find_one({"_id": "local-owner"})
    assert stored["profile"]["username"] == "reader"
    assert "ACCESS-SECRET" not in str(stored)
    assert "REFRESH-SECRET" not in str(stored)
    assert api.get("/api/comick/status").json()["granted_scopes"] == ["library:read", "offline_access"]
    replay = api.get("/api/comick/oauth/callback", params={"state": state, "code": "one-time-code"})
    assert replay.headers["location"].endswith("?error=invalid_state")


def test_callback_rejects_unknown_state_without_exchange(monkeypatch):
    called = False
    def exchange(*args):
        nonlocal called
        called = True
        raise AssertionError("must not exchange an unbound callback")
    monkeypatch.setattr(routes, "exchange_code", exchange)
    api, _ = api_client()
    response = api.get("/api/comick/oauth/callback", params={"state": "forged", "code": "code"})
    assert response.headers["location"].endswith("?error=invalid_state")
    assert not called


def test_write_permission_and_explicit_approval_are_enforced(monkeypatch):
    monkeypatch.setattr(comick_client.secure_store, "protect", lambda value: value)
    monkeypatch.setattr(comick_client.secure_store, "unprotect", lambda value: value)
    api, db = api_client()
    record = comick_client.install_tokens(db, {"access_token": "token", "expires_in": 900,
        "scope": "library:read"}, ["library:read"])
    record["expires_at"] = datetime.now(UTC) + timedelta(minutes=10)
    db.comick_connections.replace_one({"_id": "local-owner"}, record)
    no_scope = api.patch("/api/comick/library/abc123", json={"confirmed": True, "rating": 8})
    assert no_scope.status_code == 403
    record["granted_scopes"] = ["library:read", "library:write"]
    db.comick_connections.replace_one({"_id": "local-owner"}, record)
    no_approval = api.patch("/api/comick/library/abc123", json={"confirmed": False, "rating": 8})
    assert no_approval.status_code == 422


def test_progress_schema_preserves_fractional_and_non_numeric_labels():
    value = routes.ProgressValue.model_validate({"number": "12.5", "volume": "0"})
    assert value.model_dump() == {"number": "12.5", "volume": "0", "hid": None}
    assert routes.ProgressValue.model_validate({"hid": "aB7_k-2"}).hid == "aB7_k-2"
    try:
        routes.ProgressValue.model_validate({"number": "2", "hid": "also"})
        assert False, "number and HID are mutually exclusive"
    except ValueError:
        pass
