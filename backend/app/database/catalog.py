from datetime import UTC, datetime
from functools import wraps
from typing import Any
from uuid import uuid4
import re

from fastapi import HTTPException
from app.database.sqlite import ASCENDING, DESCENDING, DuplicateKeyError


COLLECTIONS = ("series", "seasons", "chapters", "episodes", "external_ids", "aliases", "metadata_sources", "source_status", "scan_manifests", "tool_previews", "tool_run_history", "audit_logs", "schema_migrations")


def _atomic(function):
    @wraps(function)
    def wrapped(db, *args, **kwargs):
        with db.transaction():
            return function(db, *args, **kwargs)
    return wrapped


def ensure_catalog_indexes(db) -> None:
    db.series.create_index([("title", ASCENDING)])
    db.series.create_index([("content_kind", ASCENDING), ("title", ASCENDING)])
    db.series.create_index([("content_kind", ASCENDING), ("normalized_title", ASCENDING)], unique=True, sparse=True)
    db.seasons.create_index([("series_id", ASCENDING), ("season_number", ASCENDING)], unique=True)
    db.chapters.create_index([("series_id", ASCENDING), ("number", ASCENDING), ("language", ASCENDING)], unique=True)
    db.episodes.create_index([("series_id", ASCENDING), ("season_number", ASCENDING), ("episode_number", ASCENDING), ("episode_type", ASCENDING)], unique=True)
    db.external_ids.create_index([("provider", ASCENDING), ("external_id", ASCENDING)], unique=True)
    db.external_ids.create_index([("record_type", ASCENDING), ("record_id", ASCENDING)])
    db.metadata_sources.create_index([("provider", ASCENDING), ("provider_record_id", ASCENDING), ("observed_at", DESCENDING)])
    db.audit_logs.create_index([("record_type", ASCENDING), ("record_id", ASCENDING), ("at", DESCENDING)])
    db.media_assets.create_index([("record_type", ASCENDING), ("record_id", ASCENDING), ("created_at", DESCENDING)])
    db.scan_manifests.create_index([("chapter_id", ASCENDING), ("edition", ASCENDING), ("language", ASCENDING), ("observed_at", DESCENDING)])
    db.scan_manifests.create_index([("series_id", ASCENDING), ("observed_at", DESCENDING)])
    db.tool_previews.create_index([("tool_id", ASCENDING), ("expires_at", ASCENDING), ("used_at", ASCENDING)])
    db.tool_run_history.create_index([("tool_id", ASCENDING), ("created_at", DESCENDING)])
    db.aliases.create_index([("normalized", ASCENDING), ("record_type", ASCENDING)])
    from app.jobs.queue import ensure_job_indexes
    ensure_job_indexes(db)
    db.schema_migrations.update_one({"version": 3}, {"$setOnInsert": {"version": 3, "applied_at": datetime.now(UTC), "change": "local_job_queue_and_media"}}, upsert=True)
    db.schema_migrations.update_one({"version": 5}, {"$setOnInsert": {"version": 5, "applied_at": datetime.now(UTC), "change": "authorized_chapter_page_manifests"}}, upsert=True)
    db.schema_migrations.update_one({"version": 6}, {"$setOnInsert": {"version": 6, "applied_at": datetime.now(UTC), "change": "declarative_tool_previews_and_run_history"}}, upsert=True)
    db.schema_migrations.update_one({"version": 1}, {"$setOnInsert": {"version": 1, "applied_at": datetime.now(UTC)}}, upsert=True)


def _clean(doc: dict | None) -> dict | None:
    if doc is None:
        return None
    doc = dict(doc)
    doc["id"] = str(doc.pop("_id"))
    return doc


def _audit(db, action: str, record_type: str, record_id: str, before: Any, after: Any, actor: str = "local") -> None:
    db.audit_logs.insert_one({"action": action, "record_type": record_type, "record_id": record_id,
                              "before": before, "after": after, "actor": actor, "at": datetime.now(UTC)})


def _validate_external_ids(db, external_ids: list[dict], record_type: str, record_id: str) -> None:
    keys = [(item["provider"], item["external_id"]) for item in external_ids]
    if len(set(keys)) != len(keys):
        raise HTTPException(409, "Duplicate external ID in request")
    for item in external_ids:
        prior = db.external_ids.find_one({"provider": item["provider"], "external_id": item["external_id"]})
        if prior and (prior["record_type"], prior["record_id"]) != (record_type, record_id):
            raise HTTPException(409, f"External ID {item['provider']}:{item['external_id']} is already assigned")


def _external_ids(db, external_ids: list[dict], record_type: str, record_id: str) -> None:
    _validate_external_ids(db, external_ids, record_type, record_id)
    db.external_ids.delete_many({"record_type": record_type, "record_id": record_id})
    for item in external_ids:
        db.external_ids.insert_one({**item, "record_type": record_type, "record_id": record_id})


def _aliases(db, values: list[dict], record_type: str, record_id: str) -> None:
    import re
    db.aliases.delete_many({"record_type": record_type, "record_id": record_id})
    for alias in values:
        norm = re.sub(r"[^\w]+", " ", alias["title"].casefold()).strip()
        db.aliases.insert_one({**alias, "normalized": norm, "record_type": record_type, "record_id": record_id})


