from __future__ import annotations

import hashlib
import mimetypes
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from app.core.paths import data_root

router = APIRouter(prefix="/media", tags=["local media"])
MEDIA_CATEGORIES = {"covers", "screenshots", "thumbnails", "authorised_media", "exports"}
IMAGE_SIGNATURES = {".png": (b"\x89PNG\r\n\x1a\n",), ".jpg": (b"\xff\xd8\xff",),
                    ".jpeg": (b"\xff\xd8\xff",), ".gif": (b"GIF87a", b"GIF89a"),
                    ".webp": (b"RIFF",)}


def _path_for(root: Path, relative: str) -> Path:
    candidate = (root / relative).resolve()
    if not candidate.is_relative_to(root.resolve()):
        raise HTTPException(404, "Media not found")
    return candidate


@router.post("/assets", status_code=201)
async def upload_asset(request: Request, file: UploadFile = File(...), category: str = Form(...),
                       record_type: str | None = Form(None), record_id: str | None = Form(None),
                       source: str = Form("local")) -> dict:
    if category not in MEDIA_CATEGORIES:
        raise HTTPException(422, "Unsupported local media category")
    suffix = Path(file.filename or "").suffix.lower()
    signature = IMAGE_SIGNATURES.get(suffix)
    if not signature:
        raise HTTPException(415, "Only PNG, JPEG, GIF and WebP images are accepted")
    if bool(record_type) != bool(record_id):
        raise HTTPException(422, "record_type and record_id must be supplied together")
    if record_type:
        if record_type not in {"series", "seasons", "chapters", "episodes"}:
            raise HTTPException(422, "Unsupported catalog record type")
        if not request.app.state.database[record_type].find_one({"_id": record_id}):
            raise HTTPException(404, "Catalog record not found")
    root = data_root(request.app.state.settings.catalogdesk_data_dir or None)
    storage = root / "storage"
    existing_size = sum(item.stat().st_size for item in storage.rglob("*") if item.is_file())
    limit = request.app.state.settings.local_storage_limit_gb * 1024 ** 3
    if existing_size >= limit:
        raise HTTPException(413, "Local storage limit reached")
    max_size = request.app.state.settings.local_upload_limit_mb * 1024 ** 2
    asset_id = str(uuid4())
    relative = Path("storage") / category / f"{asset_id}{suffix}"
    target = _path_for(root, str(relative))
    target.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    size = 0
    first = b""
    try:
        with target.open("xb") as output:
            while chunk := await file.read(1024 * 1024):
                if not first:
                    first = chunk[:16]
                    matches = any(first.startswith(prefix) for prefix in signature)
                    if suffix == ".webp":
                        matches = matches and first[8:12] == b"WEBP"
                    if not matches:
                        raise HTTPException(415, "File content does not match its image extension")
                size += len(chunk)
                if size > max_size or existing_size + size > limit:
                    raise HTTPException(413, "Upload exceeds the configured storage limit")
                digest.update(chunk)
                output.write(chunk)
        if size == 0:
            raise HTTPException(400, "Empty files cannot be uploaded")
        document = {"_id": asset_id, "category": category, "relative_path": str(relative).replace("\\", "/"),
                    "original_filename": Path(file.filename or "image").name[:200], "content_type": mimetypes.guess_type(target.name)[0],
                    "size_bytes": size, "sha256": digest.hexdigest(), "source": source[:100],
                    "record_type": record_type, "record_id": record_id, "created_at": datetime.now(UTC)}
        request.app.state.database["media_assets"].insert_one(document)
        return {"id": asset_id, **{key: value for key, value in document.items() if key != "_id"}}
    except Exception:
        target.unlink(missing_ok=True)
        raise
    finally:
        await file.close()


@router.get("/assets")
def list_assets(request: Request, category: str | None = None, record_id: str | None = None,
                limit: int = 50) -> dict:
    if category and category not in MEDIA_CATEGORIES:
        raise HTTPException(422, "Unsupported local media category")
    query = {key: value for key, value in (("category", category), ("record_id", record_id)) if value}
    limit = max(1, min(limit, 200))
    items = []
    for item in request.app.state.database["media_assets"].find(query).sort("created_at", -1).limit(limit):
        item["id"] = str(item.pop("_id")); item["url"] = f"/api/media/assets/{item['id']}/content"; items.append(item)
    return {"items": items, "total": request.app.state.database["media_assets"].count_documents(query)}


@router.get("/assets/{asset_id}/content")
def get_asset(asset_id: str, request: Request) -> FileResponse:
    item = request.app.state.database["media_assets"].find_one({"_id": asset_id})
    if not item:
        raise HTTPException(404, "Media not found")
    path = _path_for(data_root(request.app.state.settings.catalogdesk_data_dir or None), item["relative_path"])
    if not path.is_file():
        raise HTTPException(404, "Media file is missing from local storage")
    return FileResponse(path, media_type=item.get("content_type") or "application/octet-stream",
                        filename=item.get("original_filename"), headers={"Cache-Control": "private, no-store"})
