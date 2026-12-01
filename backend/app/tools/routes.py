from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app.connectors.comick.client import CONNECTION_ID, ComicKAPIError, ComicKClient
from app.jobs.queue import create_job, public_job
from app.providers.comick import ProviderError
from app.providers.registry import provider_adapter
from app.providers.comick import ComicKProviderAdapter
from app.tools.registry import get_tool, get_tool_definitions, public_tool

router = APIRouter(prefix="/tools", tags=["workflow tools"])


class ToolPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    inputs: dict = Field(default_factory=dict)


class ToolRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preview_id: str = Field(min_length=1, max_length=100)
    approved: bool = False


def _availability(definition, request: Request) -> dict:
    if definition.handler == "comick_library_batch":
        if not request.app.state.settings.comick_client_id.strip():
            return {"enabled": False, "state": "not_configured", "reason": "Register a ComicK app and configure its client ID."}
        connection = request.app.state.database["comick_connections"].find_one({"_id": CONNECTION_ID})
        if not connection:
            return {"enabled": False, "state": "not_connected", "reason": "Connect the ComicK account."}
        capabilities = provider_adapter("comick", request.app.state.settings, request.app.state.database).capabilities()
        missing = sorted(set(definition.required_permissions) - set(capabilities.permissions))
        if missing:
            return {"enabled": False, "state": "permission_required", "reason": "Reconnect with the required ComicK library permissions."}
        return {"enabled": True, "state": "ready", "reason": None}
    if definition.handler == "imdb_bulk_import":
        from app.connectors.anime.imdb.datasets import DATASET_FILES
        from app.connectors.anime.imdb.licensing import bulk_mode_ready
        ready, reason = bulk_mode_ready(request.app.state.settings)
        if not ready:
            return {"enabled": False, "state": "licensing_disabled", "reason": reason or "IMDb personal-use configuration is incomplete."}
        folder = Path(request.app.state.settings.imdb_dataset_dir)
        if not folder.is_absolute():
            from app.core.paths import PROJECT_ROOT
            folder = PROJECT_ROOT / folder
        missing = [name for name in ("basics", "episodes", "akas") if not (folder / DATASET_FILES[name]).is_file()]
        if missing:
            return {"enabled": False, "state": "files_missing", "reason": f"Required IMDb datasets are missing: {', '.join(missing)}."}
        return {"enabled": True, "state": "ready", "reason": None}
    return {"enabled": True, "state": "ready", "reason": None}


@router.get("")
def list_tools(request: Request) -> dict:
    definitions = get_tool_definitions().values()
    return {"items": [public_tool(definition, _availability(definition, request))
                       for definition in definitions if definition.visible]}


def _validate_comick_inputs(inputs: dict) -> list[dict]:
    from app.api.comick_routes import ComickQueueRequest
    try:
        body = ComickQueueRequest.model_validate({"confirmed": True, **inputs})
    except Exception as exc:
        raise HTTPException(422, "ComicK batch inputs are invalid.") from exc
    return [{"hid": item.hid, "operation": item.operation,
             "values": item.values.model_dump(exclude_unset=True)} for item in body.items]


def _build_comick_provider(settings, database, scopes: set[str]):
    return ComicKProviderAdapter(ComicKClient(settings, database), scopes)


def _require_comick_access(request: Request, *, write: bool = False) -> tuple[ComicKClient, dict]:
    settings = request.app.state.settings
    if not settings.comick_client_id.strip():
        raise HTTPException(503, "ComicK is not configured.")
    connection = request.app.state.database["comick_connections"].find_one({"_id": CONNECTION_ID})
    if not connection:
        raise HTTPException(401, "Connect ComicK before using this tool.")
    required = {"library:read", "library:write"} if write else {"library:read"}
    missing = required - set(connection.get("granted_scopes", []))
    if missing:
        raise HTTPException(403, f"ComicK connection requires {', '.join(sorted(missing))}; reconnect with these permissions.")
    return _build_comick_provider(settings, request.app.state.database, set(connection.get("granted_scopes", []))), connection


def _comick_preview(request: Request, inputs: dict) -> dict:
    from app.jobs.comick_library import _matches
    items = _validate_comick_inputs(inputs)
    client, _ = _require_comick_access(request, write=True)
    plans = []
    for item in items:
        try:
            response = client.library_entry(item["hid"])
            current = response.get("data", response)
        except ProviderError as exc:
            if exc.status_code == 404:
                current = None
            else:
                # Auth, permission, rate limit, and availability failures invalidate the entire preview.
                raise HTTPException(exc.status_code, f"ComicK preflight stopped: {exc}") from exc
        if item["operation"] == "add" and current:
            state = "already_followed_skip"
        elif item["operation"] == "update" and not current:
            state = "blocked_not_followed"
        elif item["operation"] == "unfollow" and not current:
            state = "already_absent_skip"
        elif item["operation"] == "unfollow":
            state = "will_unfollow"
        elif current and _matches(current, item["values"]):
            state = "already_current"
        else:
            state = "will_add" if item["operation"] == "add" else "will_update"
        plans.append({"hid": item["hid"], "operation": item["operation"], "status": state,
                      "title": (current or {}).get("title"), "current": current,
                      "proposed": item["values"]})
    return {"items": items, "plan": plans,
            "summary": {state: sum(row["status"] == state for row in plans)
                        for state in ("will_add", "will_update", "will_unfollow", "already_followed_skip", "already_absent_skip", "already_current", "blocked_not_followed")},
            "note": "This preview reads current ComicK library entries; no remote data has been changed."}


