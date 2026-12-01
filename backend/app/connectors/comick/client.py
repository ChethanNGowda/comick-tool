"""Documented ComicK OAuth Library API client for the local app."""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
import threading
import time
from typing import Any
from urllib.parse import quote

import httpx

from app.connectors.comick import secure_store

AUTH_BASE = "https://comick.dev/api/auth/oauth2"
RESOURCE = "https://api.comick.dev/integrations/v1"
API_BASE = RESOURCE
CONNECTION_ID = "local-owner"
_REFRESH_LOCK = threading.Lock()
_RATE_LOCK = threading.Lock()
_NEXT_REQUEST_AT = 0.0
MIN_REQUEST_INTERVAL_SECONDS = 1.05


class ComicKAPIError(RuntimeError):
    def __init__(self, status_code: int, message: str, retry_after: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


def _safe_error(status: int) -> str:
    return {400: "ComicK rejected the request; check its documented fields.",
            401: "ComicK authorization expired or was revoked; reconnect the account.",
            403: "ComicK denied this operation due to permissions, app settings, or account eligibility.",
            404: "ComicK did not find the requested title or integration endpoint.",
            429: "ComicK rate limit reached; wait before retrying.",
            503: "ComicK service is temporarily unavailable; retry later."}.get(status, "ComicK request failed.")


def _pace_request() -> None:
    global _NEXT_REQUEST_AT
    with _RATE_LOCK:
        now = time.monotonic()
        delay = max(0.0, _NEXT_REQUEST_AT - now)
        _NEXT_REQUEST_AT = max(now, _NEXT_REQUEST_AT) + MIN_REQUEST_INTERVAL_SECONDS
    if delay:
        time.sleep(delay)


def _seal(value: str) -> str:
    return base64.urlsafe_b64encode(secure_store.protect(value.encode("utf-8"))).decode("ascii")


def _open(value: str) -> str:
    return secure_store.unprotect(base64.urlsafe_b64decode(value.encode("ascii"))).decode("utf-8")


def _connection(db) -> dict:
    result = db["comick_connections"].find_one({"_id": CONNECTION_ID})
    if not result:
        raise ComicKAPIError(401, "Connect a ComicK account first.")
    return result


def _save_connection(db, record: dict) -> None:
    db["comick_connections"].replace_one({"_id": CONNECTION_ID}, record, upsert=True)


def _token(record: dict, field: str) -> str | None:
    protected = record.get(field)
    return _open(protected) if protected else None


def _token_payload(response: httpx.Response) -> dict:
    try:
        result = response.json()
    except ValueError:
        result = {}
    if response.status_code >= 400:
        raise ComicKAPIError(response.status_code, _safe_error(response.status_code),
                             response.headers.get("Retry-After"))
    if not isinstance(result, dict) or not isinstance(result.get("access_token"), str) or not result["access_token"]:
        raise ComicKAPIError(502, "ComicK returned an invalid token response.")
    return result


def exchange_code(settings, code: str, verifier: str) -> dict:
    data = {"grant_type": "authorization_code", "code": code,
            "redirect_uri": settings.comick_redirect_uri, "code_verifier": verifier,
            "resource": RESOURCE}
    auth = None
    if settings.comick_client_type == "public":
        data["client_id"] = settings.comick_client_id
    else:
        auth = (settings.comick_client_id, settings.comick_client_secret)
    try:
        with httpx.Client(timeout=15, follow_redirects=False, trust_env=False) as client:
            response = client.post(f"{AUTH_BASE}/token", data=data, auth=auth)
    except httpx.HTTPError as exc:
        raise ComicKAPIError(502, "Could not reach ComicK's OAuth service. Restart authorization and try again.") from exc
    return _token_payload(response)


def install_tokens(db, payload: dict, scopes: list[str]) -> dict:
    if not isinstance(payload.get("expires_in"), (int, float)):
        raise ComicKAPIError(502, "ComicK did not return a valid token lifetime.")
    granted = payload.get("scope", "")
    granted_scopes = sorted(set(granted.split())) if isinstance(granted, str) else []
    if "library:read" not in granted_scopes:
        raise ComicKAPIError(403, "ComicK did not grant the required library:read permission.")
    now = datetime.now(UTC)
    record = {"_id": CONNECTION_ID, "access_token_enc": _seal(payload["access_token"]),
              "refresh_token_enc": _seal(payload["refresh_token"]) if payload.get("refresh_token") else None,
              "expires_at": now + timedelta(seconds=max(0, int(payload["expires_in"]))),
              "granted_scopes": granted_scopes, "requested_scopes": scopes,
              "connected_at": now, "updated_at": now, "status": "connected",
              "profile": None}
    _save_connection(db, record)
    return record


def _refresh(settings, db, record: dict) -> dict:
    if record.get("refresh_in_progress") or record.get("status") == "reconnect_required":
        raise ComicKAPIError(401, "ComicK refresh could not be confirmed. Reconnect the account before retrying.")
    if record.get("status") == "refresh_deferred":
        retry_at = record.get("refresh_retry_after")
        if isinstance(retry_at, str):
            retry_at = datetime.fromisoformat(retry_at)
        if retry_at and retry_at.tzinfo is None:
            retry_at = retry_at.replace(tzinfo=UTC)
        if retry_at and retry_at > datetime.now(UTC):
            raise ComicKAPIError(429, "ComicK asked the application to wait before refreshing the connection.")
    refresh_token = _token(record, "refresh_token_enc")
    if not refresh_token:
        raise ComicKAPIError(401, "ComicK access expired. Reconnect the account to continue.")
    # Persist intent before using a single-use rotating refresh token. A process
    # crash after the request must never replay the old token on restart.
    pending = dict(record)
    pending["refresh_in_progress"] = True
    pending["status"] = "refreshing"
    pending["updated_at"] = datetime.now(UTC)
    _save_connection(db, pending)
    data = {"grant_type": "refresh_token", "refresh_token": refresh_token, "resource": RESOURCE}
    auth = None
    if settings.comick_client_type == "public":
        data["client_id"] = settings.comick_client_id
    else:
        auth = (settings.comick_client_id, settings.comick_client_secret)
    # Never retry an ambiguous refresh: rotating refresh tokens invalidate the old token immediately.
    try:
        with httpx.Client(timeout=15, follow_redirects=False, trust_env=False) as client:
            response = client.post(f"{AUTH_BASE}/token", data=data, auth=auth)
        payload = _token_payload(response)
        if not isinstance(payload.get("expires_in"), (int, float)):
            raise ComicKAPIError(502, "ComicK returned an invalid refresh lifetime.")
    except (httpx.HTTPError, ComicKAPIError) as exc:
        pending["refresh_in_progress"] = False
        pending["updated_at"] = datetime.now(UTC)
        if isinstance(exc, ComicKAPIError) and exc.status_code in {429, 503}:
            try:
                delay = min(3600, max(1, int(exc.retry_after))) if exc.retry_after else (60 if exc.status_code == 503 else 30)
            except ValueError:
                delay = 30
            pending["status"] = "refresh_deferred"
            pending["refresh_retry_after"] = datetime.now(UTC) + timedelta(seconds=delay)
        else:
            pending["status"] = "reconnect_required"
            pending["refresh_token_enc"] = None
        _save_connection(db, pending)
        if isinstance(exc, ComicKAPIError):
            raise
        raise ComicKAPIError(502, "ComicK token refresh could not be confirmed; reconnect before retrying.") from exc
    updated = dict(record)
    updated["access_token_enc"] = _seal(payload["access_token"])
    updated["refresh_token_enc"] = _seal(payload["refresh_token"]) if payload.get("refresh_token") else None
    updated["expires_at"] = datetime.now(UTC) + timedelta(seconds=max(0, int(payload["expires_in"])))
    if isinstance(payload.get("scope"), str):
        updated["granted_scopes"] = sorted(set(payload["scope"].split()))
    updated["updated_at"] = datetime.now(UTC)
    updated["status"] = "connected"
    updated["refresh_in_progress"] = False
    updated.pop("refresh_retry_after", None)
    if "library:read" not in updated["granted_scopes"]:
        updated["status"] = "reconnect_required"
        updated["refresh_token_enc"] = None
        _save_connection(db, updated)
        raise ComicKAPIError(403, "ComicK refresh no longer grants library:read; reconnect the account.")
    _save_connection(db, updated)
    return updated


def access_token(settings, db) -> tuple[str, dict]:
    with _REFRESH_LOCK:
        record = _connection(db)
        if record.get("status") == "reconnect_required":
            raise ComicKAPIError(401, "ComicK connection needs to be reauthorized.")
        expiry = record.get("expires_at")
        if isinstance(expiry, str):
            expiry = datetime.fromisoformat(expiry)
        if expiry and expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=UTC)
        if not expiry or expiry <= datetime.now(UTC) + timedelta(seconds=30):
            record = _refresh(settings, db, record)
        token = _token(record, "access_token_enc")
        if not token:
            raise ComicKAPIError(401, "ComicK access token is unavailable. Reconnect the account.")
        return token, record


