# Windows local setup

CatalogDesk runs natively on Windows. Python's built-in SQLite driver stores all database data in the project. MongoDB, Docker Desktop, Redis and Celery are not runtime prerequisites. PowerShell 5.1 is supported by the scripts; Python 3.11+, Node.js 20.9+ and npm are required.

## Initial setup and start

```powershell
Set-Location 'C:\path\to\catalogdesk'
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\scripts\windows\check-environment.ps1
.\scripts\windows\setup.ps1
.\scripts\windows\start.ps1
```

Setup checks Windows, Python, Node and npm, creates `backend\.venv` only when needed, installs pinned dependencies when no CatalogDesk process is using them, and creates local data directories. A healthy existing venv is reused; if it is unusable, setup preserves it at a timestamped recovery path before creating a replacement. Setup never replaces an existing `.env`. SQLite requires no separate installation. Review `CATALOGDESK_SQLITE_PATH` in `.env`; the default is `data/database/catalogdesk.sqlite3`. Relative paths resolve under the project root. Runtime SQLite and data-root paths are rejected if they resolve outside the project directory. Do not place secrets in source control.

Setup is safe to rerun while the app is running: it checks for project Python/Node processes and leaves their dependencies untouched. Stop CatalogDesk before installing dependency updates.

Start refuses occupied ports, launches the API, worker and frontend, saves process IDs and logs under `data/jobs` and `data/logs`, and waits for readiness. It binds frontend and backend to `127.0.0.1` and prints `http://127.0.0.1:3000` and `http://127.0.0.1:8000`. SQLite is opened with foreign keys, WAL journaling, a 30-second busy timeout and durable synchronization. Startup creates schema and indexes without resetting existing records. If SQLite cannot be opened, the API fails with the database path and write-access recovery guidance; it never falls back to memory.

No account setup is needed. The application opens directly to the dashboard. Browser mutations obtain a CSRF token automatically through the frontend; API clients should first call `GET /api/security/csrf`, retain its cookie, and send the returned value in `X-CSRF-Token` on mutations.

MangaDex title/chapter discovery uses its public API and requires no account or API key. The backend sends requests with a CatalogDesk User-Agent and a conservative one-request-per-second pace. ComicK OAuth is separate and is only needed for ComicK Library API capabilities; CatalogDesk does not accept ComicK browser-session cookies. See [Provider integrations](PROVIDER_INTEGRATIONS.md).

## Status, stop and tests

```powershell
.\scripts\windows\status.ps1
.\scripts\windows\stop.ps1
.\scripts\windows\test.ps1
```

Stop signals the local worker and only stops processes recorded as started by CatalogDesk after checking process identity. It does not stop unrelated Python or Node processes. The SQLite database needs no daemon. `status.ps1` reports API/database, worker, queue, data file size, storage use and latest backup.

## SQLite storage and recovery

The database defaults to `<project>\data\database\catalogdesk.sqlite3`. WAL sidecar files may appear while the app is open; they are SQLite runtime files and must be kept with the database. Do not copy the live database file as a backup. Use:

```powershell
.\scripts\windows\backup.ps1
.\scripts\windows\restore.ps1 -Backup 'catalogdesk-<timestamp>.zip'
.\scripts\windows\restore.ps1 -Backup 'catalogdesk-<timestamp>.zip' -Apply
```

The first restore command validates the archive only. Before apply, stop the app and review the preview. Apply creates a safety snapshot, verifies the SQLite integrity, requires typing `RESTORE`, then replaces the database and merges backed-up files only where the destination file is absent. It does not delete current storage assets. Keep the safety backup and original archive until the restored catalog is checked. Details are in [Backup and restore](BACKUP_RESTORE.md).

## Existing MongoDB data and old Docker volumes

The migration did not delete or modify prior MongoDB files, backups or Docker volumes. The inspected environment had no Docker CLI, MongoDB executables/service, or listening MongoDB ports; therefore old Compose volumes could not be enumerated or checked for contents. An empty `data/database` directory does not establish whether a named Docker volume contains data.

