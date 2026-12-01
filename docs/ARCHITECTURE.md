# Architecture

CatalogDesk is a local Windows monorepo. Next.js and FastAPI communicate over loopback HTTP. FastAPI validates REST requests with Pydantic and stores catalog records, source observations, audit history, job queue state and asset metadata in a project-local SQLite database through Python's standard-library `sqlite3` module. Files are stored under `data/storage`.

SQLite connections enable foreign keys, WAL journaling, a 30-second busy timeout and durable synchronization. Nested JSON document bodies preserve existing API/data shapes, while indexed identity keys and `catalog_links` enforce uniqueness and referential integrity. All writes use `BEGIN IMMEDIATE`; nested service operations use savepoints. A database migration table tracks schema evolution and startup only creates tables/indexes, never resets existing content.

## Local jobs

The single-owner local Python worker polls due jobs stored in SQLite. `BEGIN IMMEDIATE` serializes claim operations, which assign a lease token, worker identity, expiration and incremented attempt count atomically. Heartbeats extend leases; expired leases can be recovered; stale workers cannot update after lease replacement. Failures retry with exponential backoff until the configured attempt limit. `run_at` supports delayed scheduling. The worker watches a stop marker and finishes its active job before exit. Tasks include the licensed IMDb bulk importer and explicitly approved ComicK library batches. ComicK batch items are processed sequentially; each result is persisted before advancing, pause takes effect after the in-flight item, and resume continues from saved results. Add operations pre-check the remote library. Ambiguous writes get a read-back verification and are never automatically resent.

## API security

There is no account, login, session or authentication gate. The supported PowerShell scripts bind services to `127.0.0.1`; API Host validation and CORS accept loopback only. Browser mutations use a double-submit CSRF cookie/header, and supplied origins are validated against the allowlist. Security headers remain active. Existing legacy account/session/throttle data, if any, is inert and preserved; startup does not query or recreate it.

## Catalog and observations

- `series` stores canonical titles, type, translations, aliases, relations, provenance and verified fields.
- `seasons`, `chapters` and `episodes` reference series; episodes may also reference seasons.
- `external_ids` maps provider IDs to canonical records with unique provider/ID keys.
- `aliases` holds searchable title variants.
- `metadata_sources` and `imdb_source_records` preserve provider observations separately from owner-edited values.
- `audit_logs` stores before/after changes. Verified manual fields reject ordinary updates.
- `source_status` keeps provider check/coverage state. Failed or partial source checks are not evidence that catalog records are missing.

## Imports and provider access

The initial worker supports only the license-gated IMDb bulk import, which streams official dataset files and persists immutable observations. It records complete/partial source status only after successful processing. Other provider connectors, recurring discovery, broad title completion, publishing and timeline capture are not implemented. No unsupported provider operation is claimed.

## Local file storage and cleanup

The local media API accepts image types only, validates file signatures, writes generated names under configured storage categories, checks quotas, and stores a relative path, hash, size, content type, provenance and optional catalog relation in SQLite. Reads resolve the path under the data root before serving. SQLite online backup snapshots the database; ZIP backups include project storage assets and a manifest but exclude `.env`.

Temporary processing is limited to `data/temp`, `data/cache` and `data/jobs/staging`. The cleaner verifies roots remain under the data root, skips symbolic links, active job references and held ownership locks, applies retention, and writes JSONL activity under `data/logs/cleanup.jsonl`. The worker runs cleanup periodically and after committed jobs; API/worker shutdown run safe passes.

## Migration safety

The application no longer requires MongoDB, Redis or Celery. A one-time additive JSON export importer can migrate preserved Mongo records into SQLite. It preserves source IDs, converts common Mongo Extended JSON types, skips records whose IDs already exist and wraps imports in a transaction. Keep original database files, Docker volumes and backups until migration results and a fresh SQLite restore have been verified.

## High-level component flow

```mermaid
flowchart LR
  UI[Next.js on 127.0.0.1:3000] -->|CSRF on mutations| API[FastAPI on 127.0.0.1:8000]
  API --> DB[(SQLite: data/database/catalogdesk.sqlite3)]
  API --> FS[data/storage]
  API --> Q[(SQLite jobs table)]
  Worker[Local Python worker] --> Q
  Worker --> Provider[Enabled authorised provider]
  Worker --> DB
```
