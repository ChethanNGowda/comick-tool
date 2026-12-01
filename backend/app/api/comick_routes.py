"""OAuth connection and documented ComicK Library API routes."""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
import hashlib
import hmac
import secrets
import re
from urllib.parse import urlencode
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from typing import Literal

from app.connectors.comick.client import (AUTH_BASE, RESOURCE, CONNECTION_ID,
    ComicKAPIError, ComicKClient, _connection, _open, _seal, ensure_comick_indexes,
    exchange_code, install_tokens, revoke)
from app.jobs.queue import (cancel_job, create_job, pause_job, public_job, resume_job)
from app.providers.registry import provider_adapter

router = APIRouter(prefix="/comick", tags=["ComicK account"])
FRONTEND_CALLBACK_RESULT = "http://127.0.0.1:3000/connections/comick"


def _configured(settings) -> None:
    if not settings.comick_client_id.strip():
        raise HTTPException(503, "ComicK is not configured. Add the registered ComicK client ID to the local .env file.")


def _client(request: Request):
    _configured(request.app.state.settings)
    return provider_adapter("comick", request.app.state.settings, request.app.state.database)


def _scope(record: dict, required: str) -> None:
    if required not in record.get("granted_scopes", []):
        raise HTTPException(403, f"ComicK connection does not have {required}; reconnect and grant this permission.")


def _validate_hid(hid: str) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", hid):
        raise HTTPException(422, "ComicK HID must be an opaque 1–64 character identifier.")


def _public_connection(record: dict | None, settings) -> dict:
    configured = bool(settings.comick_client_id.strip())
    if not record:
        return {"configured": configured, "connected": False, "status": "not_connected" if configured else "not_configured",
                "registered_callback": settings.comick_redirect_uri,
                "capabilities": {"library_read": False, "library_write": False,
                                 "anime_episode_create": False, "manga_chapter_publish": False}}
    expiry = record.get("expires_at")
    if isinstance(expiry, str):
        expiry = datetime.fromisoformat(expiry)
    if expiry and expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=UTC)
    status = record.get("status", "connected")
    if status not in {"reconnect_required", "refreshing"} and expiry and expiry <= datetime.now(UTC):
        status = "refresh_required" if record.get("refresh_token_enc") else "expired"
    scopes = record.get("granted_scopes", [])
    return {"configured": configured, "connected": True, "status": status,
            "profile": record.get("profile"), "granted_scopes": scopes,
            "requested_scopes": record.get("requested_scopes", []), "expires_at": expiry,
            "refresh_available": bool(record.get("refresh_token_enc")),
            "registered_callback": settings.comick_redirect_uri,
            "capabilities": {"library_read": "library:read" in scopes,
                             "library_write": "library:write" in scopes,
                             "anime_episode_create": False, "manga_chapter_publish": False}}


class OAuthStart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_library_write: bool = False
    request_offline_access: bool = True


class ProgressValue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    number: str | None = Field(default=None, min_length=1, max_length=80)
    volume: str | None = Field(default=None, min_length=1, max_length=80)
    hid: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")

    @model_validator(mode="after")
    def one_locator(self):
        if (self.hid is None) == (self.number is None):
            raise ValueError("Provide a chapter/episode HID or a number, but not both")
        if self.hid and self.volume is not None:
            raise ValueError("volume can only accompany a number-based progress value")
        return self


class LibraryChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmed: bool
    status: int | None = Field(default=None, ge=1, le=5)
    progress: ProgressValue | None = None
    rating: int | None = Field(default=None, ge=1, le=10)

    @model_validator(mode="after")
    def changes_present(self):
        if not any(key in self.model_fields_set for key in ("status", "progress", "rating")):
            raise ValueError("At least one library field must be provided")
        if not self.confirmed:
            raise ValueError("Explicit owner confirmation is required")
        if "status" in self.model_fields_set and self.status is None:
            raise ValueError("status cannot be cleared; use a documented status value")
        return self