If an old MongoDB database is available, make JSON exports before importing. With a trusted MongoDB Database Tools installation and a local authorized connection, export each collection (for example):

```powershell
New-Item -ItemType Directory -Force .\data\temp\mongo-json-export | Out-Null
mongoexport --uri 'mongodb://127.0.0.1:27018' --db catalogdesk --collection series --jsonArray --out .\data\temp\mongo-json-export\series.json
```

Repeat for `seasons`, `chapters`, `episodes`, `external_ids`, `aliases`, `metadata_sources`, `source_status`, `imdb_source_records`, `jobs`, `job_schedules`, `import_jobs`, `approval_queue`, `media_assets`, `audit_logs`, `user_settings`, `local_worker_status`, and `schema_migrations`. Export only collections that exist. Do not export obsolete account/session/throttle collections; the current application has no authentication system.

Import the JSON export into SQLite:

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m scripts.import_mongo_export 'C:\path\to\mongo-json-export'
Set-Location ..
```

The importer is additive: it preserves Mongo IDs as strings, understands Mongo Extended JSON identifiers, dates and numeric values, skips existing IDs, and never changes the original export or Mongo database. The import is transactional. If referential-integrity checks fail, SQLite rolls back the import; resolve incomplete exports before retrying. The importer ignores obsolete authentication collections. Never delete the source volume or dump until a fresh SQLite backup has been validated.

## Runtime directories

`data/database` holds SQLite; `storage` holds approved local assets; `backups` holds verified archives; `cache`, `temp`, and `jobs/staging` hold temporary files; `jobs` holds worker state; and `logs` holds local logs. Runtime data and `.env` are ignored by Git. The app does not store chapter or episode downloads.

## Environment settings

| Setting | Purpose |
| --- | --- |
| `CATALOGDESK_SQLITE_PATH` | Local SQLite file, default `data/database/catalogdesk.sqlite3` |
| `CATALOGDESK_DATA_DIR` | Local data root, default `data` |
| `CORS_ORIGINS` | Explicit loopback frontend origin |
| `LOCAL_WORKER_POLL_SECONDS` | Idle queue polling interval |
| `LOCAL_WORKER_LEASE_SECONDS` | Atomic worker lease duration |
| `LOCAL_CLEANUP_INTERVAL_SECONDS` | Temporary-storage cleanup schedule |
| `LOCAL_CACHE_TTL_SECONDS` | Provider response cache retention |
| `LOCAL_TEMP_RETENTION_SECONDS` | Abandoned temporary-file retention |
| `LOCAL_FAILED_STAGING_RETENTION_SECONDS` | Failed job staging retention |
| `LOCAL_TEMP_STORAGE_LIMIT_GB` | Temporary data quota threshold |

Legacy `MONGODB_*` values, if present in an existing `.env`, are ignored by the SQLite application. Setup does not rewrite `.env` automatically.

## Optional Docker development

`docker-compose.yml` is optional and uses only a shared project data directory for SQLite. It is not needed by the Windows PowerShell workflow. Do not run `docker compose down -v` when preserving any older named volumes. No old Docker volume was inspected or removed.

## Troubleshooting

- **SQLite cannot open:** verify that the configured file is inside the project and the account can write to its parent. Close duplicate CatalogDesk instances; do not delete the database or WAL files.
- **Database is locked:** run `status.ps1`, stop duplicate app/worker processes, then restart. SQLite waits up to 30 seconds for normal concurrent writes.
- **Port occupied:** use `Get-NetTCPConnection -LocalPort 8000,3000 -State Listen`; inspect the process. CatalogDesk does not adopt or stop unrelated listeners.
- **App already running:** check `status.ps1`; use `stop.ps1` to stop managed processes gracefully.
- **Restore fails:** keep the current database and both backups; validate the archive again and inspect `data/logs`. Never remove the sole backup to troubleshoot.
