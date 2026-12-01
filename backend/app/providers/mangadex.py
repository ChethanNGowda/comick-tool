"""Provider adapter for public MangaDex catalog metadata."""

from datetime import UTC, datetime
from typing import Any

from app.connectors.manga.mangadex.client import MangaDexAPIError, MangaDexClient
from app.providers.base import ProviderCapabilities, ProviderErrorKind, ProviderHealth


class MangaDexProviderAdapter:
    provider_id = "mangadex"

    def __init__(self, client: MangaDexClient | None = None):
        self.client = client or MangaDexClient()

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities("mangadex", "available", ("catalog.search", "catalog.title", "catalog.chapters"))

    def health_check(self) -> ProviderHealth:
        return ProviderHealth("mangadex", "not_checked", datetime.now(UTC).isoformat(),
                              "Public API health is checked on the next search or chapter request.")

    @staticmethod
    def classify_error(status_code: int) -> ProviderErrorKind:
        return {
            401: ProviderErrorKind.AUTHENTICATION,
            403: ProviderErrorKind.PERMISSION,
            404: ProviderErrorKind.NOT_FOUND,
            429: ProviderErrorKind.RATE_LIMIT,
            400: ProviderErrorKind.INVALID_REQUEST,
            408: ProviderErrorKind.RETRYABLE,
            504: ProviderErrorKind.RETRYABLE,
            500: ProviderErrorKind.RETRYABLE,
            502: ProviderErrorKind.RETRYABLE,
            503: ProviderErrorKind.RETRYABLE,
        }.get(status_code, ProviderErrorKind.UNAVAILABLE if status_code >= 500 else ProviderErrorKind.INVALID_REQUEST)

    def search_titles(self, query: str, media_type: str = "manga", limit: int = 20) -> list[dict[str, Any]]:
        if media_type != "manga":
            raise ValueError("MangaDex provides manga catalog search, not anime search")
        return self.client.search_titles(query, limit)

    def title(self, manga_id: str) -> dict[str, Any]:
        return self.client.title(manga_id)

    def chapters(self, manga_id: str, language: str = "en") -> dict[str, Any]:
        return self.client.chapters(manga_id, language)


__all__ = ["MangaDexAPIError", "MangaDexProviderAdapter"]
