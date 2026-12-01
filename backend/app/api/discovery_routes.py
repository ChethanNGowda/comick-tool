"""Read-only ComicK source discovery and explicitly selected local catalog imports."""

from datetime import UTC, datetime
import re
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, ValidationError

from app.connectors.comick.client import CONNECTION_ID, ComicKAPIError
from app.connectors.manga.mangadex.client import MangaDexAPIError
from app.connectors.manga.mangadex.normalize import normalize_chapter, normalize_manga
from app.database.catalog import create_record
from app.providers.registry import provider_adapter
from app.schemas.catalog import ChapterCreate, SeriesCreate

router = APIRouter(prefix="/discovery", tags=["provider discovery"])


class ComicKImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    media_type: Literal["manga", "anime"]


class MangaDexImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content_kind: Literal["manga", "manhwa", "manhua", "webtoon", "comic", "graphic_novel", "light_novel", "one_shot", "doujinshi"] = "manga"


class MangaDexChapterImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    language: str = "en"


def _normalized_series(remote: dict, hid: str, media_type: str) -> dict:
    row = remote.get("data", remote) if isinstance(remote, dict) else {}
    if not isinstance(row, dict):
        raise HTTPException(502, "ComicK returned invalid title metadata.")
    titles = row.get("titles") if isinstance(row.get("titles"), list) else []
    title = row.get("title") if isinstance(row.get("title"), str) else None
    title = title or next((item.get("title") for item in titles if isinstance(item, dict)
                           and item.get("is_default") and isinstance(item.get("title"), str)), None)
    title = title or next((item.get("title") for item in titles if isinstance(item, dict)
                           and isinstance(item.get("title"), str)), None)
    if not title:
        raise HTTPException(422, "ComicK title metadata did not include a usable title.")
    aliases = []
    for item in titles:
        if not isinstance(item, dict) or not isinstance(item.get("title"), str) or item["title"] == title:
            continue
        aliases.append({"title": item["title"], "language": item.get("lang"), "kind": "alternate"})
    english = next((item.get("title") for item in titles if isinstance(item, dict)
                    and item.get("lang") == "en" and isinstance(item.get("title"), str)), None)
    raw_year = row.get("year")
    year = raw_year if isinstance(raw_year, int) and 0 <= raw_year <= 3000 else None
    genres = row.get("genres") if isinstance(row.get("genres"), list) else []
    genres = [item if isinstance(item, str) else item.get("name") for item in genres
              if isinstance(item, str) or isinstance(item, dict) and isinstance(item.get("name"), str)]
    observed = datetime.now(UTC).isoformat()
    return SeriesCreate.model_validate({
        "title": title,
        "original_title": row.get("original_title") if isinstance(row.get("original_title"), str) else None,
        "english_title": english,
        "aliases": aliases,
        "content_kind": "anime" if media_type == "anime" else "manga",
        "genres": genres,
        "description": row.get("description") if isinstance(row.get("description"), str) else None,
        "release_year": year,
        "cover_image": row.get("cover_url") if isinstance(row.get("cover_url"), str) else None,
        "external_ids": [{"provider": "comick", "external_id": hid}],
        "source_links": [row["url"]] if isinstance(row.get("url"), str) else [],
        "provenance": {"provider": "ComicK", "provider_id": hid, "observed_at": observed},
    }).model_dump(mode="json")


@router.post("/comick/{hid}/import", status_code=201)
def import_comick_title(hid: str, body: ComicKImportRequest, request: Request) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", hid):
        raise HTTPException(422, "ComicK HID must be an opaque 1–64 character identifier.")
    settings = request.app.state.settings
    db = request.app.state.database
    if not settings.comick_client_id.strip():
        raise HTTPException(503, "ComicK is not configured.")
    connection = db["comick_connections"].find_one({"_id": CONNECTION_ID})
    if not connection or "library:read" not in connection.get("granted_scopes", []):
        raise HTTPException(403, "Connect ComicK and grant library:read before importing provider metadata.")
    try:
        provider = provider_adapter("comick", settings, db)
        remote = provider.title(hid)
        try:
            values = _normalized_series(remote, hid, body.media_type)
        except ValidationError as exc:
            raise HTTPException(502, "ComicK title metadata did not match CatalogDesk's import schema; no record was created.") from exc
        with db.transaction():
            created = create_record(db, "series", values)
            observation = {"provider": "comick", "provider_record_id": hid,
                "record_type": "series", "record_id": created["id"],
                "values": remote.get("data", remote) if isinstance(remote, dict) else {},
                "observed_at": datetime.now(UTC)}
            saved_observation = db["metadata_sources"].insert_one(observation)
            observation_id = str(saved_observation.inserted_id)
        return {"item": created, "source_observation_id": observation_id,
                "source": "comick", "imported": True}
    except HTTPException:
        raise
    except ComicKAPIError as exc:
        if exc.status_code == 404:
            raise HTTPException(404, "ComicK no longer has this title available.") from exc
        if exc.status_code in {401, 403}:
            raise HTTPException(exc.status_code, "ComicK denied the title read. Reconnect and check the library:read grant.") from exc
        if exc.status_code == 429:
            raise HTTPException(429, "ComicK rate limit reached. Wait before retrying the import.") from exc
        raise HTTPException(502, "ComicK title metadata could not be retrieved; no catalog record was created.") from exc


