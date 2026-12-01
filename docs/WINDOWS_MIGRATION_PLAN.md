# Windows migration history

This plan originally described the intermediate MongoDB Community Edition migration. That architecture was superseded by the SQLite migration documented in [SQLITE_MIGRATION_PLAN.md](SQLITE_MIGRATION_PLAN.md). Normal runtime is now SQLite-only and requires no database service.

The historical inspection correctly found that the backend had Mongo/PyMongo, Redis/Celery references, old Mongo Compose configuration and a named `mongo_data` volume. At that time Docker and MongoDB were unavailable, and the volume's existence/content could not be inspected. The original volume has not been deleted. Its prior Compose definition is preserved in `docker-compose.mongo-legacy.yml` solely to support future owner-controlled inspection/export.

Use [Windows local setup](WINDOWS_LOCAL_SETUP.md) for current start/stop/status, SQLite backup/restore and additive JSON migration instructions. Do not follow old Mongo installation or startup instructions from earlier progress notes.
