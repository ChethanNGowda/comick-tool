# SQLite migration inspection and plan

## Inspection findings

- The backend has no SQLAlchemy integration or SQLAlchemy dependency. Python `sqlite3` is available from the supported Python runtime.
- MongoDB was the prior primary store, accessed through PyMongo in catalog CRUD/audit/aliases/external IDs, media metadata, IMDb source observations/status, source monitoring, local queue/worker, cleanup, health, import and status scripts.
- At inspection, `pymongo==4.13.0` and `mongomock==4.3.0` were pinned; Redis/Celery packages were also present and the local worker used a Mongo-backed queue. These dependencies were removed from the normal runtime/test manifests and the queue is SQLite-backed.
- At the time of migration, Mongo-style access exposed catalog, identity/provenance, queue, media and history collections. Some were created lazily. Old owner/session collections, if present in exports or SQLite, are now unused and preserved as legacy data.
- CRUD uses Mongo query/update operators, cursors, uniqueness indexes and `find_one_and_update`; IMDb persistence uses bulk `ReplaceOne`. These operations require a compatibility-preserving SQLite repository conversion, not merely a URL change.
- `data/database` and `data/backups` exist but contain no files at inspection time. This is not evidence about a MongoDB database or the prior Docker named volume.
- This project and its parent have no Git metadata, so Git status and commit history are unavailable. No source files or data were removed during inspection.
- `mongod`, `mongosh`, Docker and a MongoDB Windows service are absent, and ports 27017/27018 are closed. The old Compose volume therefore cannot be enumerated or exported here. It must remain untouched.
- The project `.env` exists. Its contents were not displayed. The SQLite migration must preserve it and must not depend on Mongo values at startup.

## Migration approach

1. Add a project-local SQLite database at `data/database/catalogdesk.sqlite3`, using only the Python standard library. Enable foreign keys, WAL, busy timeout, and explicit transaction handling for every connection.
2. Convert the collection-shaped service boundary to SQLite while preserving REST response shapes and frontend expectations. Store JSON-compatible document bodies with stable IDs and add relational identity/link tables and indexed typed keys for unique IDs, catalog relationships, source IDs and job claiming. Validate foreign-key links for series/seasons/chapters/episodes and use transactions for compound catalog/import operations.
3. Convert atomic job claim, heartbeat, cancellation, retry/recovery, cleanup queries and IMDb observation upserts to SQLite statements/transactions.
4. Implement SQLite online backup through `sqlite3.Connection.backup`, archive validation, restore preview, safety backup, and a non-destructive importer for exported MongoDB JSON collections. Do not delete or overwrite old MongoDB data, Compose volumes, or existing backups.
5. **Completed:** removed PyMongo, mongomock, Redis and Celery from runtime/test requirements and active app/test/Windows startup paths. Kept an explicitly optional legacy Compose definition/export helper for owner-controlled old-volume preservation.
6. Update Windows setup/start/stop/status/backup/restore scripts for a single SQLite-backed API plus local worker and frontend. No MongoDB process/service is started; all HTTP services remain loopback-bound.
7. **Completed for local migration verification:** backend tests, frontend lint/build, Windows PowerShell parser checks, actual local API/frontend/worker startup and stop, SQLite health, and project-file persistence through restart. Owner authentication was subsequently removed; provider access remains separately unverified.