class QueueLibraryValues(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: int | None = Field(default=None, ge=1, le=5)
    progress: ProgressValue | None = None
    rating: int | None = Field(default=None, ge=1, le=10)

class QueueLibraryItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hid: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    operation: Literal["add", "update", "unfollow"]
    values: QueueLibraryValues = Field(default_factory=QueueLibraryValues)

    @model_validator(mode="after")
    def add_requires_status(self):
        if self.operation == "add" and "status" not in self.values.model_fields_set:
            raise ValueError("Adding a ComicK library title requires a status")
        changed = any(key in self.values.model_fields_set for key in ("status", "progress", "rating"))
        if self.operation == "update" and not changed:
            raise ValueError("Updating a ComicK library title requires at least one field")
        if self.operation == "unfollow" and changed:
            raise ValueError("Unfollow does not accept library field updates")
        if self.operation != "unfollow" and "status" in self.values.model_fields_set and self.values.status is None:
            raise ValueError("status cannot be cleared")
        return self


class ComickQueueRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmed: bool
    items: list[QueueLibraryItem] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def approval_and_duplicates(self):
        if not self.confirmed:
            raise ValueError("Explicit approval is required before queueing ComicK changes")
        hids = [item.hid for item in self.items]
        if len(set(hids)) != len(hids):
            raise ValueError("A title can appear only once in a ComicK operation queue")
        return self


class RetryQueueRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    indexes: list[int] | None = Field(default=None, max_length=100)


class LocalLink(BaseModel):
    model_config = ConfigDict(extra="forbid")
    local_series_id: str = Field(min_length=1, max_length=100)
    hid: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


def _encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii")


def _take_attempt(db, state: str) -> dict | None:
    if not state or len(state) > 256:
        return None
    state_hash = hashlib.sha256(state.encode("utf-8")).hexdigest()
    with db.transaction():
        attempt = db["comick_oauth_attempts"].find_one({"state_hash": state_hash})
        if not attempt:
            return None
        db["comick_oauth_attempts"].delete_one({"_id": attempt["_id"]})
    if not hmac.compare_digest(attempt["state_hash"], state_hash):
        return None
    expires = attempt["expires_at"]
    if isinstance(expires, str):
        expires = datetime.fromisoformat(expires)
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=UTC)
    return attempt if expires > datetime.now(UTC) else None


def _redirect(error: str | None = None) -> RedirectResponse:
    suffix = "?connected=1" if error is None else "?error=" + error
    return RedirectResponse(FRONTEND_CALLBACK_RESULT + suffix, status_code=303)


def _record_operation(db, action: str, *, hid: str | None = None, request_data: dict | None = None,
                      response_data: dict | None = None, status: str, error: str | None = None) -> None:
    db["comick_operation_history"].insert_one({"_id": str(uuid4()), "action": action, "hid": hid,
        "request": request_data, "response": response_data, "status": status,
        "error": error, "at": datetime.now(UTC)})


@router.get("/status")
def connection_status(request: Request) -> dict:
    db = request.app.state.database
    result = _public_connection(db["comick_connections"].find_one({"_id": CONNECTION_ID}),
                                request.app.state.settings)
    monitor = db["source_status"].find_one({"source_id": "comick", "mode": "catalog_search"}) or {}
    result["catalog_search"] = {key: monitor.get(key) for key in (
        "status", "coverage_status", "pagination_status", "returned_record_count",
        "last_successful_request", "last_failed_request")}
    if not result["catalog_search"].get("status"):
        result["catalog_search"]["status"] = "not_checked"
    return result


@router.post("/oauth/start")
def oauth_start(body: OAuthStart, request: Request) -> dict:
    settings = request.app.state.settings
    _configured(settings)
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = _encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip("=")
    scopes = ["library:read"]
    if body.request_library_write:
        scopes.append("library:write")
    if body.request_offline_access:
        scopes.append("offline_access")
    db = request.app.state.database
    ensure_comick_indexes(db)
    now = datetime.now(UTC)
    db["comick_oauth_attempts"].delete_many({"expires_at": {"$lte": now}})
    db["comick_oauth_attempts"].insert_one({"state_hash": hashlib.sha256(state.encode("utf-8")).hexdigest(),
        "verifier_enc": _seal(verifier), "requested_scopes": scopes,
        "redirect_uri": settings.comick_redirect_uri,
        "created_at": now, "expires_at": now + timedelta(minutes=5)})
    query = {"response_type": "code", "client_id": settings.comick_client_id,
             "redirect_uri": settings.comick_redirect_uri, "scope": " ".join(scopes),
             "resource": RESOURCE, "state": state, "code_challenge": challenge,
             "code_challenge_method": "S256"}
    return {"authorization_url": f"{AUTH_BASE}/authorize?{urlencode(query)}", "requested_scopes": scopes}


