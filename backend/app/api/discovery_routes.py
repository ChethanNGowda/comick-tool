"""Read-only ComicK source discovery and explicitly selected local catalog imports."""

from datetime import UTC, datetime
import re
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, ValidationError

from app.connectors.comick.client import CONNECTION_ID, ComicKAPIError
from app.database.catalog import create_record
from app.providers.registry import provider_adapter
from app.schemas.catalog import SeriesCreate

router = APIRouter(prefix="/discovery", tags=["provider discovery"])


class ComicKImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    media_type: Literal["manga", "anime"]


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
