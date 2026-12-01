from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from app.database.catalog import archive_record, create_record, list_records, update_record
from app.schemas.catalog import (ChapterCreate, ChapterUpdate, EpisodeCreate, EpisodeUpdate,
                                 SeasonCreate, SeasonUpdate, SeriesCreate, SeriesUpdate)

router = APIRouter(tags=["catalog"])


def _db(request: Request):
    return request.app.state.database


@router.get("/catalog")
def catalog(request: Request, q: str = "", content_kind: str | None = None, page: int = Query(1, ge=1),
            page_size: int = Query(50, ge=1, le=100)):
    return list_records(_db(request), "series", q=q, content_kind=content_kind, page=page, page_size=page_size)


@router.get("/dashboard")
def dashboard(request: Request):
    db = _db(request)
    return {"series": db.series.count_documents({"archived": {"$ne": True}}),
            "chapters": db.chapters.count_documents({"archived": {"$ne": True}}),
            "episodes": db.episodes.count_documents({"archived": {"$ne": True}}),
            "missing_titles": db.episodes.count_documents({"$or":[{"title":None},{"title":""}], "archived":{"$ne":True}}) + db.chapters.count_documents({"$or":[{"title":None},{"title":""}], "archived":{"$ne":True}}),
            "source_observations": db.metadata_sources.count_documents({}), "recent_changes": db.audit_logs.count_documents({})}


@router.get("/catalog/completeness")
def completeness(request: Request, kind: str = "all", page: int = Query(1, ge=1), page_size: int = Query(100, ge=1, le=500)):
    db = _db(request)
    collections = ("chapters", "episodes") if kind in ("all", "titles") else (("episodes",) if kind == "episodes" else ("chapters",))
    missing = []
    for collection in collections:
        for row in db[collection].find({"archived":{"$ne":True}}):
            gaps = []
            if not row.get("title"): gaps.append("missing_title")
            if kind != "titles" and collection == "episodes" and row.get("runtime_minutes") is None: gaps.append("missing_runtime")
            if kind != "titles" and collection == "chapters" and row.get("page_count") is None: gaps.append("missing_page_count")
            if gaps:
                row["id"] = str(row.pop("_id")); row["record_type"] = collection; row["gaps"] = gaps; missing.append(row)
    total = len(missing); start = (page-1)*page_size
    return {"items":missing[start:start+page_size], "page":page, "page_size":page_size, "total":total}


@router.get("/catalog/title-gaps")
def title_gaps(request: Request, page: int = Query(1, ge=1), page_size: int = Query(100, ge=1, le=500)):
    return completeness(request, kind="titles", page=page, page_size=page_size)


@router.post("/catalog", status_code=201)
def create_series(body: SeriesCreate, request: Request):
    return create_record(_db(request), "series", body.model_dump(mode="json"))


@router.get("/catalog/{record_id}")
def get_series(record_id: str, request: Request):
    item = _db(request).series.find_one({"_id": record_id, "archived": {"$ne": True}})
    if not item:
        raise HTTPException(404, "Series not found")
    result = dict(item); result["id"] = str(result.pop("_id"))
    result["external_ids"] = list(_db(request).external_ids.find({"record_type": "series", "record_id": record_id}, {"_id": 0, "provider": 1, "external_id": 1}))
    result["aliases"] = list(_db(request).aliases.find({"record_type": "series", "record_id": record_id}, {"_id": 0, "title": 1, "language": 1, "kind": 1}))
    return result


@router.patch("/catalog/{record_id}")
def patch_series(record_id: str, body: SeriesUpdate, request: Request):
    return update_record(_db(request), "series", record_id, body.model_dump(exclude_unset=True, mode="json"))


@router.delete("/catalog/{record_id}")
def delete_series(record_id: str, request: Request):
    return archive_record(_db(request), "series", record_id)


def _subresource(path: str, kind: str, schema, update_schema):
    @router.get(path)
    def get_items(request: Request, series_id: str | None = None, q: str = "", page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=100)):
        if series_id and not _db(request).series.find_one({"_id": series_id}):
            raise HTTPException(404, "Series not found")
        return list_records(_db(request), kind, q=q, series_id=series_id, page=page, page_size=page_size)

    @router.post(path, status_code=201)
    def create_item(body: schema, request: Request):
        return create_record(_db(request), kind, body.model_dump(mode="json"))

    @router.get(path + "/{record_id}")
    def get_item(record_id: str, request: Request):
        item = _db(request)[kind].find_one({"_id": record_id, "archived": {"$ne": True}})
        if not item:
            raise HTTPException(404, "Catalog record not found")
        item["id"] = str(item.pop("_id")); return item

    @router.patch(path + "/{record_id}")
    def patch_item(record_id: str, body: update_schema, request: Request):
        return update_record(_db(request), kind, record_id, body.model_dump(exclude_unset=True, mode="json"))

    @router.delete(path + "/{record_id}")
    def delete_item(record_id: str, request: Request):
        return archive_record(_db(request), kind, record_id)