@router.get("/oauth/callback", include_in_schema=False)
def oauth_callback(request: Request, code: str | None = None, state: str | None = None,
                   error: str | None = None) -> RedirectResponse:
    attempt = _take_attempt(request.app.state.database, state or "")
    if not attempt:
        return _redirect("invalid_state")
    if error:
        return _redirect("authorization_denied")
    if not code:
        return _redirect("missing_code")
    settings = request.app.state.settings
    try:
        verifier = _open(attempt["verifier_enc"])
        tokens = exchange_code(settings, code, verifier)
        record = install_tokens(request.app.state.database, tokens, attempt["requested_scopes"])
        try:
            profile = ComicKClient(settings, request.app.state.database).profile()
            if not isinstance(profile, dict) or not profile.get("id"):
                raise ComicKAPIError(502, "ComicK returned an invalid profile.")
            record["profile"] = {"id": profile.get("id"), "username": profile.get("username"),
                                 "avatar_url": profile.get("avatar_url")}
            record["updated_at"] = datetime.now(UTC)
            request.app.state.database["comick_connections"].replace_one({"_id": CONNECTION_ID}, record)
            _record_operation(request.app.state.database, "oauth_connect", status="connected_by_comick",
                              response_data={"profile_id": profile.get("id"), "granted_scopes": record["granted_scopes"]})
        except ComicKAPIError:
            # OAuth succeeded; let the connection page retry profile retrieval.
            pass
    except (ComicKAPIError, OSError, ValueError):
        return _redirect("authorization_failed")
    return _redirect()


@router.get("/profile")
def connected_profile(request: Request) -> dict:
    client = _client(request)
    record = _connection(request.app.state.database)
    _scope(record, "library:read")
    try:
        profile = client.profile()
    except ComicKAPIError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    safe = {"id": profile.get("id"), "username": profile.get("username"), "avatar_url": profile.get("avatar_url")}
    record["profile"] = safe
    record["updated_at"] = datetime.now(UTC)
    request.app.state.database["comick_connections"].replace_one({"_id": CONNECTION_ID}, record)
    return safe


@router.post("/disconnect")
def disconnect(request: Request) -> dict:
    db = request.app.state.database
    record = db["comick_connections"].find_one({"_id": CONNECTION_ID})
    if not record:
        return {"connected": False, "revocation": "not_connected"}
    settings = request.app.state.settings
    failures = 0
    for field, kind in (("access_token_enc", "access_token"), ("refresh_token_enc", "refresh_token")):
        encrypted = record.get(field)
        if encrypted:
            try:
                revoke(settings, _open(encrypted), kind)
            except (ComicKAPIError, OSError, ValueError):
                failures += 1
    db["comick_connections"].delete_one({"_id": CONNECTION_ID})
    db["comick_oauth_attempts"].delete_many({})
    revocation = "complete" if failures == 0 else "local_tokens_removed_remote_revocation_unconfirmed"
    _record_operation(db, "disconnect", status="completed" if failures == 0 else "completed_with_revocation_error",
                      response_data={"revocation": revocation},
                      error="One or more token revocations could not be confirmed." if failures else None)
    return {"connected": False, "revocation": revocation}


@router.get("/search")
def search_titles(request: Request, q: str = Query(min_length=2, max_length=100),
                  media_type: str = "manga", limit: int = Query(20, ge=1, le=20)) -> list[dict]:
    client = _client(request)
    _scope(_connection(request.app.state.database), "library:read")
    try:
        return client.search_titles(q, media_type, limit)
    except (ComicKAPIError, ValueError) as exc:
        raise HTTPException(exc.status_code if isinstance(exc, ComicKAPIError) else 422, str(exc)) from exc


@router.get("/titles/{hid}")
def title_details(hid: str, request: Request) -> dict:
    _validate_hid(hid)
    client = _client(request)
    _scope(_connection(request.app.state.database), "library:read")
    try:
        return client.title(hid)
    except ComicKAPIError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@router.get("/library")
def read_library(request: Request, media_type: str | None = None, limit: int = Query(100, ge=1, le=100)) -> dict:
    client = _client(request)
    _scope(_connection(request.app.state.database), "library:read")
    try:
        return client.library(media_type=media_type, limit=limit)
    except (ComicKAPIError, ValueError) as exc:
        raise HTTPException(exc.status_code if isinstance(exc, ComicKAPIError) else 422, str(exc)) from exc