def revoke(settings, token: str, token_type: str) -> None:
    data = {"token": token, "token_type_hint": token_type}
    auth = None
    if settings.comick_client_type == "public":
        data["client_id"] = settings.comick_client_id
    else:
        auth = (settings.comick_client_id, settings.comick_client_secret)
    try:
        with httpx.Client(timeout=12, follow_redirects=False, trust_env=False) as client:
            response = client.post(f"{AUTH_BASE}/revoke", data=data, auth=auth)
    except httpx.HTTPError as exc:
        raise ComicKAPIError(502, "Could not confirm ComicK token revocation.") from exc
    if response.status_code >= 400:
        raise ComicKAPIError(response.status_code, "ComicK token revocation failed.")


class ComicKClient:
    def __init__(self, settings, db):
        self.settings = settings
        self.db = db

    def request(self, method: str, path: str, *, params: dict | None = None,
                body: dict | None = None, retry_read: bool = True) -> Any:
        method = method.upper()
        if not path.startswith("/") or ".." in path:
            raise ValueError("Invalid ComicK API path")
        token, record = access_token(self.settings, self.db)
        for auth_attempt in range(2):
            response = self._send(method, path, token, params=params, body=body,
                                  retry_read=retry_read and method == "GET")
            if response.status_code == 401 and auth_attempt == 0 and method == "GET":
                with _REFRESH_LOCK:
                    current = _connection(self.db)
                    current_token = _token(current, "access_token_enc")
                    if current_token and current_token != token:
                        token = current_token
                    else:
                        current = _refresh(self.settings, self.db, current)
                        token = _token(current, "access_token_enc")
                continue
            return self._decode(response)
        raise ComicKAPIError(401, "ComicK authorization expired. Reconnect the account.")

    def _send(self, method: str, path: str, token: str, *, params: dict | None,
              body: dict | None, retry_read: bool) -> httpx.Response:
        attempts = 3 if retry_read else 1
        for attempt in range(attempts):
            try:
                _pace_request()
                with httpx.Client(timeout=20, follow_redirects=False, trust_env=False) as client:
                    response = client.request(method, f"{API_BASE}{path}", params=params,
                        json=body, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
            except httpx.TimeoutException as exc:
                raise ComicKAPIError(504, "ComicK request timed out.") from exc
            except httpx.HTTPError as exc:
                raise ComicKAPIError(502, "Could not reach ComicK API.") from exc
            if not retry_read or response.status_code not in {429, 503} or attempt == attempts - 1:
                return response
            header = response.headers.get("Retry-After")
            try:
                delay = min(60, max(1, int(header))) if header else min(30, 2 ** attempt)
            except ValueError:
                delay = min(30, 2 ** attempt)
            time.sleep(delay)
        return response

    @staticmethod
    def _decode(response: httpx.Response):
        if response.status_code == 204:
            return None
        try:
            result = response.json()
        except ValueError as exc:
            if response.status_code >= 400:
                result = {}
            else:
                raise ComicKAPIError(502, "ComicK returned an unreadable response.") from exc
        if response.status_code >= 400:
            raise ComicKAPIError(response.status_code, _safe_error(response.status_code))
        return result

    def profile(self) -> dict:
        return self.request("GET", "/me")

    def library(self, *, media_type: str | None = None, limit: int = 100) -> dict:
        params = {"limit": max(1, min(limit, 100))}
        if media_type:
            if media_type not in {"manga", "anime"}:
                raise ValueError("media_type must be manga or anime")
            params["media_type"] = media_type
        all_rows = []
        cursor = None
        for _ in range(100):
            page_params = dict(params)
            if cursor:
                page_params["cursor"] = cursor
            page = self.request("GET", "/me/library", params=page_params)
            rows = page.get("data")
            if not isinstance(rows, list):
                raise ComicKAPIError(502, "ComicK returned an invalid library page.")
            all_rows.extend(rows)
            cursor = page.get("next_cursor")
            if cursor is None:
                return {"items": all_rows, "complete": True, "pages": _ + 1}
        return {"items": all_rows, "complete": False, "pages": 100}

    def search_titles(self, query: str, media_type: str, limit: int = 20) -> list[dict]:
        if not 2 <= len(query.strip()) <= 100:
            raise ValueError("Search text must be 2–100 characters")
        if media_type not in {"manga", "anime"}:
            raise ValueError("media_type must be manga or anime")
        result = self.request("GET", "/titles", params={"q": query.strip(),
                                "media_type": media_type, "limit": max(1, min(limit, 20))})
        rows = result.get("data") if isinstance(result, dict) else None
        if not isinstance(rows, list):
            raise ComicKAPIError(502, "ComicK returned an invalid title search response.")
        return rows

    def title(self, hid: str) -> dict:
        return self.request("GET", f"/titles/{quote(hid, safe='')}")

    def library_entry(self, hid: str) -> dict:
        return self.request("GET", f"/me/library/{quote(hid, safe='')}")

    def write_library(self, hid: str, payload: dict, *, add: bool) -> dict:
        return self.request("PUT" if add else "PATCH", f"/me/library/{quote(hid, safe='')}",
                            body=payload, retry_read=False)

    def delete_library(self, hid: str) -> None:
        return self.request("DELETE", f"/me/library/{quote(hid, safe='')}", retry_read=False)


def ensure_comick_indexes(db) -> None:
    db["comick_oauth_attempts"].create_index([("state_hash", 1)], unique=True)
    db["comick_connections"].create_index([("status", 1)])
    db["comick_operation_history"].create_index([("at", -1)])
    db.schema_migrations.update_one({"version": 4}, {"$setOnInsert": {
        "version": 4, "applied_at": datetime.now(UTC), "change": "official_comick_oauth_library"}}, upsert=True)
