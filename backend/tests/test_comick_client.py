from datetime import UTC, datetime, timedelta

import httpx
import pytest

import app.connectors.comick.client as connector
from app.core.config import Settings
from app.database.sqlite import SQLiteDatabase


def database_with_token(monkeypatch, *, expired=False):
    monkeypatch.setattr(connector.secure_store, "protect", lambda data: data)
    monkeypatch.setattr(connector.secure_store, "unprotect", lambda data: data)
    monkeypatch.setattr(connector, "MIN_REQUEST_INTERVAL_SECONDS", 0)
    db = SQLiteDatabase(":memory:")
    db.connect()
    connector.ensure_comick_indexes(db)
    record = connector.install_tokens(db, {"access_token": "access-old", "refresh_token": "refresh-old",
        "expires_in": 900, "scope": "library:read library:write offline_access"},
        ["library:read", "library:write", "offline_access"])
    record["expires_at"] = datetime.now(UTC) - timedelta(seconds=1) if expired else datetime.now(UTC) + timedelta(minutes=10)
    db.comick_connections.replace_one({"_id": connector.CONNECTION_ID}, record)
    return db, Settings(comick_client_id="test-client")


class FakeResponse:
    def __init__(self, status_code, body, headers=None):
        self.status_code, self.body, self.headers = status_code, body, headers or {}
    def json(self): return self.body


class FakeHTTPClient:
    def __init__(self, *, request_fn=None, post_fn=None, **kwargs):
        self.request_fn, self.post_fn = request_fn, post_fn
    def __enter__(self): return self
    def __exit__(self, *_): return False
    def request(self, *args, **kwargs): return self.request_fn(*args, **kwargs)
    def post(self, *args, **kwargs): return self.post_fn(*args, **kwargs)


def test_library_uses_opaque_cursor_and_bounded_pages(monkeypatch):
    db, settings = database_with_token(monkeypatch)
    calls = []
    responses = [FakeResponse(200, {"data": [{"hid": "Abc", "title": "First"}], "next_cursor": "opaque*/cursor"}),
                 FakeResponse(200, {"data": [{"hid": "Def", "title": "Second"}], "next_cursor": None})]
    monkeypatch.setattr(connector.httpx, "Client", lambda **kw: FakeHTTPClient(
        request_fn=lambda method, url, **options: (calls.append((method, url, options)) or responses.pop(0))))
    result = connector.ComicKClient(settings, db).library(media_type="anime", limit=100)
    assert [row["hid"] for row in result["items"]] == ["Abc", "Def"]
    assert result["complete"] is True and result["pages"] == 2
    assert calls[0][2]["params"] == {"limit": 100, "media_type": "anime"}
    assert calls[1][2]["params"]["cursor"] == "opaque*/cursor"
    assert calls[0][1].startswith("https://api.comick.dev/integrations/v1/me/library")
    assert "Cookie" not in calls[0][2]["headers"]


def test_search_titles_uses_documented_path_and_hid_is_encoded(monkeypatch):
    db, settings = database_with_token(monkeypatch)
    calls = []
    monkeypatch.setattr(connector.httpx, "Client", lambda **kw: FakeHTTPClient(
        request_fn=lambda method, url, **options: (calls.append((method, url, options)) or FakeResponse(200, {"data": [{"hid": "X_1", "title": "Example"}]}))))
    api = connector.ComicKClient(settings, db)
    assert api.search_titles("Example", "manga")[0]["hid"] == "X_1"
    assert calls[0][1].endswith("/titles")
    assert calls[0][2]["params"] == {"q": "Example", "media_type": "manga", "limit": 20}
    api.title("A/B")
    assert calls[1][1].endswith("/titles/A%2FB")


def test_public_oauth_code_exchange_uses_exact_redirect_and_verifier(monkeypatch):
    settings = Settings(_env_file=None, comick_client_id="registered-id")
    calls = []
    monkeypatch.setattr(connector.httpx, "Client", lambda **kw: FakeHTTPClient(post_fn=lambda url, **options:
        (calls.append((url, options)) or FakeResponse(200, {"access_token": "opaque", "expires_in": 900,
            "scope": "library:read"}))))
    result = connector.exchange_code(settings, "single-use-code", "original-pkce-verifier")
    assert result["access_token"] == "opaque"
    url, options = calls[0]
    assert url == "https://comick.dev/api/auth/oauth2/token"
    assert options["data"] == {"grant_type": "authorization_code", "code": "single-use-code",
        "redirect_uri": settings.comick_redirect_uri, "code_verifier": "original-pkce-verifier",
        "resource": connector.RESOURCE, "client_id": "registered-id"}
    assert options["auth"] is None