@router.get("/library/{hid}")
def read_library_entry(hid: str, request: Request) -> dict:
    _validate_hid(hid)
    client = _client(request)
    _scope(_connection(request.app.state.database), "library:read")
    try:
        return client.library_entry(hid)
    except ComicKAPIError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


def _change_library(hid: str, body: LibraryChange, request: Request, *, add: bool) -> dict:
    _validate_hid(hid)
    client = _client(request)
    record = _connection(request.app.state.database)
    _scope(record, "library:write")
    if not body.confirmed:
        raise HTTPException(400, "Explicit owner approval is required for ComicK library changes.")
    fields = body.model_fields_set - {"confirmed"}
    if add and "status" not in fields:
        raise HTTPException(422, "A status is required when adding a title to the ComicK library.")
    payload = body.model_dump(exclude_unset=True, exclude={"confirmed"}, mode="json")
    if not payload:
        raise HTTPException(422, "At least one library field must be provided.")
    try:
        response = client.write_library(hid, payload, add=add)
        _record_operation(request.app.state.database, "library_add_or_update" if add else "library_update",
                          hid=hid, request_data=payload, response_data=response if isinstance(response, dict) else None,
                          status="confirmed_by_comick")
        return response
    except ComicKAPIError as exc:
        _record_operation(request.app.state.database, "library_add_or_update" if add else "library_update",
                          hid=hid, request_data=payload, status="failed",
                          error=f"HTTP {exc.status_code}: {exc}")
        raise HTTPException(exc.status_code, str(exc)) from exc


@router.get("/operations")
def operations(request: Request, limit: int = Query(50, ge=1, le=200)) -> dict:
    rows = list(request.app.state.database["comick_operation_history"].find({}).sort("at", -1).limit(limit))
    items = [{**{key: value for key, value in row.items() if key != "_id"}, "id": str(row["_id"])} for row in rows]
    return {"items": items}


@router.get("/queue")
def list_comick_queue(request: Request, limit: int = Query(50, ge=1, le=200)) -> dict:
    jobs = request.app.state.database["jobs"]
    items = [public_job(row) for row in jobs.find({"type": "comick.library_batch"}).sort("created_at", -1).limit(limit)]
    counts = {state: jobs.count_documents({"type": "comick.library_batch", "state": state})
              for state in ("pending", "running", "paused", "completed", "failed", "cancelled")}
    return {"items": items, "counts": counts}


@router.get("/queue/{job_id}")
def get_comick_queue_job(job_id: str, request: Request) -> dict:
    job = request.app.state.database["jobs"].find_one({"_id": job_id, "type": "comick.library_batch"})
    if not job:
        raise HTTPException(404, "ComicK operation queue not found")
    return public_job(job)


@router.post("/queue", status_code=202)
def enqueue_comick_library_changes(body: ComickQueueRequest, request: Request) -> dict:
    settings = request.app.state.settings
    _configured(settings)
    connection = request.app.state.database["comick_connections"].find_one({"_id": CONNECTION_ID})
    if not connection:
        raise HTTPException(401, "Connect ComicK before queueing library changes")
    _scope(connection, "library:write")
    key = request.headers.get("idempotency-key") or str(uuid4())
    if len(key) > 128:
        raise HTTPException(422, "Idempotency-Key must not exceed 128 characters")
    payload = {"items": [{"hid": item.hid, "operation": item.operation,
                          "values": item.values.model_dump(exclude_unset=True)}
                         for item in body.items]}
    try:
        return create_job(request.app.state.database, "comick.library_batch", payload,
                          priority=2, max_attempts=10, idempotency_key=key,
                          tool_id="comick.library_batch")
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


def _owned_comick_job(job_id: str, request: Request) -> dict:
    job = request.app.state.database["jobs"].find_one({"_id": job_id, "type": "comick.library_batch"})
    if not job:
        raise HTTPException(404, "ComicK operation queue not found")
    return job


@router.post("/queue/{job_id}/pause")
def pause_comick_queue(job_id: str, request: Request) -> dict:
    _owned_comick_job(job_id, request)
    result = pause_job(request.app.state.database, job_id)
    return result


@router.post("/queue/{job_id}/resume")
def resume_comick_queue(job_id: str, request: Request) -> dict:
    _owned_comick_job(job_id, request)
    return resume_job(request.app.state.database, job_id)


@router.post("/queue/{job_id}/cancel")
def cancel_comick_queue(job_id: str, request: Request) -> dict:
    _owned_comick_job(job_id, request)
    return cancel_job(request.app.state.database, job_id)


