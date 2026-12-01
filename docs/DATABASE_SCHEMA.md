# Database schema

The runtime database is SQLite at `data/database/catalogdesk.sqlite3` by default. Python's builtin `sqlite3` connects without an external database server. Canonical record IDs are UUID strings; timestamps are UTC. Catalog deletion archives records rather than physically deleting them.

The SQLite schema consists of:

| Table | Purpose |
|---|---|
| `collections` | Logical collection names, retaining compatibility with the existing document-oriented API models. |
| `documents` | Collection name, string ID and JSON document body. Composite primary key prevents duplicate collection IDs. JSON1 paths support queries and expression indexes. |
| `catalog_links` | Typed links among series, seasons, chapters, episodes, external IDs, aliases, metadata observations, audit rows and media assets. Foreign keys cascade from deleted link owners and restrict deletion of referenced catalog records. |
| `catalogdesk_migrations` | Version, application timestamp and migration description for the physical SQLite schema. |

Logical collections stored as document rows:

| Collection | Purpose and important fields | Indexes/constraints |
|---|---|---|
| `series` | Canonical title, original/English titles, language, content kind, genres, authors/artists, release dates, relationships, provenance, verified fields and archive state | title; type + title; unique sparse type + normalized title |
| `seasons` | Series ID, season number, titles and release data | unique series + season |
| `chapters` | Series ID, string chapter label, volume, title, language, release date, page count and estimated reading time | unique series + number + language |
| `episodes` | Series/season IDs, season/episode/absolute numbers, localized titles, runtime, dates, type and provenance | unique series + season + episode + type |
| `external_ids` | Provider ID mapped to canonical type/ID | unique provider + external ID; record lookup |
| `aliases` | Searchable title variants and normalized form | normalized + record type |
| `metadata_sources` | Timestamped provider observations separate from canonical values | provider + source record + observed time |
| `imdb_source_records` | Immutable IMDb observations with tconst, parent ID, numbering, titles, runtime, provenance and observed time | tconst + observed time; parent + season + episode |
| `source_status` | Provider/mode state, coverage, pagination, counts, errors and last request times | source-defined |
| `audit_logs` | Action, actor, record, before/after values and timestamp | record + time |
| `jobs` | Type/payload/state/priority/attempts/run time/lease/progress/error/result/cancellation/idempotency | state + priority + due time; lease expiry; unique sparse keys |
| `job_schedules` | Persisted uniquely named schedule definitions | unique name |
| `media_assets` | Relative path, category, filename, content type, size, SHA-256, optional relation and source | record type + ID + creation time |
| `scan_manifests` | Authorized per-chapter page-number and file metadata observations, provider label, edition, language and source-check status; does not store or fetch page URLs/media | chapter + edition + language + observation time; series + observation time; linked to chapter with SQLite foreign-key enforcement |
| `tool_previews` | One-use, expiring snapshots for built-in workflow inputs and preflight results; `used_at` is set atomically with job creation | tool + expiry + use state |
| `tool_run_history` | Completed read-only workflow reports such as scan-completeness previews | tool + creation time |
| `schema_migrations` | Application-level catalog/index migration history | unique version |

Persistent jobs created by tool workflows also carry a `tool_id` for unified workflow history. Tool definitions are shipped JSON validated at startup against a Pydantic schema and a fixed handler allow-list. Definitions cannot name Python modules, shell commands, arbitrary paths, or URLs.

## Transactions, concurrency and backups

SQLite enables foreign keys, WAL journaling, full synchronous durability and a 30-second busy timeout. Every write uses `BEGIN IMMEDIATE`; nested catalog operations use savepoints. Catalog mutations and audit history commit together. Job claim/update operations are protected by SQLite write transactions and lease tokens, preventing two local workers from claiming the same pending job. No multi-document Mongo transaction is assumed.

Backups use SQLite's online backup API, validate `PRAGMA integrity_check`, include storage assets and a manifest, and omit secrets. See [backup and restore](BACKUP_RESTORE.md). Mongo JSON imports are additive and transactionally rolled back on failure.

## Referential integrity and provenance

The service validates parent series and seasons; `catalog_links` also protects linked records with foreign keys. External provider IDs are unique across record types. Manual edits to verified fields must explicitly identify corrected fields and audit history stores before/after states. Provider observations never silently replace canonical values.

CatalogDesk no longer uses owner accounts, sessions or login throttles. If a previous version stored documents under `auth_owner`, `auth_sessions` or `auth_login_throttles`, those document rows are intentionally left untouched and are not read by the current application. Startup does not create those collections or their indexes.
