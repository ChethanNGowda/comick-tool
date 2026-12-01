"""Read-only client for MangaDex's documented public v5 catalog API.

This connector requests metadata only. It never calls the chapter image, upload,
authentication, or other media-delivery endpoints.
"""

from __future__ import annotations

import re
import threading
import time
from typing import Any
from urllib.parse import quote

import httpx

API_BASE = "https://api.mangadex.org"
USER_AGENT = "CatalogDesk/0.1 (local personal metadata catalog)"
MANGADEX_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-8][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}$")
_PACE_LOCK = threading.Lock()
_NEXT_REQUEST_AT = 0.0
_MIN_REQUEST_INTERVAL = 1.0
MAX_FEED_ITEMS = 10_000
MAX_FEED_PAGE_SIZE = 500


class MangaDexAPIError(RuntimeError):
    def __init__(self, status_code: int, message: str, retry_after: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


def _pace_request() -> None:
    global _NEXT_REQUEST_AT
    with _PACE_LOCK:
        now = time.monotonic()
        delay = max(0.0, _NEXT_REQUEST_AT - now)
        _NEXT_REQUEST_AT = max(now, _NEXT_REQUEST_AT) + _MIN_REQUEST_INTERVAL
    if delay:
        time.sleep(delay)


class MangaDexClient:
    """Bounded, rate-aware access to public MangaDex title and chapter metadata."""

    def __init__(self, *, timeout: float = 20.0, pace: bool = True):
        self.timeout = timeout
        self.pace = pace

    def _get(self, path: str, params: list[tuple[str, str | int]] | None = None) -> dict[str, Any]:
        if not path.startswith("/") or ".." in path:
            raise ValueError("Invalid MangaDex API path")
        if self.pace:
            _pace_request()
        try:
            with httpx.Client(timeout=self.timeout, follow_redirects=False, trust_env=False) as client:
                response = client.get(
                    f"{API_BASE}{path}",
                    params=params,
                    headers={"Accept": "application/json", "User-Agent": USER_AGENT},
                )
        except httpx.TimeoutException as exc:
            raise MangaDexAPIError(504, "MangaDex request timed out.") from exc
        except httpx.HTTPError as exc:
            raise MangaDexAPIError(502, "Could not reach the MangaDex API.") from exc

        if response.status_code >= 400:
            message = {
                400: "MangaDex rejected the metadata query.",
                401: "MangaDex requires authorization for this request.",
                403: "MangaDex denied the metadata request.",
                404: "MangaDex did not find this title.",
                429: "MangaDex rate limit reached; wait before retrying.",
            }.get(response.status_code, "MangaDex metadata request failed.")
            raise MangaDexAPIError(response.status_code, message, response.headers.get("Retry-After"))
        try:
            payload = response.json()
        except ValueError as exc:
            raise MangaDexAPIError(502, "MangaDex returned invalid JSON.") from exc
        if not isinstance(payload, dict) or payload.get("result") != "ok":
            raise MangaDexAPIError(502, "MangaDex returned an invalid response envelope.")
        return payload

    def search_titles(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        query = query.strip()
        if not 2 <= len(query) <= 100:
            raise ValueError("Search text must be 2–100 characters")
        payload = self._get("/manga", [
            ("title", query), ("limit", max(1, min(int(limit), 20))),
            ("includes[]", "author"), ("includes[]", "artist"),
        ])
        rows = payload.get("data")
        if not isinstance(rows, list) or not isinstance(payload.get("total"), int):
            raise MangaDexAPIError(502, "MangaDex returned an invalid title search page.")
        return rows

    def title(self, manga_id: str) -> dict[str, Any]:
        if not MANGADEX_UUID.fullmatch(manga_id):
            raise ValueError("MangaDex manga ID must be a UUID")
        payload = self._get(f"/manga/{quote(manga_id, safe='')}", [
            ("includes[]", "author"), ("includes[]", "artist"), ("includes[]", "cover_art"),
        ])
        row = payload.get("data")
        if not isinstance(row, dict) or row.get("id") != manga_id:
            raise MangaDexAPIError(502, "MangaDex returned invalid title details.")
        return row

    def chapters(self, manga_id: str, language: str = "en") -> dict[str, Any]:
        if not MANGADEX_UUID.fullmatch(manga_id):
            raise ValueError("MangaDex manga ID must be a UUID")
        if not re.fullmatch(r"[a-z]{2,3}(?:-[a-z]{2,4})?", language):
            raise ValueError("Language must be a MangaDex language code")

        items: list[dict[str, Any]] = []
        total: int | None = None
        offset = 0
        pages = 0
        while len(items) < MAX_FEED_ITEMS and offset < MAX_FEED_ITEMS and (total is None or offset < total):
            page_size = min(MAX_FEED_PAGE_SIZE, MAX_FEED_ITEMS - offset)
            params: list[tuple[str, str | int]] = [
                ("limit", page_size), ("offset", offset),
                ("translatedLanguage[]", language),
                ("includes[]", "scanlation_group"),
                ("order[volume]", "asc"), ("order[chapter]", "asc"),
            ]
            payload = self._get(f"/manga/{quote(manga_id, safe='')}/feed", params)
            page_rows = payload.get("data")
            page_total = payload.get("total")
            if not isinstance(page_rows, list) or not isinstance(page_total, int) or page_total < 0:
                raise MangaDexAPIError(502, "MangaDex returned an invalid chapter feed page.")
            if total is None:
                total = page_total
            elif total != page_total:
                # The feed is live. A changing total means the source listing is not a snapshot.
                total = max(total, page_total)
            if not page_rows:
                break
            remaining = MAX_FEED_ITEMS - len(items)
            items.extend(row for row in page_rows[:remaining] if isinstance(row, dict))
            pages += 1
            next_offset = offset + len(page_rows)
            if next_offset <= offset:
                raise MangaDexAPIError(502, "MangaDex chapter pagination did not advance.")
            offset = next_offset
            if len(page_rows) < page_size:
                break

        total = total or 0
        return {
            "items": items,
            "total": total,
            "returned": len(items),
            "pages": pages,
            "complete": len(items) >= total,
            "language": language,
            "pagination_status": "complete" if len(items) >= total else "incomplete",
            "coverage_status": "complete" if len(items) >= total else "incomplete",
            "filters": {"translated_language": language, "content_rating": "MangaDex public API default"},
        }