def _imdb_preview(request: Request, inputs: dict) -> dict:
    if inputs:
        raise HTTPException(422, "IMDb import uses the configured project-local dataset folder; arbitrary paths are not accepted.")
    status = _availability(get_tool_definitions()["imdb.bulk_import"], request)
    if not status["enabled"]:
        raise HTTPException(403, status["reason"])
    from app.connectors.anime.imdb.datasets import DATASET_FILES
    folder = Path(request.app.state.settings.imdb_dataset_dir)
    if not folder.is_absolute():
        from app.core.paths import PROJECT_ROOT
        folder = PROJECT_ROOT / folder
    included = [name for name, filename in DATASET_FILES.items() if (folder / filename).is_file()]
    return {"dataset_directory": str(folder), "files": included,
            "ratings_enabled": bool(request.app.state.settings.imdb_include_ratings),
            "note": "Files will be streamed into private IMDb source observations. No provider records are published."}


def _scan_preview(request: Request, inputs: dict) -> dict:
    allowed = {"series_id", "chapter_id"}
    if set(inputs) - allowed:
        raise HTTPException(422, "Scan comparison accepts only series_id and chapter_id.")
    from app.api.scan_routes import scan_completeness
    return scan_completeness(request, series_id=inputs.get("series_id"), chapter_id=inputs.get("chapter_id"),
                             page=1, page_size=100)


PREVIEW_HANDLERS = {
    "comick_library_batch": _comick_preview,
    "imdb_bulk_import": _imdb_preview,
    "scan_completeness": _scan_preview,
}


def _save_preview(db, tool_id: str, inputs: dict, preview: dict) -> dict:
    now = datetime.now(UTC)
    db["tool_previews"].delete_many({"expires_at": {"$lte": now}})
    record = {"_id": str(uuid4()), "tool_id": tool_id, "inputs": inputs, "preview": preview,
              "created_at": now, "expires_at": now + timedelta(minutes=10), "used_at": None}
    db["tool_previews"].insert_one(record)
    return {"preview_id": record["_id"], "tool_id": tool_id, "created_at": now,
            "expires_at": record["expires_at"], **preview}


@router.post("/{tool_id}/preview")
def preview_tool(tool_id: str, body: ToolPreviewRequest, request: Request) -> dict:
    definition = get_tool(tool_id)
    if not definition:
        raise HTTPException(404, "Workflow tool not found")
    handler = PREVIEW_HANDLERS[definition.handler]
    preview = handler(request, body.inputs)
    return _save_preview(request.app.state.database, tool_id, body.inputs, preview)


def _consume_preview(db, tool_id: str, preview_id: str) -> dict:
    now = datetime.now(UTC)
    with db.transaction():
        record = db["tool_previews"].find_one({"_id": preview_id, "tool_id": tool_id})
        if not record:
            raise HTTPException(404, "Tool preview not found")
        expiry = record["expires_at"]
        if isinstance(expiry, str):
            expiry = datetime.fromisoformat(expiry)
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=UTC)
        if expiry <= now:
            raise HTTPException(409, "Tool preview expired; create a new preview.")
        if record.get("used_at"):
            raise HTTPException(409, "This preview has already been executed.")
        db["tool_previews"].update_one({"_id": preview_id, "used_at": None}, {"$set": {"used_at": now}})
        return record


@router.post("/{tool_id}/run")
def run_tool(tool_id: str, body: ToolRunRequest, request: Request, response: Response) -> dict:
    definition = get_tool(tool_id)
    if not definition:
        raise HTTPException(404, "Workflow tool not found")
    if definition.approval_required and not body.approved:
        raise HTTPException(409, "Explicit approval is required before this tool can run.")
    db = request.app.state.database
    # Recheck access gates immediately before consuming approval and creating a job.
    if definition.handler == "comick_library_batch":
        _require_comick_access(request, write=True)
    elif definition.handler == "imdb_bulk_import":
        _imdb_preview(request, {})
    with db.transaction():
        record = _consume_preview(db, tool_id, body.preview_id)
        if definition.handler == "comick_library_batch":
            payload = {"items": record["preview"]["items"]}
            job = create_job(db, "comick.library_batch", payload, priority=2, max_attempts=10,
                             idempotency_key=f"tool-preview:{body.preview_id}", tool_id=tool_id)
            response.status_code = 202
            return {"tool_id": tool_id, "job": job}
        if definition.handler == "imdb_bulk_import":
            job = create_job(db, "imdb.bulk_import", {"dataset_dir": request.app.state.settings.imdb_dataset_dir},
                             idempotency_key=f"tool-preview:{body.preview_id}", tool_id=tool_id)
            response.status_code = 202
            return {"tool_id": tool_id, "job": job}
        result = record["preview"]
        db["tool_run_history"].insert_one({"_id": str(uuid4()), "tool_id": tool_id, "preview_id": body.preview_id,
                                          "status": "completed", "result": result, "created_at": datetime.now(UTC)})
        return {"tool_id": tool_id, "status": "completed", "result": result}


@router.get("/runs")
def list_tool_runs(request: Request, limit: int = 100) -> dict:
    limit = max(1, min(limit, 200))
    jobs = list(request.app.state.database["jobs"].find({"tool_id": {"$exists": True}}).sort("created_at", -1).limit(limit))
    runs = [public_job(job) for job in jobs]
    other = list(request.app.state.database["tool_run_history"].find({}).sort("created_at", -1).limit(limit))
    runs.extend({**{key: value for key, value in row.items() if key != "_id"}, "id": str(row["_id"])} for row in other)
    runs.sort(key=lambda item: item.get("created_at") or datetime.min.replace(tzinfo=UTC), reverse=True)
    return {"items": runs[:limit]}
