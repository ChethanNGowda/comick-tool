"""Compare authorized chapter page manifests without retrieving page media."""
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field, model_validator

router = APIRouter(prefix="/scan", tags=["scan completeness"])


class ManifestPage(BaseModel):
    number: int = Field(ge=1, le=10000)
    available: bool = True
    file_size: int | None = Field(default=None, ge=0)
    width: int | None = Field(default=None, ge=1)
    height: int | None = Field(default=None, ge=1)
    format: str | None = Field(default=None, max_length=20)
    sha256: str | None = Field(default=None, pattern=r"^[a-fA-F0-9]{64}$")


class ManifestCreate(BaseModel):
    chapter_id: str = Field(min_length=1, max_length=100)
    provider: str = Field(min_length=1, max_length=80)
    edition: str = Field(default="default", max_length=120)
    language: str | None = Field(default=None, max_length=30)
    expected_page_count: int | None = Field(default=None, ge=0, le=10000)
    pages: list[ManifestPage] = Field(default_factory=list, max_length=10000)
    source_check_complete: bool = True

    @model_validator(mode="after")
    def unique_page_numbers(self):
        numbers = [page.number for page in self.pages]
        if len(numbers) != len(set(numbers)):
            raise ValueError("Page numbers must be unique within a manifest")
        if self.expected_page_count is not None and any(n > self.expected_page_count for n in numbers):
            raise ValueError("A page number exceeds expected_page_count")
        return self


def _chapter(db, chapter_id: str) -> dict:
    chapter = db.chapters.find_one({"_id": chapter_id, "archived": {"$ne": True}})
    if not chapter:
        raise HTTPException(404, "Active chapter not found")
    return chapter


@router.post("/manifests", status_code=201)
def add_manifest(body: ManifestCreate, request: Request) -> dict:
    db = request.app.state.database
    chapter = _chapter(db, body.chapter_id)
    now = datetime.now(UTC)
    manifest = {**body.model_dump(), "series_id": chapter["series_id"], "observed_at": now,
                "manifest_status": "complete" if body.source_check_complete else "incomplete"}
    result = db.scan_manifests.insert_one(manifest)
    db.audit_logs.insert_one({"action": "scan_manifest_added", "record_type": "chapters",
                              "record_id": body.chapter_id, "after": {"provider": body.provider,
                              "edition": body.edition, "page_entries": len(body.pages),
                              "source_check_complete": body.source_check_complete}, "at": now})
    manifest["id"] = str(result.inserted_id)
    return manifest


@router.get("/manifests")
def list_manifests(request: Request, chapter_id: str | None = None,
                   page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=100)) -> dict:
    query = {"chapter_id": chapter_id} if chapter_id else {}
    rows = list(request.app.state.database.scan_manifests.find(query).sort("observed_at", -1)
                .skip((page - 1) * page_size).limit(page_size))
    for row in rows:
        row["id"] = str(row.pop("_id"))
    return {"items": rows, "page": page, "page_size": page_size,
            "total": request.app.state.database.scan_manifests.count_documents(query)}


def _summarize(manifest: dict) -> dict:
    entries = {page["number"]: page for page in manifest.get("pages", [])}
    expected = manifest.get("expected_page_count")
    gaps = sorted(set(range(1, expected + 1)) - entries.keys()) if expected is not None else []
    complete_check = bool(manifest.get("source_check_complete"))
    reported_unavailable = sorted(number for number, page in entries.items() if not page.get("available", True))
    return {"id": str(manifest["_id"]), "provider": manifest["provider"],
            "edition": manifest.get("edition", "default"), "language": manifest.get("language"),
            "expected_page_count": expected, "listed_page_count": len(entries),
            "pages": [{key: value for key, value in page.items() if key in
                       {"number", "available", "sha256", "file_size", "width", "height", "format"}}
                      for page in sorted(entries.values(), key=lambda item: item["number"])],
            "missing_page_numbers": gaps if complete_check else [],
            "unconfirmed_page_number_gaps": gaps if not complete_check else [],
            "reported_unavailable_pages": reported_unavailable,
            "source_check_complete": complete_check,
            "status": "incomplete_source_check" if not complete_check else
                      "reported_unavailable_pages" if reported_unavailable else
                      "page_listing_gaps" if gaps else "manifest_only",
            "observed_at": manifest.get("observed_at")}


