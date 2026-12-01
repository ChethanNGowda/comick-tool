from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol


class ProviderErrorKind(StrEnum):
    AUTHENTICATION = "authentication"
    PERMISSION = "permission"
    RATE_LIMIT = "rate_limit"
    NOT_FOUND = "not_found"
    INVALID_REQUEST = "invalid_request"
    RETRYABLE = "retryable"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class ProviderCapabilities:
    provider: str
    status: str
    operations: tuple[str, ...]
    permissions: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProviderHealth:
    provider: str
    status: str
    checked_at: str
    detail: str | None = None


class ProviderAdapter(Protocol):
    provider_id: str

    def capabilities(self) -> ProviderCapabilities: ...
    def health_check(self) -> ProviderHealth: ...
    def search_titles(self, query: str, media_type: str, limit: int = 20) -> list[dict[str, Any]]: ...
    def library_entry(self, hid: str) -> dict[str, Any]: ...
    def write_library(self, hid: str, values: dict[str, Any], *, add: bool) -> dict[str, Any] | None: ...