@router.post("/queue/{job_id}/retry", status_code=202)
def retry_failed_comick_items(job_id: str, body: RetryQueueRequest, request: Request) -> dict:
    source = _owned_comick_job(job_id, request)
    if source.get("state") in {"pending", "running", "paused"}:
        raise HTTPException(409, "Wait for this queue to stop before retrying failed items")
    results = source.get("item_results", [])
    failed_indexes = [row.get("index") for row in results if row.get("status") == "failed"]
    indexes = sorted(set(body.indexes)) if body.indexes is not None else failed_indexes
    if not indexes or any(index not in failed_indexes for index in indexes):
        raise HTTPException(409, "Only failed items can be retried. Uncertain outcomes require manual review.")
    connection = request.app.state.database["comick_connections"].find_one({"_id": CONNECTION_ID})
    if not connection:
        raise HTTPException(401, "Reconnect ComicK before retrying")
    _scope(connection, "library:write")
    items = [source["payload"]["items"][index] for index in indexes]
    return create_job(request.app.state.database, "comick.library_batch", {"items": items,
        "retried_from": job_id, "source_indexes": indexes}, priority=2, max_attempts=10,
        idempotency_key=str(uuid4()), tool_id=source.get("tool_id") or "comick.library_batch")


@router.put("/library/{hid}")
def add_or_update_library(hid: str, body: LibraryChange, request: Request) -> dict:
    return _change_library(hid, body, request, add=True)


@router.patch("/library/{hid}")
def update_library(hid: str, body: LibraryChange, request: Request) -> dict:
    return _change_library(hid, body, request, add=False)


@router.post("/links")
def link_local_series(body: LocalLink, request: Request) -> dict:
    db = request.app.state.database
    series = db.series.find_one({"_id": body.local_series_id, "archived": {"$ne": True}})
    if not series:
        raise HTTPException(404, "Local series not found")
    existing = db.external_ids.find_one({"provider": "comick", "external_id": body.hid})
    if existing and (existing.get("record_type") != "series" or existing.get("record_id") != body.local_series_id):
        raise HTTPException(409, "ComicK HID is already linked to another local record")
    if not existing:
        try:
            db.external_ids.insert_one({"provider": "comick", "external_id": body.hid,
                "record_type": "series", "record_id": body.local_series_id})
        except Exception as exc:
            from app.database.sqlite import DuplicateKeyError
            if isinstance(exc, DuplicateKeyError):
                raise HTTPException(409, "ComicK HID is already linked to another local record") from exc
            raise
        db.audit_logs.insert_one({"action": "link_external_id", "record_type": "series",
            "record_id": body.local_series_id, "after": {"provider": "comick", "external_id": body.hid},
            "at": datetime.now(UTC), "actor": "local"})
    return {"provider": "comick", "external_id": body.hid, "record_id": body.local_series_id,
            "title": series.get("title")}


@router.get("/sync/preview")
def sync_preview(request: Request) -> dict:
    client = _client(request)
    db = request.app.state.database
    _scope(_connection(db), "library:read")
    try:
        remote = client.library()
    except ComicKAPIError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    local_links = {row["external_id"]: row for row in db.external_ids.find({"provider": "comick", "record_type": "series"})}
    local_records = {row["_id"]: row for row in db.series.find({"archived": {"$ne": True}})}
    remote_rows = remote["items"]
    remote_hids = {row.get("hid") for row in remote_rows if row.get("hid")}
    pairs, remote_only = [], []
    for row in remote_rows:
        hid = row.get("hid")
        link = local_links.get(hid)
        local = local_records.get(link.get("record_id")) if link else None
        if local:
            pairs.append({"hid": hid, "remote": row, "local": {"id": local["_id"], "title": local.get("title")}})
        else:
            remote_only.append(row)
    local_not_followed = []
    for hid, link in local_links.items():
        local = local_records.get(link.get("record_id"))
        if local and hid not in remote_hids:
            local_not_followed.append({"hid": hid, "id": local["_id"], "title": local.get("title")})
    return {"complete": remote["complete"], "pages": remote["pages"], "matched": pairs,
            "remote_unlinked": remote_only, "linked_not_followed_remotely": local_not_followed,
            "counts": {"matched": len(pairs), "remote_unlinked": len(remote_only),
                       "linked_not_followed_remotely": len(local_not_followed)}}


def install_comick_indexes(db) -> None:
    ensure_comick_indexes(db)
