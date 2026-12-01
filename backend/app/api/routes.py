from fastapi import APIRouter, HTTPException, Request, Response
import re
from datetime import UTC, datetime
import structlog
from pydantic import ValidationError

from app.database.catalog import list_records

router = APIRouter()
logger = structlog.get_logger(__name__)
from app.api.catalog_routes import router as catalog_router
from app.api.job_routes import router as job_router
from app.api.media_routes import router as media_router
from app.api.comick_routes import router as comick_router
from app.api.discovery_routes import router as discovery_router
from app.api.scan_routes import router as scan_router
from app.tools.routes import router as tools_router
from pathlib import Path
from app.core.paths import data_root
router.include_router(catalog_router)
router.include_router(job_router)
router.include_router(media_router)
router.include_router(comick_router)
router.include_router(discovery_router)
router.include_router(scan_router)
router.include_router(tools_router)


def _duplicate_key(record_type: str, row: dict) -> tuple | None:
    """Return conservative identity scopes for records sharing an exact title."""
    title = row.get("title") or row.get("english_title") or row.get("original_title")
    if not isinstance(title, str) or not title.strip():
        return None
    normalized = re.sub(r"[^\w]+", " ", title.casefold()).strip()
    if len(normalized) < 3:
        return None
    if record_type == "series":
        return (record_type, row.get("content_kind"), normalized)
    if record_type == "seasons":
        return (record_type, row.get("series_id"), normalized)
    if record_type == "episodes":
        return (record_type, row.get("series_id"), row.get("season_number"), row.get("episode_type", "regular"), normalized)
    if record_type == "chapters":
        return (record_type, row.get("series_id"), row.get("language"), normalized)
    return None


@router.get("/duplicates", tags=["catalog"])
def duplicate_report(request: Request, page: int = 1, page_size: int = 50) -> dict:
    """Report exact-title duplicate candidates. This endpoint is strictly read-only."""
    page = max(1, page)
    page_size = max(1, min(page_size, 100))
    db = request.app.state.database
    buckets: dict[tuple, list[dict]] = {}
    scanned = []
    for record_type in ("series", "seasons", "chapters", "episodes"):
        query = {"archived": {"$ne": True}}
        count = db[record_type].count_documents(query)
        limit = 20000
        for row in db[record_type].find(query).limit(limit):
            key = _duplicate_key(record_type, row)
            if key is not None:
                buckets.setdefault(key, []).append((record_type, row))
        scanned.append({"record_type": record_type, "records": min(count, limit),
                        "total_records": count, "complete": count <= limit})
    groups = []
    for key, rows in buckets.items():
        if len(rows) < 2:
            continue
        items = []
        for record_type, row in rows:
            parent = db.series.find_one({"_id": row.get("series_id")}) if record_type != "series" else None
            items.append({
                "id": str(row.get("_id")), "record_type": record_type,
                "title": row.get("title") or row.get("english_title") or row.get("original_title"),
                "content_kind": row.get("content_kind"), "series_id": row.get("series_id"),
                "series_title": parent.get("title") if parent else None,
                "number": row.get("episode_number") if record_type == "episodes" else row.get("number") if record_type == "chapters" else row.get("season_number") if record_type == "seasons" else None,
                "language": row.get("language"), "archived": bool(row.get("archived")),
            })
        groups.append({"record_type": key[0], "normalized_title": key[-1],
                       "candidate_basis": "exact normalized title within matching catalog scope",
                       "items": items})
    groups.sort(key=lambda group: (group["record_type"], group["normalized_title"]))
    total = len(groups)
    offset = (page - 1) * page_size
    return {"items": groups[offset:offset + page_size], "page": page, "page_size": page_size, "total": total,
            "scanned": scanned, "scan_complete": all(item["complete"] for item in scanned),
            "note": "Candidates require owner review. No records were changed."}


@router.get("/security/csrf", tags=["security"])
def get_csrf_token(request: Request, response: Response) -> dict:
    """Issue a short-lived double-submit token for same-origin browser mutations."""
    from app.core.security import new_csrf_token, set_csrf_cookie

    token = new_csrf_token()
    set_csrf_cookie(response, request, token)
    return {"csrf_token": token}