@router.get("/completeness")
def scan_completeness(request: Request, series_id: str | None = None,
                      chapter_id: str | None = None, page: int = Query(1, ge=1),
                      page_size: int = Query(50, ge=1, le=100)) -> dict:
    db = request.app.state.database
    query: dict = {}
    if chapter_id:
        _chapter(db, chapter_id)
        query["chapter_id"] = chapter_id
    if series_id:
        if not db.series.find_one({"_id": series_id, "archived": {"$ne": True}}):
            raise HTTPException(404, "Active series not found")
        query["series_id"] = series_id
    rows = list(db.scan_manifests.find(query).sort("observed_at", -1).limit(20000))
    by_chapter: dict[str, list[dict]] = {}
    for row in rows:
        by_chapter.setdefault(row["chapter_id"], []).append(row)
    reports = []
    for cid, manifests in by_chapter.items():
        chapter = db.chapters.find_one({"_id": cid, "archived": {"$ne": True}})
        if not chapter:
            continue
        groups: dict[tuple, list[dict]] = {}
        for manifest in manifests:
            groups.setdefault((manifest.get("edition", "default"), manifest.get("language")), []).append(manifest)
        comparisons = []
        for (edition, language), peers in groups.items():
            summarized = [_summarize(item) for item in peers]
            if len(peers) >= 2:
                for left_index, left in enumerate(summarized):
                    for right in summarized[left_index + 1:]:
                        if left["provider"] == right["provider"]:
                            continue
                        difference = None
                        if left["expected_page_count"] is not None and right["expected_page_count"] is not None:
                            difference = abs(left["expected_page_count"] - right["expected_page_count"])
                        left_pages = {page["number"]: page for page in left.get("pages", [])}
                        right_pages = {page["number"]: page for page in right.get("pages", [])}
                        checked_numbers = sorted(set(left_pages) & set(right_pages))
                        hash_differences = [number for number in checked_numbers
                            if left_pages[number].get("sha256") and right_pages[number].get("sha256")
                            and left_pages[number]["sha256"].casefold() != right_pages[number]["sha256"].casefold()]
                        hashes_compared = sum(1 for number in checked_numbers
                            if left_pages[number].get("sha256") and right_pages[number].get("sha256"))
                        comparable = difference is not None or hashes_compared > 0
                        comparisons.append({"providers": [left["provider"], right["provider"]],
                                            "possible_page_count_difference": difference,
                                            "pages_with_different_hashes": hash_differences,
                                            "hashes_compared": hashes_compared,
                                            "status": "possible_discrepancy" if difference or hash_differences else "no_count_difference" if comparable else "not_comparable",
                                            "note": "Count or hash differences may reflect edition, image encoding, covers, extras, language, or source coverage; they do not confirm missing scans." if comparable else "The supplied manifests do not contain enough shared page metadata to compare."})
            parent = db.series.find_one({"_id": chapter.get("series_id")}) or {}
            reports.append({"chapter_id": cid, "chapter_number": chapter.get("number"),
                            "chapter_title": chapter.get("title"), "series_id": chapter.get("series_id"),
                            "series_title": parent.get("title"), "edition": edition, "language": language,
                            "manifests": summarized, "comparisons": comparisons,
                            "status": "incomplete_source_check" if any(m["status"] == "incomplete_source_check" for m in summarized)
                                     else "possible_discrepancy" if any(c["status"] == "possible_discrepancy" for c in comparisons)
                                     else "needs_review" if any(m["status"] != "manifest_only" for m in summarized)
                                     else "manifest_only"})
    reports.sort(key=lambda row: (row.get("series_title") or "", row.get("chapter_number") or ""))
    total = len(reports)
    offset = (page - 1) * page_size
    return {"items": reports[offset:offset + page_size], "page": page, "page_size": page_size,
            "total": total, "scan_complete": len(rows) < 20000,
            "note": "This compares supplied metadata manifests only. It does not download images or confirm scan content."}
