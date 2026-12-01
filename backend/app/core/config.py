from functools import lru_cache
from pathlib import Path

from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "CatalogDesk"
    app_env: str = "development"
    log_level: str = "INFO"
    api_prefix: str = "/api"
    catalogdesk_sqlite_path: str = "data/database/catalogdesk.sqlite3"
    cors_origins: list[str] = ["http://127.0.0.1:3000"]
    catalogdesk_data_dir: str = ""
    local_storage_limit_gb: int = Field(default=20, ge=1, le=2048)
    local_upload_limit_mb: int = Field(default=25, ge=1, le=1024)
    local_worker_poll_seconds: float = Field(default=1.0, ge=0.1, le=30)
    local_worker_lease_seconds: int = Field(default=60, ge=10, le=3600)
    local_cleanup_interval_seconds: int = Field(default=3600, ge=60, le=604800)
    local_cache_ttl_seconds: int = Field(default=86400, ge=60, le=31536000)
    local_temp_retention_seconds: int = Field(default=172800, ge=60, le=31536000)
    local_failed_staging_retention_seconds: int = Field(default=86400, ge=60, le=31536000)
    local_temp_storage_limit_gb: int = Field(default=10, ge=1, le=2048)
    imdb_bulk_enabled: bool = False
    imdb_bulk_individual_personal_use_confirmed: bool = False
    imdb_catalog_private: bool = True
    imdb_catalog_single_owner: bool = True
    imdb_graphql_enabled: bool = False
    imdb_graphql_license_confirmed: bool = False
    imdb_api_key: str = ""
    imdb_data_set_id: str = ""
    imdb_revision_id: str = ""
    imdb_asset_id: str = ""
    imdb_include_ratings: bool = False
    imdb_dataset_dir: str = "data/imdb"
    comick_client_id: str = ""
    comick_client_secret: str = ""
    comick_client_type: str = "public"
    comick_redirect_uri: str = "http://127.0.0.1:8000/api/comick/oauth/callback"

    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[3] / ".env",
        case_sensitive=False,
        extra="ignore",
    )

    @field_validator("api_prefix")
    @classmethod
    def normalize_api_prefix(cls, value: str) -> str:
        value = "/" + value.strip("/")
        if value == "/":
            raise ValueError("api_prefix cannot be the root path")
        return value

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, value: str) -> str:
        normalized = value.upper()
        if normalized not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError("log_level must be DEBUG, INFO, WARNING, ERROR, or CRITICAL")
        return normalized

    @field_validator("comick_client_type")
    @classmethod
    def validate_comick_client_type(cls, value: str) -> str:
        value = value.casefold().strip()
        if value not in {"public", "confidential"}:
            raise ValueError("COMICK_CLIENT_TYPE must be public or confidential")
        return value

    @field_validator("cors_origins")
    @classmethod
    def validate_cors_origins(cls, values: list[str]) -> list[str]:
        if not values:
            raise ValueError("cors_origins must contain at least one trusted origin")
        normalized = []
        for value in values:
            parsed = urlsplit(value)
            if value == "*" or parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.path or parsed.query or parsed.fragment:
                raise ValueError("cors_origins must contain explicit HTTP(S) origins without paths or wildcards")
            if (parsed.hostname or "").casefold() not in {"127.0.0.1", "localhost", "::1"}:
                raise ValueError("cors_origins must use a loopback hostname for local-only operation")
            normalized.append(value.rstrip("/"))
        return normalized

    @model_validator(mode="after")
    def validate_local_paths(self):
        callback = urlsplit(self.comick_redirect_uri)
        if (callback.scheme != "http" or callback.hostname != "127.0.0.1" or callback.port != 8000
                or callback.path != "/api/comick/oauth/callback" or callback.query or callback.fragment):
            raise ValueError("COMICK_REDIRECT_URI must be the exact loopback callback http://127.0.0.1:8000/api/comick/oauth/callback")
        if self.comick_client_type == "confidential" and self.comick_client_id and not self.comick_client_secret:
            raise ValueError("COMICK_CLIENT_SECRET is required for a confidential client")
        database_path = Path(self.catalogdesk_sqlite_path)
        if not self.catalogdesk_sqlite_path.strip() or database_path.suffix.casefold() not in {".sqlite", ".sqlite3", ".db"}:
            raise ValueError("CATALOGDESK_SQLITE_PATH must name a local SQLite database file")
        if self.app_env.casefold() not in {"test", "tests"}:
            project_root = Path(__file__).resolve().parents[3]
            database_path = (project_root / database_path).resolve() if not database_path.is_absolute() else database_path.resolve()
            data_path = Path(self.catalogdesk_data_dir or "data")
            data_path = (project_root / data_path).resolve() if not data_path.is_absolute() else data_path.resolve()
            if not database_path.is_relative_to(project_root) or not data_path.is_relative_to(project_root):
                raise ValueError("SQLite and local data paths must stay inside the CatalogDesk project directory")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