def _record_mangadex_status(db, mode: str, *, status: str, coverage: str | None = None,
                            pagination: str | None = None, count: int | None = None,
                            error: str | None = None) -> None:
    now = datetime.now(UTC).isoformat()
    values = {"source_id": "mangadex", "mode": mode, "status": status,
              "last_checked": now, "error_details": error}
    if status in {"success", "incomplete"}:
        values["last_successful_request"] = now
        if status == "success":
            values["last_failed_request"] = None
    elif status == "failed":
        values["last_failed_request"] = now
    if coverage is not None:
        values["coverage_status"] = coverage
    if pagination is not None:
        values["pagination_status"] = pagination
    if count is not None:
        values["returned_record_count"] = count
    db.source_status.update_one({"source_id": "mangadex", "mode": mode}, {"$set": values}, upsert=True)


def _mangadex_failure(exc: MangaDexAPIError) -> HTTPException:
    if exc.status_code == 404:
        return HTTPException(404, str(exc))
    if exc.status_code == 429:
        headers = {"Retry-After": exc.retry_after} if exc.retry_after else None
        return HTTPException(429, str(exc), headers=headers)
    if exc.status_code in {400, 401, 403}:
        return HTTPException(exc.status_code, str(exc))
    return HTTPException(502, str(exc))


@router.post("/mangadex/{manga_id}/import", status_code=201)
def import_mangadex_title(manga_id: str, body: MangaDexImportRequest, request: Request) -> dict:
    """Import one explicitly selected MangaDex title without changing existing records."""
    from app.providers.registry import provider_adapter

    db = request.app.state.database
    provider = provider_adapter("mangadex", request.app.state.settings, db)
    try:
        source = provider.title(manga_id)
        values, source_values = normalize_manga(source, body.content_kind)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except MangaDexAPIError as exc:
        _record_mangadex_status(db, "title_import", status="failed", error=str(exc))
        raise _mangadex_failure(exc) from exc

    observed = datetime.now(UTC)
    with db.transaction():
        linked = db.external_ids.find_one({"provider": "mangadex", "external_id": manga_id})
        if linked:
            if linked.get("record_type") != "series":
                raise HTTPException(409, "This MangaDex ID is already assigned to a non-series record.")
            record = db.series.find_one({"_id": linked.get("record_id")})
            if not record:
                raise HTTPException(409, "MangaDex ID points to a missing local series record.")
            item = {**record, "id": str(record.pop("_id"))}
            imported = False
        else:
            try:
                item = create_record(db, "series", values)
                imported = True
            except HTTPException:
                raise
            except Exception as exc:
                raise HTTPException(409, "MangaDex series could not be added without a catalog conflict.") from exc
        observation = {"provider": "mangadex", "provider_record_id": manga_id,
                       "record_type": "series", "record_id": item["id"],
                       "values": source_values, "observed_at": observed}
        saved = db.metadata_sources.insert_one(observation)
        _record_mangadex_status(db, "title_import", status="success", coverage="single_record",
                                pagination="not_applicable", count=1)
    return {"item": item, "source_observation_id": str(saved.inserted_id),
            "source": "mangadex", "imported": imported}


@router.get("/mangadex/{manga_id}/chapters")
def mangadex_chapter_preview(manga_id: str, request: Request, language: str = "en") -> dict:
    """Fetch a bounded, paginated chapter metadata listing; never retrieves chapter media."""
    from app.providers.registry import provider_adapter

    db = request.app.state.database
    provider = provider_adapter("mangadex", request.app.state.settings, db)
    try:
        result = provider.chapters(manga_id, language)
        items = [normalize_chapter(row) for row in result["items"]]
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except MangaDexAPIError as exc:
        _record_mangadex_status(db, "chapter_list", status="failed", error=str(exc))
        raise _mangadex_failure(exc) from exc
    _record_mangadex_status(db, "chapter_list", status="success" if result["complete"] else "incomplete",
                            coverage=result["coverage_status"], pagination=result["pagination_status"], count=len(items))
    return {**{key: value for key, value in result.items() if key != "items"}, "items": items,
            "provider": "mangadex", "manga_id": manga_id}


