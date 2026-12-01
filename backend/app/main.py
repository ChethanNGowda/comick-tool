from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.database.sqlite import SQLiteDatabase
from app.database.catalog import ensure_catalog_indexes
from app.api.comick_routes import install_comick_indexes
from app.core.security import LocalRequestSecurityMiddleware, SecurityHeadersMiddleware
from app.core.paths import ensure_data_directories
from app.core.storage_cleanup import cleanup_storage

settings = get_settings()
configure_logging(settings.log_level)
logger = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_data_directories(settings.catalogdesk_data_dir or None)
    database = SQLiteDatabase(settings.catalogdesk_sqlite_path)
    try:
        database.connect()
        ensure_catalog_indexes(database)
        install_comick_indexes(database)
    except Exception as exc:
        database.close()
        logger.error("required_service_connection_failed", error_type=type(exc).__name__)
        raise RuntimeError(f"Project-local SQLite database could not be opened at {settings.catalogdesk_sqlite_path}. Check the path and write permissions.") from None
    app.state.database = database
    app.state.settings = settings
    logger.info("application_started", environment=settings.app_env)
    try:
        yield
    finally:
        try:
            cleanup_storage(database, settings=settings)
        except Exception as exc:
            logger.warning("shutdown_storage_cleanup_failed", error_type=type(exc).__name__)
        database.close()
        logger.info("application_stopped")


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "X-CSRF-Token"],
)
app.add_middleware(LocalRequestSecurityMiddleware, api_prefix=settings.api_prefix)
app.add_middleware(SecurityHeadersMiddleware)
register_exception_handlers(app)


@app.get("/health", tags=["health"])
def root_health(request: Request) -> dict:
    sqlite_ok = request.app.state.database.health()
    return {
        "status": "ok" if sqlite_ok else "degraded",
        "services": {"database": "sqlite" if sqlite_ok else "unavailable", "job_queue": "sqlite"},
    }


app.include_router(router, prefix=settings.api_prefix)
