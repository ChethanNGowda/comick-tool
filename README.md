# CatalogDesk

CatalogDesk is a private manga, comics and anime metadata catalog for local use on one Windows PC. The supported workflow runs Next.js, FastAPI, project-local SQLite (`sqlite3` from Python's standard library), and a local Python worker. It does not require Docker, MongoDB, Redis, Celery, a cloud database, an account or a login. Internet access is used only for enabled provider APIs and dataset retrieval.

## Windows quick start

Requirements: Windows 10 or later, Python 3.11+, Node.js 20.9+, and npm.

```powershell
Set-Location 'C:\path\to\catalogdesk'
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\scripts\windows\setup.ps1
.\scripts\windows\start.ps1
```

Open <http://127.0.0.1:3000>. The API is at <http://127.0.0.1:8000>. The dashboard opens directly, without an account or login. Both services bind to loopback only. Stop only CatalogDesk-managed processes with `.\scripts\windows\stop.ps1`. See [Windows local setup](docs/WINDOWS_LOCAL_SETUP.md) for setup and recovery instructions.

## Local data and request protection

SQLite is stored at `data/database/catalogdesk.sqlite3`. Catalog metadata, source observations, audit history and jobs reside in that file. Covers, screenshots, authorized local media, exports, backups, temporary processing, cache, job staging and logs stay under `data/`. Setup preserves existing `.env` and database files. Existing MongoDB files, Docker volumes and backups are not removed.

There is no owner account, login, session, registration or login throttling. API mutations use a short-lived double-submit CSRF token and validate browser origins; API hosts are restricted to loopback, CORS is explicit, and security headers remain enabled. Local access is intended for the PC owner. Do not bind services to `0.0.0.0` or expose them through a router/firewall.

The local job queue uses SQLite transactions and worker leases. The current worker task imports official IMDb bulk datasets only when the personal-use licensing gate is enabled and files are present. MangaDex title and chapter metadata can be discovered directly from its public API in Discovery; chapter metadata imports are explicit and do not download page images.

CatalogDesk can connect directly to a ComicK account through its official OAuth Library API. Register a public app and exact loopback callback, then set `COMICK_CLIENT_ID` in `.env`; see [ComicK integration setup](docs/COMICK_INTEGRATION.md). OAuth tokens are encrypted with current-Windows-user DPAPI. Manga/anime library read and explicitly approved status/progress/rating writes are supported after consent. The official episode-creation mention has no reviewed public request schema, so episode creation is disabled; chapter publishing is unsupported.

The **ComicK library manager** (`/comick/manage`) supports reviewed bulk status changes and unfollowing titles from your own library. Unfollowing removes the personal follow entry and can also remove saved notes, ratings, and custom-list membership. It does not delete catalog episodes, chapters, or titles. Each batch is previewed and confirmed, then processed sequentially with per-item results; removals are only shown successful after a follow-up read confirms absence. See [API docs](docs/API.md) for the workflow endpoints.

The **Discovery** page searches the local catalog and MangaDex's public catalog, plus enabled IMDb data and ComicK's OAuth title lookup. MangaDex titles can be imported with their aliases, source ID, provenance and raw provider observation; the selected title's language-filtered chapter metadata can then be previewed or imported into SQLite. Pagination completeness is shown, and incomplete listings are not treated as missing content. CatalogDesk does not accept ComicK website cookies: current [ComicK developer docs](https://comick.dev/docs) say not to request or use session cookies as API credentials. The ComicK Tools cookie workflow is a reference only and is not an official ComicK API authentication method.

## Operations

```powershell
.\scripts\windows\status.ps1
.\scripts\windows\cleanup.ps1 -Report
.\scripts\windows\cleanup.ps1 -DryRun
.\scripts\windows\backup.ps1
.\scripts\windows\restore.ps1 -Backup 'catalogdesk-<timestamp>.zip'
.\scripts\windows\test.ps1
```

Restore is preview-only unless `-Apply` is specified. Applying requires the app stopped and a typed confirmation; it creates a safety backup first. See [backup and restore](docs/BACKUP_RESTORE.md).

## Existing MongoDB data

MongoDB is not used at runtime. If older data exists, preserve its source and export catalog collections as JSON using the appropriate `mongoexport --jsonArray` commands. The additive importer does not connect to or modify MongoDB, and does not import obsolete authentication collections. Keep old database files, backups and Docker volumes until imported CatalogDesk data has been checked and backed up. See [Windows local setup](docs/WINDOWS_LOCAL_SETUP.md).

## Tests and current limits

Backend tests use temporary or in-memory SQLite fixtures and cover unauthenticated local catalog access, CSRF/origin protections, catalog CRUD, source IDs, IMDb reconciliation, jobs, cleanup, SQLite concurrency, persistence, JSON migration and backup/restore. Frontend lint and production build run with `scripts\windows\test.ps1`.

IMDb bulk/GraphQL features retain their licensing gates. MangaDex title search, title import and English chapter metadata import were live-verified on 2026-12-02 against the public API using an isolated in-memory SQLite catalog; the owner's database was not modified. This does not verify other titles/languages or continuous availability. ComicK OAuth/library behavior is still not live-verified against an account, and its separate public Catalog API remains unwired because its official schema was inaccessible. AniList, Jikan/MAL, AniDB, MangaBaka, MangaUpdates, TVDB and TMDB are not functional connectors in this checkout. Anime episode discovery, episode-title/runtime completion from a live provider, anime season completeness, automated recurring provider discovery, broad title completion, external publishing, timeline capture and browser end-to-end coverage remain incomplete. A successful local startup does not represent a live provider check.

The **Duplicates** section reports exact normalized title collisions within the same catalog scope. It is an advisory review tool and will not merge or delete records. See the [ComicK Tools comparison](docs/COMICK_TOOLS_COMPARISON.md) for the reference audit, licensing decision and provider boundaries.

The **Scan Completeness** page compares page-number and page-count manifests that you provide from authorized sources. It can flag incomplete listings, source-reported unavailable pages, differing counts and page hashes. These are possible discrepancies, not proof that scans are missing. The feature stores page metadata only and does not fetch, decrypt, proxy or transfer chapter images.

## Pinned stack

Python 3.11+, FastAPI 0.115.12, Pydantic 2.14.4, built-in `sqlite3`, Node 24, Next.js 15.5.29, React 19.1.0 and TypeScript 5.8.3. Python pins are in `backend/requirements.txt`; frontend pins are in `frontend/package-lock.json`.

## Documentation

- [Windows local setup](docs/WINDOWS_LOCAL_SETUP.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Database schema](docs/DATABASE_SCHEMA.md)
- [API](docs/API.md)
- [Security](docs/SECURITY.md)
- [Backup and restore](docs/BACKUP_RESTORE.md)
- [Temporary storage cleanup](docs/STORAGE_CLEANUP.md)
- [Provider integrations](docs/PROVIDER_INTEGRATIONS.md)
- [IMDb licensing and connector](docs/IMDB_CONNECTOR.md)
- [ComicK account integration](docs/COMICK_INTEGRATION.md)
- [Testing](docs/TESTING.md)
- [SQLite migration plan](docs/SQLITE_MIGRATION_PLAN.md)
- [Implementation progress](docs/IMPLEMENTATION_PROGRESS.md)