@router.post("/mangadex/{manga_id}/chapters/import")
def import_mangadex_chapters(manga_id: str, body: MangaDexChapterImportRequest, request: Request) -> dict:
    """Import metadata for a selected language. Canonical fields are never overwritten."""
    from app.providers.registry import provider_adapter

    db = request.app.state.database
    linked = db.external_ids.find_one({"provider": "mangadex", "external_id": manga_id,
                                      "record_type": "series"})
    if not linked:
        raise HTTPException(404, "Import this MangaDex title into the local catalog before importing its chapters.")
    series_id = linked["record_id"]
    provider = provider_adapter("mangadex", request.app.state.settings, db)
    try:
        result = provider.chapters(manga_id, body.language)
        normalized = [normalize_chapter(row) for row in result["items"]]
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except MangaDexAPIError as exc:
        _record_mangadex_status(db, "chapter_import", status="failed", error=str(exc))
        raise _mangadex_failure(exc) from exc

    groups: dict[tuple[str, str | None], list[dict]] = {}
    for row in normalized:
        groups.setdefault((row["number"], row["language"]), []).append(row)

    created = linked_count = already_linked = alternate_titles = 0
    observations = 0
    observed = datetime.now(UTC)
    with db.transaction():
        for (number, language), rows in groups.items():
            existing_rows = [db.external_ids.find_one({"provider": "mangadex", "external_id": row["provider_record_id"]}) for row in rows]
            existing_ids = {item["record_id"] for item in existing_rows if item}
            if len(existing_ids) > 1:
                raise HTTPException(409, "MangaDex duplicate chapter IDs already point to different local records; review the conflict first.")
            target_id = next(iter(existing_ids), None)
            chapter = db.chapters.find_one({"_id": target_id}) if target_id else None
            if chapter and chapter.get("series_id") != series_id:
                raise HTTPException(409, "A MangaDex chapter ID is already linked to another local series.")
            if chapter is None:
                chapter = db.chapters.find_one({"series_id": series_id, "number": number, "language": language,
                                                "archived": {"$ne": True}})
            primary = rows[0]
            if chapter is None:
                source_ids = [{"provider": "mangadex", "external_id": source_id}
                              for source_id in dict.fromkeys(row["provider_record_id"] for row in rows)]
                values = ChapterCreate.model_validate({
                    "series_id": series_id, "number": number, "volume": primary["volume"],
                    "title": primary["title"], "language": language,
                    "page_count": primary["page_count"], "publication_date": primary["publication_date"],
                    "chapter_type": primary["chapter_type"], "external_ids": source_ids,
                    "provenance": {"provider": "MangaDex", "provider_id": primary["provider_record_id"],
                                   "observed_at": observed.isoformat()},
                }).model_dump(mode="json")
                item = create_record(db, "chapters", values)
                target_id = item["id"]
                newly_created = True
                created += 1
            else:
                target_id = str(chapter["_id"])
                newly_created = False
                linked_count += 1

            current_title = chapter.get("title") if chapter else primary["title"]
            for row, source_id in zip(rows, existing_rows):
                if source_id:
                    if source_id["record_id"] != target_id:
                        raise HTTPException(409, "A MangaDex source ID conflicts with the selected local chapter.")
                    already_linked += 1
                else:
                    if not newly_created:
                        db.external_ids.insert_one({"provider": "mangadex", "external_id": row["provider_record_id"],
                                                    "record_type": "chapters", "record_id": target_id})
                title = row["title"]
                if title and current_title and title.casefold() != current_title.casefold():
                    norm = re.sub(r"[^\w]+", " ", title.casefold()).strip()
                    if not db.aliases.find_one({"record_type": "chapters", "record_id": target_id, "normalized": norm}):
                        db.aliases.insert_one({"title": title, "language": language, "kind": "alternate",
                                               "normalized": norm, "record_type": "chapters", "record_id": target_id})
                        alternate_titles += 1
                db.metadata_sources.insert_one({"provider": "mangadex", "provider_record_id": row["provider_record_id"],
                    "record_type": "chapters", "record_id": target_id, "values": row["source_record"],
                    "observed_at": observed})
                observations += 1

        status = "success" if result["complete"] else "incomplete"
        _record_mangadex_status(db, "chapter_import", status=status, coverage=result["coverage_status"],
                                pagination=result["pagination_status"], count=len(normalized))
    return {"provider": "mangadex", "series_id": series_id, "language": body.language,
            "complete": result["complete"], "pagination_status": result["pagination_status"],
            "source_total": result["total"], "source_records": len(normalized),
            "chapters_created": created, "chapters_linked": linked_count,
            "source_ids_already_linked": already_linked, "alternate_titles_added": alternate_titles,
            "source_observations_saved": observations}
