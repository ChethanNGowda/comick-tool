from datetime import UTC, datetime
from typing import Any

from app.connectors.comick.client import ComicKAPIError, ComicKClient
from app.providers.base import ProviderCapabilities, ProviderErrorKind, ProviderHealth


class ProviderError(ComicKAPIError):
    """Secret-free, provider-neutral error classification retaining safe status metadata."""

    def __init__(self, status_code: int, message: str, retry_after: str | None = None):
        super().__init__(status_code, message, retry_after)
        self.kind = classify_status(status_code)


def classify_status(status_code: int) -> ProviderErrorKind:
    return {
        401: ProviderErrorKind.AUTHENTICATION,
        403: ProviderErrorKind.PERMISSION,
        404: ProviderErrorKind.NOT_FOUND,
        429: ProviderErrorKind.RATE_LIMIT,
        400: ProviderErrorKind.INVALID_REQUEST,
        408: ProviderErrorKind.RETRYABLE,
        500: ProviderErrorKind.RETRYABLE,
        502: ProviderErrorKind.RETRYABLE,
        503: ProviderErrorKind.RETRYABLE,
        504: ProviderErrorKind.RETRYABLE,
    }.get(status_code, ProviderErrorKind.UNAVAILABLE if status_code >= 500 else ProviderErrorKind.INVALID_REQUEST)


class ComicKProviderAdapter:
    provider_id = "comick"
    IMPLEMENTED = ("catalog.search", "catalog.title", "library.read", "library.write")

    def __init__(self, client: ComicKClient, granted_scopes: set[str] | None = None):
        self.client = client
        self.granted_scopes = granted_scopes or set()

    def capabilities(self) -> ProviderCapabilities:
        operations = ["catalog.search", "catalog.title"]
        if "library:read" in self.granted_scopes:
            operations.append("library.read")
        if "library:write" in self.granted_scopes:
            operations.append("library.write")
        status = "connected" if "library:read" in self.granted_scopes else "permission_required"
        return ProviderCapabilities(self.provider_id, status, tuple(operations), tuple(sorted(self.granted_scopes)))

    def health_check(self) -> ProviderHealth:
        # Deliberately local: do not spend a request or claim live health without an explicit provider call.
        status = "connected" if self.granted_scopes else "not_connected"
        return ProviderHealth(self.provider_id, status, datetime.now(UTC).isoformat(),
                              "Live health requires an authorized profile request." if self.granted_scopes else None)

    @staticmethod
    def _call(function, *args, **kwargs):
        try:
            return function(*args, **kwargs)
        except ComicKAPIError as exc:
            raise ProviderError(exc.status_code, str(exc), exc.retry_after) from exc

    def profile(self) -> dict[str, Any]:
        return self._call(self.client.profile)

    def library(self, *, media_type: str | None = None, limit: int = 100) -> dict[str, Any]:
        return self._call(self.client.library, media_type=media_type, limit=limit)

    def search_titles(self, query: str, media_type: str, limit: int = 20) -> list[dict[str, Any]]:
        return self._call(self.client.search_titles, query, media_type, limit)

    def title(self, hid: str) -> dict[str, Any]:
        return self._call(self.client.title, hid)

    def library_entry(self, hid: str) -> dict[str, Any]:
        return self._call(self.client.library_entry, hid)

    def write_library(self, hid: str, values: dict[str, Any], *, add: bool) -> dict[str, Any] | None:
        return self._call(self.client.write_library, hid, values, add=add)

    def delete_library(self, hid: str) -> None:
        return self._call(self.client.delete_library, hid)