@router.get("/health", tags=["health"])
def api_health(request: Request) -> dict:
    sqlite_ok = request.app.state.database.health()
    return {
        "status": "ok" if sqlite_ok else "degraded",
        "services": {"database": "sqlite" if sqlite_ok else "unavailable", "job_queue": "sqlite"},
    }


@router.get("/local/status", tags=["local status"])
def local_status(request: Request) -> dict:
    jobs = request.app.state.database["jobs"]
    root = data_root(request.app.state.settings.catalogdesk_data_dir or None)
    usage = 0
    for item in (root / "storage").rglob("*"):
        if item.is_file():
            try:
                usage += item.stat().st_size
            except OSError:
                pass
    source = request.app.state.database["source_status"].find_one(
        {}, {"source_id": 1, "last_successful_request": 1}, sort=[("last_successful_request", -1)])
    if source:
        source.pop("_id", None)
    from datetime import UTC, datetime, timedelta
    worker = request.app.state.database["local_worker_status"].find_one({"_id": "local"}) or {}
    seen = worker.get("last_seen")
    if seen and seen.tzinfo is None:
        seen = seen.replace(tzinfo=UTC)
    worker_running = bool(worker.get("active") and seen and seen > datetime.now(UTC) - timedelta(seconds=30))
    return {
        "application": "ok",
        "database": "sqlite" if request.app.state.database.health() else "unavailable",
        "worker": {"status": "running" if worker_running else "offline", "last_seen": seen},
        "job_queue": {state: jobs.count_documents({"state": state}) for state in
                      ("pending", "running", "completed", "failed", "cancelled")},
        "storage": {"path": str(root / "storage"), "bytes": usage,
                    "limit_gb": request.app.state.settings.local_storage_limit_gb},
        "last_backup": max((p.stat().st_mtime for p in (root / "backups").glob("*")), default=None),
        "last_provider_sync": source,
    }


@router.get("/sources", tags=["sources"])
def list_sources(request: Request) -> list[dict]:
    from app.connectors.anime.imdb.licensing import get_imdb_status
    comick = request.app.state.database["comick_connections"].find_one({"_id": "local-owner"})
    source_status = request.app.state.database["source_status"]
    mangadex = (source_status.find_one({"source_id": "mangadex", "mode": "chapter_import"})
                or source_status.find_one({"source_id": "mangadex", "mode": "chapter_list"})
                or source_status.find_one({"source_id": "mangadex", "mode": "title_search"}) or {})
    return [imdb_status(request), {"provider": "MangaDex", "category": "manga and chapter metadata",
        "status": mangadex.get("status", "available_not_checked"),
        "integration": "public MangaDex API v5; read-only metadata",
        "capabilities": ["catalog.search", "catalog.title", "catalog.chapters"],
        "last_successful_request": mangadex.get("last_successful_request"),
        "last_failed_request": mangadex.get("last_failed_request"),
        "returned_record_count": mangadex.get("returned_record_count", 0),
        "coverage_status": mangadex.get("coverage_status", "not_checked"),
        "pagination_status": mangadex.get("pagination_status", "not_checked"),
        "error_details": mangadex.get("error_details"),
        "manage_url": "/sources"}, {"provider": "ComicK", "category": "manga, comics and anime",
        "status": comick.get("status", "connected") if comick else ("not_configured" if not request.app.state.settings.comick_client_id else "not_connected"),
        "integration": "official OAuth 2.0 Library API", "manage_url": "/connections/comick"}]


@router.get("/sources/imdb", tags=["sources"])
def imdb_source_status(request: Request) -> dict:
    return imdb_status(request)