@_atomic
def create_record(db, record_type: str, payload: dict) -> dict:
    record_id = str(uuid4())
    external_ids = payload.pop("external_ids", [])
    aliases = payload.pop("aliases", [])
    if record_type == "series":
        import re
        payload["normalized_title"] = re.sub(r"[^\w]+", " ", payload["title"].casefold()).strip()
        for relation in payload.get("relationships", []):
            target_id = relation.get("series_id")
            if not target_id or not db.series.find_one({"_id": target_id}):
                raise HTTPException(422, "Relationship target series does not exist")
    _validate_external_ids(db, external_ids, record_type, "__preflight__")
    now = datetime.now(UTC)
    record = {**payload, "_id": record_id, "created_at": now, "updated_at": now, "archived": False}
    if record_type in ("chapters", "episodes", "seasons"):
        parent = db.series.find_one({"_id": record.get("series_id")})
        if not parent:
            raise HTTPException(404, "Parent series not found")
    if record_type == "episodes" and record.get("season_id") and not db.seasons.find_one({"_id": record["season_id"], "series_id": record["series_id"]}):
        raise HTTPException(422, "Season does not belong to the episode series")
    try:
        db[record_type].insert_one(record)
        _external_ids(db, external_ids, record_type, record_id)
        _aliases(db, aliases, record_type, record_id)
    except DuplicateKeyError as exc:
        db[record_type].delete_one({"_id": record_id})
        raise HTTPException(409, "Duplicate catalog record") from exc
    _audit(db, "create", record_type, record_id, None, record)
    return _clean(record)


@_atomic
def update_record(db, record_type: str, record_id: str, changes: dict) -> dict:
    before = db[record_type].find_one({"_id": record_id, "archived": {"$ne": True}})
    if not before:
        raise HTTPException(404, "Catalog record not found")
    external_ids = changes.pop("external_ids", None)
    aliases = changes.pop("aliases", None)
    corrected_fields = set(changes.pop("correct_verified_fields", []))
    verified = set(before.get("verified_fields", []))
    if record_type == "series" and "title" in changes:
        import re
        changes["normalized_title"] = re.sub(r"[^\w]+", " ", changes["title"].casefold()).strip()
    if record_type == "series" and "relationships" in changes:
        for relation in changes["relationships"]:
            target_id = relation.get("series_id")
            if not target_id or target_id == record_id or not db.series.find_one({"_id": target_id}):
                raise HTTPException(422, "Relationship target series must exist and cannot point to itself")
    for field, value in changes.items():
        if field in verified and before.get(field) != value and field not in corrected_fields:
            raise HTTPException(409, f"Field '{field}' is manually verified; remove it from verified_fields to correct it explicitly")
    if corrected_fields:
        verified.update(corrected_fields)
        changes["verified_fields"] = sorted(verified)
        changes.setdefault("manual_corrections", []).append({"fields":sorted(corrected_fields), "at":datetime.now(UTC), "actor":"local"})
    if "verified_fields" in changes:
        verified.update(changes["verified_fields"])
        changes["verified_fields"] = sorted(verified)
    changes["updated_at"] = datetime.now(UTC)
    try:
        db[record_type].update_one({"_id": record_id}, {"$set": changes})
        if external_ids is not None:
            _external_ids(db, external_ids, record_type, record_id)
        if aliases is not None:
            _aliases(db, aliases, record_type, record_id)
    except DuplicateKeyError as exc:
        raise HTTPException(409, "Duplicate catalog record or external ID") from exc
    after = db[record_type].find_one({"_id": record_id})
    _audit(db, "manual_correction" if corrected_fields else "update", record_type, record_id, before, after)
    return _clean(after)


@_atomic
def archive_record(db, record_type: str, record_id: str) -> dict:
    record = db[record_type].find_one({"_id": record_id, "archived": {"$ne": True}})
    if not record:
        raise HTTPException(404, "Catalog record not found")
    db[record_type].update_one({"_id": record_id}, {"$set": {"archived": True, "updated_at": datetime.now(UTC)}})
    _audit(db, "archive", record_type, record_id, record, {**record, "archived": True})
    return {"id": record_id, "archived": True}


def list_records(db, record_type: str, *, q: str = "", content_kind: str | None = None, series_id: str | None = None,
                 page: int = 1, page_size: int = 50) -> dict:
    query: dict[str, Any] = {"archived": {"$ne": True}}
    if q:
        normalized = re.sub(r"[^\w]+", " ", q.casefold()).strip()
        alias_ids = [row["record_id"] for row in db.aliases.find({"record_type": record_type, "normalized": {"$regex": re.escape(normalized)}}).limit(500)]
        external_ids = [row["record_id"] for row in db.external_ids.find({"record_type": record_type, "external_id": {"$regex": f"^{re.escape(q)}$", "$options":"i"}}).limit(500)]
        text_fields = ("title", "original_title", "english_title", "number", "episode_number", "author", "artist")
        clauses = [{field: {"$regex": re.escape(q), "$options": "i"}} for field in text_fields]
        query["$or"] = clauses + ([{"_id": {"$in": list(set(alias_ids + external_ids))}}] if alias_ids or external_ids else [])
    if content_kind:
        kinds = [value.strip() for value in content_kind.split(",") if value.strip()]
        query["content_kind"] = kinds[0] if len(kinds) == 1 else {"$in": kinds}
    if series_id:
        query["series_id"] = series_id
    offset = (page - 1) * page_size
    cursor = db[record_type].find(query).sort("updated_at", DESCENDING).skip(offset).limit(page_size)
    return {"items": [_clean(item) for item in cursor], "page": page, "page_size": page_size,
            "total": db[record_type].count_documents(query)}
