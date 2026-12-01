from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import router
from app.core.config import Settings
from app.core.security import LocalRequestSecurityMiddleware, SecurityHeadersMiddleware
from app.database.catalog import ensure_catalog_indexes
from app.database.sqlite import SQLiteDatabase


def make_client():
    app = FastAPI()
    database = SQLiteDatabase(":memory:")
    database.connect()
    ensure_catalog_indexes(database)
    app.state.database = database
    app.state.settings = Settings(_env_file=None, app_env="test")
    app.include_router(router, prefix="/api")
    app.add_middleware(LocalRequestSecurityMiddleware, api_prefix="/api")
    app.add_middleware(SecurityHeadersMiddleware)
    return TestClient(app), database


def test_dashboard_and_catalog_are_available_without_login_and_auth_api_is_gone():
    client, _ = make_client()
    assert client.get("/api/dashboard").status_code == 200
    assert client.get("/api/catalog").status_code == 200
    assert client.get("/api/auth/session").status_code == 404
    token = client.get("/api/security/csrf").json()["csrf_token"]
    assert client.post("/api/auth/login", json={}, headers={"X-CSRF-Token": token}).status_code == 404


def test_mutations_require_origin_and_double_submit_csrf_but_no_session():
    client, _ = make_client()
    denied = client.post("/api/catalog", json={"title": "No token", "content_kind": "manga"})
    assert denied.status_code == 403

    bootstrap = client.get("/api/security/csrf", headers={"Origin": "http://127.0.0.1:3000"})
    assert bootstrap.status_code == 200
    token = bootstrap.json()["csrf_token"]
    cookie = bootstrap.headers["set-cookie"].lower()
    assert "catalogdesk_csrf=" in cookie and "samesite=strict" in cookie and "httponly" not in cookie

    response = client.post("/api/catalog", json={"title": "Local manga", "content_kind": "manga"},
                           headers={"Origin": "http://127.0.0.1:3000", "X-CSRF-Token": token})
    assert response.status_code == 201, response.text
    assert client.get("/api/catalog").json()["total"] == 1

    rejected = client.post("/api/catalog", json={"title": "Wrong origin", "content_kind": "manga"},
                           headers={"Origin": "https://example.invalid", "X-CSRF-Token": token})
    assert rejected.status_code == 403


def test_loopback_host_and_security_headers_remain_enforced():
    client, _ = make_client()
    rejected = client.get("/api/dashboard", headers={"Host": "catalogdesk.example.invalid"})
    assert rejected.status_code == 400
    response = client.get("/api/dashboard")
    assert response.status_code == 200
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]


def test_comick_oauth_start_retains_local_csrf_and_exposes_no_tokens_without_configuration():
    client, _ = make_client()
    assert client.get("/api/comick/status").json()["status"] == "not_configured"
    denied = client.post("/api/comick/oauth/start", json={})
    assert denied.status_code == 403
    csrf = client.get("/api/security/csrf", headers={"Origin": "http://127.0.0.1:3000"}).json()["csrf_token"]
    response = client.post("/api/comick/oauth/start", json={},
        headers={"Origin": "http://127.0.0.1:3000", "X-CSRF-Token": csrf})
    assert response.status_code == 503
    assert "client ID" in response.json()["detail"]