def imdb_status(request: Request) -> dict:
    from app.connectors.anime.imdb.licensing import get_imdb_status

    status = get_imdb_status(request.app.state.settings).to_dict()
    collection = request.app.state.database["source_status"]
    monitors = {mode: collection.find_one({"source_id": "imdb", "mode": mode}) for mode in ("bulk", "graphql")}
    status["modes"] = {mode: {key: ("Request failed; inspect protected server logs." if key == "error_details" and monitor.get(key) else monitor.get(key)) for key in (
        "status", "coverage_status", "pagination_status", "returned_record_count",
        "last_successful_request", "last_failed_request", "error_details", "field_coverage")}
        for mode, monitor in monitors.items() if monitor}
    monitor = max((item for item in monitors.values() if item),
                  key=lambda item: item.get("last_successful_request") or item.get("last_failed_request") or "",
                  default=None)
    if monitor:
        for key in ("last_successful_request", "last_failed_request", "pagination_status", "returned_record_count", "coverage_status", "field_coverage"):
            if key in monitor:
                status[key] = monitor[key]
        status["error_details"] = "Request failed; inspect protected server logs." if monitor.get("error_details") else None
    return status


@router.get("/search", tags=["search"])
def universal_search(request: Request, q: str, source: str = "imdb", limit: int = 25,
                     media_type: str = "manga") -> dict:
    """Search enabled source adapters and report failed or unavailable providers separately."""
    from app.connectors.anime.imdb.connector import IMDbConnector
    from app.connectors.anime.imdb.graphql import validate_tconst
    from app.connectors.anime.imdb.licensing import bulk_mode_ready, graphql_mode_ready
    from app.connectors.anime.imdb.repository import search_private_imdb_records
    from app.connectors.comick.client import CONNECTION_ID, ComicKAPIError
    from app.connectors.manga.mangadex.client import MangaDexAPIError
    from app.connectors.manga.mangadex.normalize import normalize_manga as normalize_mangadex
    from app.providers.registry import provider_adapter

    q = q.strip()
    if len(q) < 2:
        return {"query": q, "results": [], "sources_checked": [], "sources_not_checked": [], "errors": []}
    if source not in {"imdb", "comick", "mangadex", "all"}:
        return {"query": q, "results": [], "sources_checked": [], "sources_not_checked": [source],
                "errors": [{"source": source, "detail": "Source is not registered."}]}
    if media_type not in {"manga", "anime"}:
        raise HTTPException(422, "media_type must be manga or anime")
    limit = max(1, min(limit, 100))
    settings = request.app.state.settings
    db = request.app.state.database
    results: dict[str, dict] = {}
    checked: list[str] = []
    not_checked: list[str] = []
    errors: list[dict] = []

    if source in {"imdb", "all"}:
        bulk_enabled, _ = bulk_mode_ready(settings)
        graphql_enabled, _ = graphql_mode_ready(settings)
        if bulk_enabled:
            try:
                rows = search_private_imdb_records(db, q, limit)
                monitor = db["source_status"].find_one({"source_id": "imdb", "mode": "bulk"}) or {}
                if monitor.get("status") == "success" and monitor.get("coverage_status") == "complete":
                    checked.append("imdb_bulk")
                else:
                    errors.append({"source": "imdb_bulk", "detail": "Imported IMDb data is not known to have complete coverage."})
                    not_checked.append("imdb_bulk")
                for row in rows:
                    results[row["tconst"]] = {"source": "imdb_bulk", **row}
            except Exception as exc:
                logger.error("imdb_bulk_search_failed", error_type=type(exc).__name__)
                errors.append({"source": "imdb_bulk", "detail": "IMDb bulk search failed; check source monitoring."})
                not_checked.append("imdb_bulk")
        tconst_query = re.fullmatch(r"tt\d+", q)
        if graphql_enabled and tconst_query:
            source_status = db["source_status"]
            try:
                title = IMDbConnector(settings).graphql().get_title_by_id(validate_tconst(q))
                checked.append("imdb_graphql")
                checked_at = datetime.now(UTC).isoformat()
                source_status.update_one({"source_id": "imdb", "mode": "graphql"}, {"$set": {
                    "source_id": "imdb", "mode": "graphql", "status": "success", "coverage_status": "single_lookup",
                    "pagination_status": "not_applicable", "returned_record_count": 1 if title else 0,
                    "last_successful_request": checked_at, "last_failed_request": None, "error_details": None}}, upsert=True)
                if title:
                    results.setdefault(q, {"source": "imdb_graphql", "tconst": q, "title": title,
                                           "provenance": {"provider": "IMDb Graph API", "provider_id": q}})
            except Exception:
                logger.error("imdb_graphql_search_failed", error_type="provider_error")
                errors.append({"source": "imdb_graphql", "detail": "IMDb GraphQL search failed; check source monitoring."})
                not_checked.append("imdb_graphql")
                source_status.update_one({"source_id": "imdb", "mode": "graphql"}, {"$set": {
                    "source_id": "imdb", "mode": "graphql", "status": "failed",
                    "last_failed_request": datetime.now(UTC).isoformat(), "error_details": "IMDb GraphQL request failed."}}, upsert=True)
        elif graphql_enabled:
            not_checked.append("imdb_graphql")
        if not bulk_enabled and not (graphql_enabled and tconst_query):
            not_checked.append("imdb")

    if source in {"comick", "all"}:
        connection = db["comick_connections"].find_one({"_id": CONNECTION_ID})
        if not settings.comick_client_id.strip() or not connection:
            not_checked.append("comick")
            errors.append({"source": "comick", "detail": "ComicK is not connected with the documented library:read permission."})
        elif "library:read" not in connection.get("granted_scopes", []):
            not_checked.append("comick")
            errors.append({"source": "comick", "detail": "Reconnect ComicK and grant library:read before searching its catalog."})
        else:
            try:
                adapter = provider_adapter("comick", settings, db)
                rows = adapter.search_titles(q, media_type, min(limit, 20))
                checked.append("comick")
                source_status = db["source_status"]
                source_status.update_one({"source_id": "comick", "mode": "catalog_search"}, {"$set": {
                    "source_id": "comick", "mode": "catalog_search", "status": "success",
                    "coverage_status": "bounded_search", "pagination_status": "not_applicable",
                    "returned_record_count": len(rows), "last_successful_request": datetime.now(UTC).isoformat(),
                    "last_failed_request": None, "error_details": None}}, upsert=True)
                for row in rows:
                    hid = row.get("hid")
                    if not isinstance(hid, str) or not hid:
                        continue
                    title = row.get("title") if isinstance(row.get("title"), str) else None
                    titles = row.get("titles") if isinstance(row.get("titles"), list) else []
                    title = title or next((item.get("title") for item in titles
                                           if isinstance(item, dict) and item.get("is_default") and item.get("title")), None)
                    title = title or next((item.get("title") for item in titles
                                           if isinstance(item, dict) and item.get("title")), hid)
                    results[f"comick:{hid}"] = {"source": "comick_catalog", "provider": "comick",
                        "provider_record_id": hid, "source_title": title, "original_title": row.get("original_title"),
                        "alternate_titles": titles, "description": row.get("description"),
                        "cover_image": row.get("cover_url"), "release_year": row.get("year"),
                        "content_kind": "anime" if media_type == "anime" else "manga",
                        "media_type": media_type, "source_url": row.get("url"), "source_record": row,
                        "provenance": {"provider": "ComicK", "provider_id": hid,
                                       "observed_at": datetime.now(UTC).isoformat()}}
            except ComicKAPIError as exc:
                not_checked.append("comick")
                detail = "ComicK denied the request or requires reconnecting." if exc.status_code in {401, 403} else "ComicK search failed; check source monitoring and retry later."
                errors.append({"source": "comick", "detail": detail})
                db["source_status"].update_one({"source_id": "comick", "mode": "catalog_search"}, {"$set": {
                    "source_id": "comick", "mode": "catalog_search", "status": "failed",
                    "last_failed_request": datetime.now(UTC).isoformat(), "error_details": detail}}, upsert=True)
            except Exception as exc:
                logger.error("comick_catalog_search_failed", error_type=type(exc).__name__)
                not_checked.append("comick")
                errors.append({"source": "comick", "detail": "ComicK search failed; check source monitoring and retry later."})

    if source in {"mangadex", "all"}:
        if media_type != "manga":
            not_checked.append("mangadex")
            errors.append({"source": "mangadex", "detail": "MangaDex provides manga and chapter metadata; it does not provide anime episode listings."})
        else:
            try:
                adapter = provider_adapter("mangadex", settings, db)
                rows = adapter.search_titles(q, "manga", min(limit, 20))
                checked.append("mangadex")
                observed = datetime.now(UTC).isoformat()
                db["source_status"].update_one({"source_id": "mangadex", "mode": "title_search"}, {"$set": {
                    "source_id": "mangadex", "mode": "title_search", "status": "success",
                    "coverage_status": "bounded_search", "pagination_status": "not_applicable",
                    "returned_record_count": len(rows), "last_successful_request": observed,
                    "last_failed_request": None, "error_details": None}}, upsert=True)
                for row in rows:
                    try:
                        values, raw = normalize_mangadex(row)
                    except (ValueError, ValidationError):
                        continue
                    external_id = values["external_ids"][0]["external_id"]
                    linked = db.external_ids.find_one({"provider": "mangadex", "external_id": external_id,
                                                       "record_type": "series"})
                    results[f"mangadex:{external_id}"] = {
                        "source": "mangadex_catalog", "provider": "mangadex",
                        "provider_record_id": external_id, "source_title": values["title"],
                        "original_title": values["original_title"], "english_title": values["english_title"],
                        "alternate_titles": values["aliases"], "description": values["description"],
                        "author": values["author"], "artist": values["artist"], "genres": values["genres"],
                        "release_year": values["release_year"], "content_kind": "manga", "media_type": "manga",
                        "source_url": values["source_links"][0], "source_record": raw["manga"],
                        "catalog_series_id": linked.get("record_id") if linked else None,
                        "provenance": {"provider": "MangaDex", "provider_id": external_id, "observed_at": observed},
                    }
            except MangaDexAPIError as exc:
                detail = str(exc)
                errors.append({"source": "mangadex", "detail": detail})
                not_checked.append("mangadex")
                db["source_status"].update_one({"source_id": "mangadex", "mode": "title_search"}, {"$set": {
                    "source_id": "mangadex", "mode": "title_search", "status": "failed",
                    "last_failed_request": datetime.now(UTC).isoformat(), "error_details": detail}}, upsert=True)
                logger.warning("mangadex_title_search_failed", status_code=exc.status_code)
            except Exception as exc:
                errors.append({"source": "mangadex", "detail": "MangaDex search failed; check source monitoring and retry."})
                not_checked.append("mangadex")
                logger.error("mangadex_title_search_failed", error_type=type(exc).__name__)

    return {"query": q, "results": list(results.values())[:limit],
            "sources_checked": checked, "sources_not_checked": list(dict.fromkeys(not_checked)), "errors": errors}