_subresource("/seasons", "seasons", SeasonCreate, SeasonUpdate)
_subresource("/chapters", "chapters", ChapterCreate, ChapterUpdate)
_subresource("/episodes", "episodes", EpisodeCreate, EpisodeUpdate)


@router.get("/catalog/{record_id}/history")
def history(record_id: str, request: Request, page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=100)):
    query = {"record_id": record_id}
    logs = _db(request).audit_logs.find(query).sort("at", -1).skip((page-1)*page_size).limit(page_size)
    return {"items": [{**{k:v for k,v in row.items() if k != "_id"}, "id": str(row["_id"])} for row in logs],
            "page": page, "page_size": page_size, "total": _db(request).audit_logs.count_documents(query)}


@router.get("/catalog/{record_id}/metadata")
def metadata_observations(record_id: str, request: Request, provider: str | None = None):
    query = {"record_id": record_id}
    if provider: query["provider"] = provider
    return [{**{k:v for k,v in row.items() if k != "_id"}, "id": str(row["_id"])} for row in _db(request).metadata_sources.find(query).sort("observed_at", -1).limit(500)]


@router.post("/catalog/{record_id}/metadata", status_code=201)
def add_observation(record_id: str, body: dict, request: Request):
    if not any(_db(request)[coll].find_one({"_id": record_id}) for coll in ("series", "seasons", "chapters", "episodes")):
        raise HTTPException(404, "Catalog record not found")
    body.update(record_id=record_id, observed_at=body.get("observed_at") or datetime.now(UTC))
    result = _db(request).metadata_sources.insert_one(body)
    body.pop("_id", None)
    body["id"] = str(result.inserted_id)
    return body


@router.get("/external-ids")
def external_ids(request: Request, provider: str | None = None, external_id: str | None = None, record_id: str | None = None):
    query = {k:v for k,v in {"provider":provider, "external_id":external_id, "record_id":record_id}.items() if v is not None}
    return [{**{k:v for k,v in row.items() if k != "_id"}, "id": str(row["_id"])} for row in _db(request).external_ids.find(query).limit(500)]


@router.post("/external-ids", status_code=201)
def add_external_id(body: dict, request: Request):
    record_type, record_id = body.get("record_type"), body.get("record_id")
    if record_type not in ("series", "seasons", "chapters", "episodes"):
        raise HTTPException(422, "Unsupported record_type")
    if not _db(request)[record_type].find_one({"_id": record_id}):
        raise HTTPException(404, "Catalog record not found")
    try:
        result = _db(request).external_ids.insert_one({"provider": body["provider"], "external_id": body["external_id"],
                                                       "record_type": record_type, "record_id": record_id})
    except Exception as exc:
        from app.database.sqlite import DuplicateKeyError
        if isinstance(exc, DuplicateKeyError): raise HTTPException(409, "External ID already assigned") from exc
        raise
    _db(request).audit_logs.insert_one({"action":"add_external_id", "record_type":record_type, "record_id":record_id,
                                        "after": {"provider":body["provider"], "external_id":body["external_id"]},
                                        "at":datetime.now(UTC)})
    return {"id": str(result.inserted_id), **body}


@router.delete("/external-ids/{external_id_record_id}")
def remove_external_id(external_id_record_id: str, request: Request):
    result = _db(request).external_ids.delete_one({"_id": external_id_record_id})
    if not result.deleted_count: raise HTTPException(404, "External ID mapping not found")
    return {"id": external_id_record_id, "deleted": True}


@router.get("/history")
def recent_history(request: Request, page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=100)):
    return history_all(_db(request), page, page_size)


def history_all(db, page, page_size):
    cursor = db.audit_logs.find().sort("at", -1).skip((page-1)*page_size).limit(page_size)
    return {"items": [{**{k:v for k,v in row.items() if k != "_id"}, "id": str(row["_id"])} for row in cursor],
            "page": page, "page_size": page_size, "total": db.audit_logs.count_documents({})}


@router.get("/sources/{provider}/records/{provider_record_id}")
def source_record(provider: str, provider_record_id: str, request: Request):
    values = list(_db(request).metadata_sources.find({"provider": provider, "provider_record_id": provider_record_id}).sort("observed_at", -1).limit(100))
    for value in values: value["id"] = str(value.pop("_id"))
    return {"provider": provider, "provider_record_id": provider_record_id, "observations": values}


@router.get("/catalog/{record_id}/compare")
def compare_metadata(record_id: str, request: Request):
    current = None
    for kind in ("series", "seasons", "chapters", "episodes"):
        current = _db(request)[kind].find_one({"_id": record_id})
        if current: break
    if not current: raise HTTPException(404, "Catalog record not found")
    observations = list(_db(request).metadata_sources.find({"record_id": record_id}).sort("observed_at", -1))
    fields = {}
    for obs in observations:
        for key, value in obs.get("values", {}).items():
            fields.setdefault(key, {"catalog": current.get(key), "sources": []})["sources"].append({"provider": obs["provider"], "value": value, "observed_at": obs.get("observed_at")})
    return {"record_id": record_id, "fields": fields}