def test_read_retries_429_using_retry_after(monkeypatch):
    db, settings = database_with_token(monkeypatch)
    calls, delays = [], []
    responses = [FakeResponse(429, {}, {"Retry-After": "3"}), FakeResponse(200, {"id": "public-id"})]
    monkeypatch.setattr(connector.httpx, "Client", lambda **kw: FakeHTTPClient(
        request_fn=lambda *args, **kwargs: (calls.append(args) or responses.pop(0))))
    monkeypatch.setattr(connector.time, "sleep", delays.append)
    assert connector.ComicKClient(settings, db).profile()["id"] == "public-id"
    assert len(calls) == 2 and delays == [3]


def test_refresh_rotates_tokens_and_never_reuses_old_token(monkeypatch):
    db, settings = database_with_token(monkeypatch, expired=True)
    post_calls = []
    monkeypatch.setattr(connector.httpx, "Client", lambda **kw: FakeHTTPClient(post_fn=lambda url, **options:
        (post_calls.append((url, options)) or FakeResponse(200, {"access_token": "access-new", "refresh_token": "refresh-new",
            "expires_in": 900, "scope": "library:read library:write offline_access"}))))
    token, record = connector.access_token(settings, db)
    assert token == "access-new"
    assert connector._token(record, "refresh_token_enc") == "refresh-new"
    assert len(post_calls) == 1
    assert post_calls[0][1]["data"]["refresh_token"] == "refresh-old"


def test_ambiguous_refresh_failure_forces_reconnect_without_replay(monkeypatch):
    db, settings = database_with_token(monkeypatch, expired=True)
    calls = []
    def fail(*args, **kwargs):
        calls.append(1)
        raise httpx.ReadTimeout("timeout")
    monkeypatch.setattr(connector.httpx, "Client", lambda **kw: FakeHTTPClient(post_fn=fail))
    with pytest.raises(connector.ComicKAPIError, match="could not be confirmed"):
        connector.access_token(settings, db)
    with pytest.raises(connector.ComicKAPIError, match="reauthorized"):
        connector.access_token(settings, db)
    assert len(calls) == 1
    stored = db.comick_connections.find_one({"_id": connector.CONNECTION_ID})
    assert stored["status"] == "reconnect_required"
    assert stored["refresh_token_enc"] is None


def test_read_401_refreshes_once_then_retries_read(monkeypatch):
    db, settings = database_with_token(monkeypatch)
    calls, refreshes = [], []
    def request_fn(method, url, **options):
        calls.append(options["headers"]["Authorization"])
        return FakeResponse(401, {}) if len(calls) == 1 else FakeResponse(200, {"id": "public-id"})
    def post_fn(url, **options):
        refreshes.append(options["data"]["refresh_token"])
        return FakeResponse(200, {"access_token": "access-new", "refresh_token": "refresh-new",
            "expires_in": 900, "scope": "library:read library:write offline_access"})
    monkeypatch.setattr(connector.httpx, "Client", lambda **kw: FakeHTTPClient(request_fn=request_fn, post_fn=post_fn))
    assert connector.ComicKClient(settings, db).profile()["id"] == "public-id"
    assert calls == ["Bearer access-old", "Bearer access-new"]
    assert refreshes == ["refresh-old"]


def test_write_timeout_is_not_retried(monkeypatch):
    db, settings = database_with_token(monkeypatch)
    attempts = []
    def request_fn(*args, **kwargs):
        attempts.append(1)
        raise httpx.ReadTimeout("ambiguous write result")
    monkeypatch.setattr(connector.httpx, "Client", lambda **kw: FakeHTTPClient(request_fn=request_fn))
    with pytest.raises(connector.ComicKAPIError, match="timed out"):
        connector.ComicKClient(settings, db).write_library("OpaqueHID", {"rating": 8}, add=False)
    assert len(attempts) == 1


def test_refresh_rate_limit_preserves_refresh_token_and_honors_retry_after(monkeypatch):
    db, settings = database_with_token(monkeypatch, expired=True)
    calls = []
    monkeypatch.setattr(connector.httpx, "Client", lambda **kw: FakeHTTPClient(post_fn=lambda *args, **kwargs:
        (calls.append(1) or FakeResponse(429, {}, {"Retry-After": "45"}))))
    with pytest.raises(connector.ComicKAPIError) as caught:
        connector.access_token(settings, db)
    assert caught.value.status_code == 429
    saved = db.comick_connections.find_one({"_id": connector.CONNECTION_ID})
    assert saved["status"] == "refresh_deferred"
    assert connector._token(saved, "refresh_token_enc") == "refresh-old"
    with pytest.raises(connector.ComicKAPIError, match="wait"):
        connector.access_token(settings, db)
    assert len(calls) == 1