@router.get("/reconciliation/imdb/{tconst}/preview", tags=["reconciliation"])
def imdb_reconciliation_preview(request: Request, tconst: str) -> dict:
    from app.connectors.anime.imdb.licensing import bulk_mode_ready
    from app.connectors.anime.imdb.datasets import IMDbEpisode
    from app.connectors.anime.imdb.graphql import validate_tconst
    from app.connectors.anime.imdb.reconciliation import (
        CatalogAnimeEpisode, EpisodeMatch, ReconciliationIssue, match_imdb_episode,
        propose_missing_metadata, reconcile_episode,
    )

    try:
        validate_tconst(tconst)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    enabled, reason = bulk_mode_ready(request.app.state.settings)
    if not enabled:
        raise HTTPException(status_code=403, detail=reason or "IMDb bulk connector disabled")
    database = request.app.state.database
    source_status = database["source_status"].find_one({"source_id":"imdb", "mode":"bulk"}) or {}
    complete = source_status.get("status") == "success" and source_status.get("coverage_status") == "complete"
    pagination_complete = source_status.get("pagination_status") == "complete"
    document = database["imdb_source_records"].find_one(
        {"tconst":tconst, "record_type":"episode"}, sort=[("observed_at", -1)])
    provenance = {"provider":"IMDb", "provider_id":tconst,
                  "observed_at":document.get("observed_at") if document else source_status.get("last_successful_request")}
    if document is None:
        issue = ReconciliationIssue("source_check_incomplete" if not (complete and pagination_complete) else "imdb_observation_not_found",
                                    tconst, None, provenance=provenance)
        return {"tconst":tconst, "matched":False, "source_check_complete":complete and pagination_complete,
                "issues":[issue.__dict__], "proposal":None, "persisted":False}
    source = IMDbEpisode(
        tconst=document["tconst"], parent_tconst=document["parent_tconst"],
        parent_title=document.get("parent_title"), parent_original_title=document.get("parent_original_title"),
        parent_alternate_titles=tuple(document.get("parent_alternate_titles", [])),
        source_title=document["source_title"], original_title=document.get("original_title", ""),
        alternate_titles=tuple(document.get("alternate_titles", [])),
        source_runtime_minutes=document.get("source_runtime_minutes"), release_year=document.get("release_year"),
        genres=tuple(document.get("genres", [])), season_number=document.get("season_number"),
        episode_number=document.get("episode_number"), rating=document.get("rating"), vote_count=document.get("vote_count"),
        directors=tuple(document.get("directors", [])), writers=tuple(document.get("writers", [])),
        principals=tuple(document.get("principals", [])), field_provenance=document.get("field_provenance", {}),
        provenance=document.get("provenance", provenance), anime_match_status=document.get("anime_match_status", "unverified"))
    catalog_records = []
    for episode_doc in database["episodes"].find({"archived": {"$ne": True}}):
        series_doc = database["series"].find_one({"_id": episode_doc.get("series_id")})
        if not series_doc:
            continue
        source_ids = {item["provider"]: item["external_id"] for item in database["external_ids"].find({"record_type": "series", "record_id": series_doc["_id"]})}
        episode_ids = {item["provider"]: item["external_id"] for item in database["external_ids"].find({"record_type": "episodes", "record_id": episode_doc["_id"]})}
        verified = frozenset(p for p in source_ids if p in {"anilist", "mal", "anidb"})
        if "imdb" in episode_ids and episode_ids["imdb"] != source.tconst:
            continue
        catalog_records.append(CatalogAnimeEpisode(
            catalog_episode_id=episode_doc["_id"], catalog_series_id=series_doc["_id"],
            episode_title=episode_doc.get("title"), season_number=episode_doc.get("season_number"),
            episode_number=int(episode_doc["episode_number"]) if str(episode_doc.get("episode_number", "")).isdigit() else None,
            runtime_minutes=episode_doc.get("runtime_minutes"), aliases=tuple(a["title"] for a in episode_doc.get("aliases", [])),
            series_original_title=series_doc.get("original_title"),
            series_aliases=tuple(a.get("title", "") for a in series_doc.get("aliases", [])),
            series_external_ids=source_ids, episode_external_ids=episode_ids, verified_anime_by=verified,
            manual_title_verified="title" in episode_doc.get("verified_fields", []),
            manual_runtime_verified="runtime_minutes" in episode_doc.get("verified_fields", [])))
    match = match_imdb_episode(source, catalog_records)
    matched_record = next((item for item in catalog_records if item.catalog_episode_id == match.catalog_episode_id), None)
    if matched_record or match.duplicate_catalog_ids or not complete or not pagination_complete:
        issues = reconcile_episode(source, match, matched_record,
                                   source_check_succeeded=complete, pagination_complete=pagination_complete)
    else:
        issues = [ReconciliationIssue("unresolved_imdb_match", tconst, None,
                                      provenance=source.provenance)]
    proposal = propose_missing_metadata(source, matched_record) if matched_record else None
    return {"tconst":tconst, "match":match.__dict__, "matched":matched_record is not None,
            "source_check_complete":complete and pagination_complete,
            "issues":[issue.__dict__ for issue in issues], "proposal":proposal, "persisted":False}


