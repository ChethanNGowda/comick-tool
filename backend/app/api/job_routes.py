from datetime import datetime
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from app.jobs.queue import cancel_job, create_job, public_job, pause_job, resume_job

router = APIRouter(prefix="/jobs", tags=["local jobs"])


class IMDbImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_at: datetime | None = None


@router.get("")
def list_jobs(request: Request, state: str | None = None, limit: int = 50) -> dict:
    query = {"state": state} if state else {}
    limit = max(1, min(limit, 200))
    jobs = request.app.state.database["jobs"]
    items = [public_job(row) for row in jobs.find(query).sort("created_at", -1).limit(limit)]
    counts = {name: jobs.count_documents({"state": name})
              for name in ("pending", "running", "paused", "completed", "failed", "cancelled")}
    return {"items": items, "counts": counts}


@router.post("/imdb-bulk-import", status_code=202)
def enqueue_imdb_import(body: IMDbImportRequest, request: Request) -> dict:
    from app.connectors.anime.imdb.licensing import bulk_mode_ready

    ready, reason = bulk_mode_ready(request.app.state.settings)
    if not ready:
        raise HTTPException(403, reason or "IMDb bulk connector is disabled")
    folder = request.app.state.settings.imdb_dataset_dir
    key = request.headers.get("idempotency-key") or str(uuid4())
    if len(key) > 128:
        raise HTTPException(422, "Idempotency-Key must not exceed 128 characters")
    if body.run_at and body.run_at.utcoffset() is None:
        raise HTTPException(422, "run_at must include a timezone offset")
    try:
        return create_job(request.app.state.database, "imdb.bulk_import",
                          {"dataset_dir": folder},
                          run_at=body.run_at,
                          idempotency_key=key, tool_id="imdb.bulk_import")
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/{job_id}/cancel")
def cancel(job_id: str, request: Request) -> dict:
    result = cancel_job(request.app.state.database, job_id)
    if not result:
        raise HTTPException(404, "Job not found")
    return result


@router.post("/{job_id}/pause")
def pause(job_id: str, request: Request) -> dict:
    job = request.app.state.database["jobs"].find_one({"_id": job_id})
    if not job:
        raise HTTPException(404, "Job not found")
    if job.get("type") != "comick.library_batch":
        raise HTTPException(409, "Pause is supported for ComicK sequential queues only")
    result = pause_job(request.app.state.database, job_id)
    if not result:
        raise HTTPException(404, "Job not found")
    return result


@router.post("/{job_id}/resume")
def resume(job_id: str, request: Request) -> dict:
    job = request.app.state.database["jobs"].find_one({"_id": job_id})
    if not job:
        raise HTTPException(404, "Job not found")
    if job.get("type") != "comick.library_batch":
        raise HTTPException(409, "Resume is supported for ComicK sequential queues only")
    result = resume_job(request.app.state.database, job_id)
    if not result:
        raise HTTPException(404, "Job not found")
    return result
