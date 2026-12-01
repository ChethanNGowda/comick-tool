# Implementation progress

## Windows setup rerun fix â€” 2026-12-01

- Fixed `scripts/windows/setup.ps1` so it no longer invokes `python -m venv` against an existing environment. On Windows, this failed when backend/worker processes had the venv executable loaded.
- Setup now verifies and reuses a working venv. If the venv is unusable, it checks for project Python/Node processes and will not disturb an in-use environment; when safe, it preserves the old venv at a timestamped recovery path before creating a replacement.
- Setup skips Python and Node dependency installation while CatalogDesk processes are using those environments. It continues to preserve `.env` and local SQLite data.
- Verified by running `scripts\windows\setup.ps1`: exit code 0, reused Python 3.12.10 venv, left dependencies unchanged because project processes were detected, kept `.env`, and completed configuration validation.
- `scripts\windows\status.ps1` reported the frontend stopped and the backend health responding on loopback. No live process was stopped. A second app start may be refused while the existing backend owns port 8000.

## 2026-12-01 â€” Workflow rework increment: catalog sections and scan manifests

### Implemented

- Added distinct Manga & Manhwa and Comics & Webtoons catalog routes and the Scan Completeness navigation destination.
- Added SQLite-backed `scan_manifests` observations tied to active chapters, with edition/language grouping, provider label, expected page count, page-number entries, optional file metadata and SHA-256 values, and source-check completeness.
- Added `POST /api/scan/manifests`, paginated `GET /api/scan/manifests`, and `GET /api/scan/completeness`. The API compares supplied manifests and marks page-count/hash differences as possible discrepancies. Incomplete source checks produce unconfirmed gaps, never missing-page findings. Confirmed status is limited to a successfully completed source check's own report; no image is fetched or examined.
- Added a Scan Completeness page to view reports and save a source listing from an authorized export/record. Added an append-only audit event for each saved manifest, logical lookup indexes and application schema migration marker 5. No physical SQLite table rewrite or existing-record migration was needed; current document tables and data are preserved.
- Audited the public Comix API documentation. The described wrapper returns title/chapter metadata but also dynamically signs/decrypts page image URLs and proxies images. Its public docs do not establish permission for this use or rate-limit/reliability guarantees, so it remains disabled and no requests are made to it.

### Verification

- `scripts\\windows\\test.ps1`: 87 backend tests passed; frontend ESLint had zero errors and 7 existing warnings; Next.js production build passed and generated `/scan` and `/comics` routes.
- New tests cover page manifest persistence and chapter association, duplicate/invalid page rejection, cross-source page-count/hash discrepancies, source-reported unavailable pages, and incomplete-source handling.
- Tests use isolated in-memory SQLite. No actual ComicK, Comix or other provider call was made, and no live browser or on-disk user database startup/persistence check was performed for this increment.
- A fresh backup was taken before the continuing workflow work at `data/backups/catalogdesk-20261201-155953-567402.zip`; no restore or deletion was run.

### Still incomplete in the broader rework

- This increment does not implement cross-provider manga/anime discovery or chapter/episode comparison, external provider auto-discovery, volume records, image/page file inspection, actual source-provided manifests, chapter/episode publishing, or the full reusable add wizard across every requested format.
- Anime and ComicK Add workflow remain limited to documented ComicK title search and library operations; the other listed providers are not live connectors.
- The Scan Completeness report only compares manifests supplied to CatalogDesk. A provider outage or missing manifest is not evidence of missing pages.
- The broader project rework is in progress and is not complete.

Updated 2026-12-01 after removing the local account and login requirement.

## Direct ComicK account integration

- Implemented the documented OAuth 2.0 Authorization Code flow for a public/native client with S256 PKCE, five-minute one-use state, exact loopback callback, token exchange, user profile, status/scopes/expiry display, refresh and disconnect/revocation.
- Access/refresh tokens and pending PKCE verifiers are protected with current-user Windows DPAPI before persistence in SQLite. Rotating refresh attempts are serialized; a process crash or ambiguous refresh response blocks reuse and requires reconnect.
- Added direct ComicK title search/details by stable HID, manga/anime personal library pagination, per-entry read, explicit `library:write` add/update for status/progress/rating, HID mapping to local series, read-only remote/local preview, provider health listing and local ComicK operation history.
- Added a dedicated Connections â†’ ComicK page; it clearly separates local catalog records, remote library changes, anime episode creation and chapter publishing. Library writes require UI confirmation plus API `confirmed: true` and the granted scope.
- Reviewed the official docs: they mention `episodes:create`, app opt-in and current uploader eligibility but the public docs inspected do not define a creation endpoint/request schema. Episode creation is disabled. No official chapter create/upload endpoint/schema was found; chapter publishing is marked unsupported.
- Added no database reset or existing record changes. Startup applies idempotent SQLite indexes and schema migration version 4. Existing `COMICK_CLIENT_ID` is not configured, so OAuth/live service verification awaits the owner's registered app.

## Verification for ComicK integration

- Final `scripts\windows\test.ps1` run: 78 backend tests passed. Frontend ESLint completed with zero errors and six pre-existing `<a>` navigation warnings; Next.js production build passed and includes `/connections/comick`.
- Local live checks after a managed restart: application status is healthy on loopback; `/api/comick/status` returns `not_configured` without token fields; `/api/sources` lists ComicK; `/connections/comick` returns HTTP 200. OAuth start without the required CSRF token returns HTTP 403. The test script's production build temporarily invalidated the concurrently running Next.js development chunks; the managed frontend was restarted and the page returned 200 afterward.
- Windows DPAPI was exercised with a local encrypt/decrypt round-trip. Backup was created and validated at `data/backups/catalogdesk-20261201-151930-106895.zip`; restore preview validated the archive without applying it.
- SQLite comparison against that pre-integration backup found no changes to existing document collections; the only count increase was the expected fourth `schema_migrations` document for the additive integration schema. The current database passes through startup health checks.
- Corrected PowerShell backup/restore invocation to use Python module execution so imports resolve from `backend`. No database reset or restore was applied.
- No ComicK app client ID is configured. No real OAuth, ComicK API read/write, episode creation, or chapter publishing request was made. Provider behavior is verified with mocked tests only; live provider verification awaits app registration and user consent.

## ComicK Tools comparison increment

- Audited the reference repository at commit `43ea5d6` (2026-11-11), including its Crunchyroll season formatter/uploader, ComicK API client, bulk deletion, job/run UI, settings and security requirements. Its license is GPL-3.0. No source was copied.
- Added `docs/COMICK_TOOLS_COMPARISON.md` with capability-by-capability status and integration boundaries. Reference workflows depend on a pasted ComicK session cookie and website endpoints; the Crunchyroll source workflow copies a browser response. These mechanisms are not adopted because the project requires documented and authorized APIs.
- Added a read-only `/api/duplicates` report and `/duplicates` review page. It finds exact normalized title collisions within scoped series/season/episode/chapter records, provides record and series context, and never changes or merges data.
- The report scans up to 20,000 active records per type and explicitly returns/shows `scan_complete: false` if a safety cap is reached.
- Added duplicate report API tests covering grouping, archived items and no mutation.

## Verification for this increment

- `scripts\windows\test.ps1`: passed, 55 backend tests; ESLint completed with no errors (existing anchor warnings); Next.js production build passed and includes `/duplicates`.
- The new duplicate-report tests use isolated in-memory SQLite, verify normalized title grouping, ignore archived/empty-title records, and confirm no records are mutated.
- The existing suite covers file-backed SQLite persistence/restart, jobs/recovery, cleanup safety and backup/restore fixtures. Those tests use isolated data and did not alter the owner's catalog.
- Restarted the managed local app and verified live `GET http://127.0.0.1:8000/api/duplicates` returned `200`, `scan_complete: true`, and zero groups in the current database; `GET http://127.0.0.1:3000/duplicates` returned `200` and rendered the page. The configured file-backed SQLite remained 1,355,776 bytes; no catalog writes were made.
- No live external provider request was performed. No browser E2E test suite exists; the page was verified by production build and live HTTP, while the API grouping behavior was verified by integration tests.
- Files changed for this increment: `backend/app/api/routes.py`, `backend/tests/test_duplicate_report.py`, `frontend/src/app/duplicates/page.tsx`, `frontend/src/components/catalog-page.tsx`, `docs/COMICK_TOOLS_COMPARISON.md`, `docs/PROVIDER_INTEGRATIONS.md`, `docs/API.md`, `README.md`, and this progress file.

## Change completed

- Removed the Next.js middleware login gate, login form/page, session-checking shell, logout controls and login-only styles. The root route opens the dashboard directly; the old `/login` URL now redirects to `/`.
- Removed FastAPI owner login/session routes, session authentication middleware, password verification, login throttling and owner initialization CLI. Removed auth-only environment settings and Argon2 dependencies.
- Replaced the authenticated API gate with local request security: loopback Host validation, configured-origin validation, double-submit CSRF for mutations, explicit loopback CORS and security headers. The frontend obtains the CSRF cookie/token automatically before its first mutation.
- Removed creation of owner/session/throttle indexes from startup. The Mongo JSON importer no longer imports authentication collections.
- Updated README, setup, API, schema, architecture, security, migration and testing documentation. Windows startup remains bound to `127.0.0.1`.

## Existing data preservation

- Inspected the existing SQLite file read-only before and after the change. It remained 1,355,776 bytes; the legacy `auth_owner` collection still contains one record. No row values were read or displayed. No data-deletion/reset operation was issued, and automated feature tests use temporary databases. The old authentication data is inert and the app no longer queries it.
- The project directory has no Git metadata, so `git status` and a Git diff are unavailable. Changes were made directly to existing files; the existing `.env` was filtered only to remove the four obsolete `AUTH_*` settings while preserving its other lines and values.

## Verification

| Check | Result |
|---|---|
| `scripts\windows\test.ps1` | Passed: 53 backend tests; frontend ESLint completed with 6 existing anchor-navigation warnings and no errors; Next.js production build completed successfully. Backend emitted one Starlette/AnyIO deprecation warning. |
| Local process restart | Passed: managed PowerShell stop/start returned success; backend, frontend and worker reported running; SQLite health reported connected. |
| Live local HTTP | Passed: `http://127.0.0.1:3000/` returned 200 and dashboard content; `/api/dashboard` and `/api/catalog` returned 200 without login; legacy `/login` returned 307 to `/`. |
| Live CSRF | Passed: `/api/security/csrf` returned 200 and a `SameSite=Strict` cookie; a token-bearing anonymous catalog mutation reached schema validation (422 for intentionally empty body), confirming no login gate and no record creation. |
| Automated request-security tests | Passed: unauthenticated catalog/dashboard access, removed auth endpoints, CSRF enforcement, allowed/denied origins, loopback Host rejection and security headers. Catalog create/read in the protected app fixture succeeded with CSRF and no session. |
| Other backend coverage | All 53 tests passed, including jobs/import handling, storage cleanup, SQLite persistence/concurrency and backup/restore fixtures. No backup/restore was run against the user's actual catalog. |

## Files changed

- Backend security/API/configuration: `app/core/security.py`, `app/core/config.py`, `app/main.py`, `app/api/routes.py`, `app/database/catalog.py`; removed `app/api/auth_routes.py`, `app/database/redis_client.py`, and `scripts/initialize_owner.py`.
- Backend tests/dependencies/import: removed `tests/test_auth.py`; added `tests/test_local_security.py`; updated `tests/test_media_api.py`, `requirements.txt`, and `scripts/import_mongo_export.py`.
- Frontend: `src/lib/api.ts`, `src/app/layout.tsx`, `src/app/globals.css`, `src/app/sources/page.tsx`, `next.config.ts`; removed `src/middleware.ts`, `src/components/auth-shell.tsx`, and `src/app/login/page.tsx`.
- Configuration/docs: `.env`, `.env.example`, `README.md`, and the installation, Windows setup, security, API, API overview, architecture, database schema, backup/restore, testing, SQLite migration and IMDb connector documentation.

## Remaining limitations

- No interactive browser automation suite exists; the live check used HTTP against the actual local Next.js and FastAPI processes. Frontend lint/build passed.
- Removing authentication means any process or user able to connect to the PC's loopback services can access CatalogDesk. Keep the application loopback-only and Windows account private; no network exposure is supported.
- Existing legacy account/session/throttle records, if present, are intentionally preserved and unused. Remove them only through a separately backed-up, explicitly requested data migration; this change did not alter them.
- Live external provider access/licensing was not tested. Existing connector limitations remain as listed in [provider integrations](PROVIDER_INTEGRATIONS.md).

## Startup

From Windows PowerShell, run `scripts\windows\setup.ps1` once as needed and `scripts\windows\start.ps1` to open the dashboard at `http://127.0.0.1:3000`. No account initialization step is required. Use `scripts\windows\stop.ps1` to stop only CatalogDesk-managed processes.

## Trusted workflow registry and ComicK mass library management (2026-12-01)

### Implemented

- Added a declarative, shipped JSON workflow registry with Pydantic validation and a fixed handler allow-list. Tool definitions cannot execute arbitrary scripts, Python modules, filesystem paths, or provider URLs.
- Added a provider adapter boundary with normalized ComicK error classes. ComicK remains the only provider adapter; other sources are not reported as live integrations.
- Added persistent one-use tool previews that expire after ten minutes, explicit approval checks, atomic preview consumption/job creation, a `tool_id` on tool jobs, and unified run history.
- Added a ComicK bulk library management screen to read followed titles, select titles, preview status updates or unfollows, confirm exact operations, queue the batch, and follow per-item results.
- Updated the common History page to combine catalog audit changes with tool job/report history from the shared run endpoint.
- Added official ComicK `DELETE /me/library/{hid}` for unfollowing the connected owner's follow only. Already absent titles are skipped. The worker checks current persisted write permission for each item, pauses on permission/auth/rate limits, and verifies successful removal with a follow-up GET. Ambiguous delete results are marked uncertain and are never automatically retried.
- Documented that ComicK unfollow also removes the personal follow record's saved notes, rating, and custom-list membership. No catalog title/chapter/episode delete operation was added.
- The workflows do not reuse ComicK Tools code. The GPL-3.0 repo remains a functional reference; browser cookies and undocumented website endpoints remain excluded.

### Verification

- Phase A backup was created and validated before this implementation increment: `data/backups/catalogdesk-20261201-162141-308821.zip`. No database reset, restore, schema rewrite, or owner catalog mutation was performed for these workflow/UI changes.
- Targeted tests: 29 passed for trusted tool definitions, preview/approval, ComicK queue behaviors, verified unfollow, already-absent skip, provider permission failure, client errors and API validation.
- Full backend: `python -m pytest -q -p no:cacheprovider` â€” 97 passed.
- Frontend: `npm run lint` completed with zero errors and six warnings in existing pages (`<img>` and anchor navigation); `npm run build` passed and generated `/comick/manage` and the unified History page.
- Read-only SQLite `PRAGMA integrity_check` against the configured local database returned `ok`.
- Live ComicK: not tested. No OAuth consent or real provider request was performed. All ComicK behavior in this increment was verified with mocks.
- Live application startup / SQLite persistence / worker recovery / backup restore were not rerun for this UI/queue increment; prior evidence remains in earlier progress entries. No database schema or owner catalog data was changed in this increment.

### Files changed

- Backend: `app/tools/definitions/comick.library_mass_management/tool.json`, `app/tools/routes.py`, `app/api/comick_routes.py`, `app/jobs/comick_library.py`, `app/connectors/comick/client.py`, `app/providers/comick.py`, and workflow/queue tests.
- Frontend: `src/app/comick/manage/page.tsx`, `src/app/imports/page.tsx`, and `src/components/app-header.tsx`.
- Documentation: `README.md`, `docs/API.md`, `docs/DATABASE_SCHEMA.md`, `docs/PROVIDER_INTEGRATIONS.md`, `docs/COMICK_TOOLS_COMPARISON.md`, and this progress file.

### Remaining limitations

- `episodes:create` is not implemented because the current official docs specify permission prerequisites but do not document the creation endpoint/request schema. Manga chapter creation/upload is not supported by the reviewed official API docs.
- No authorized Crunchyroll API/export ingestion or generalized external provider workflows were implemented in this increment. Provider discovery, richer metadata import, and cross-provider automation remain incomplete.
- The official ComicK library documentation states that a successful DELETE is `204` and repeat deletes are also `204`; CatalogDesk still verifies through GET and only reports verified absence. See [ComicK Library API](https://comick.dev/docs/library) and [OAuth reference](https://comick.dev/docs/oauth).

## Audit and universal discovery increment (2026-12-01)

### Audit and baseline

- Read the attached project master prompt, README, architecture/provider docs, implementation progress, actual route/client/schema/UI implementations, and current process/database status. The local services were managed and healthy; this change preserved the running app until code verification.
- Confirmed there is no Git metadata in the project, so Git status/diff is unavailable. Did not modify `.env`, delete files, reset SQLite, or migrate data.
- Baseline before changes: backend `python -m pytest -q -p no:cacheprovider` passed 97 tests; frontend lint returned zero errors and six existing warnings; SQLite `PRAGMA integrity_check` returned `ok`.

### Implemented

- Added provider-aware universal search for `source=imdb|comick|all`, plus ComicK manga/anime type. The interface now merges local catalog records with the active external results, shows providers checked/unchecked and failure details, and supports debounced search.
- ComicK catalog results use stable HIDs, title variants, descriptions, cover URL, year, and provenance. Search calls the existing shared ComicK OAuth adapter and requires the documented `library:read` scope. Source monitoring records bounded-search coverage, pagination state, result counts, and request success/failure.
- Added explicit ComicK-to-local import: re-fetch by HID from the provider, validate source values, and atomically save a canonical series, ComicK external ID, localized aliases, provenance, and a separate metadata-source observation. Duplicate ID/title conflict does not overwrite existing data.
- Added the Discovery import endpoint and tests for alias/ID/provenance storage, separate observations, duplicate protection, missing permission, and 429 behavior with no partial record.
- Moved ComicK library management out of the primary global navigation. Existing OAuth/library workflows remain accessible through Tools and Connections, consistent with the local-catalog focus.
- Kept OAuth; no website session-cookie field or credential path was added. Current ComicK docs explicitly state that app integrations use OAuth and must not use a website session cookie.

### Provider decisions and blockers

- ComicK officially documents OAuth title search/details and a separate public Catalog API for search/chapter browsing. The Catalog API explorer/schema was inaccessible in this environment (HTTP 403); its chapter endpoint schema was not guessed. Chapter discovery remains incomplete pending a retrievable official schema.
- ComicK's `episodes:create` scope prerequisites are documented, but a create request schema is not; episode publishing remains disabled.
- AniList is not enabled because its [current API terms](https://docs.anilist.co/guide/terms-of-use) prohibit use in competing, non-complementary anime/manga list or tracker services, which conflicts with CatalogDesk's core purpose.
- Jikan's maintainers announced that the shared public API was discontinued effective 2026-10-01 in [issue #613](https://github.com/jikan-me/jikan-rest/issues/613). Do not call it as a live provider.
- Other provider connectors remain unimplemented. No external source was marked connected based on a mock.

### Verification after changes

- Backend: `python -m pytest -q -p no:cacheprovider` â€” 101 passed (includes existing tests plus two new discovery API tests).
- Frontend: `npm run lint` â€” zero errors, five existing warnings; `npm run build` passed with `/search` and `/sources` routes.
- ComicK provider tests use mocked API responses. No OAuth account or live ComicK catalog operation was used in this increment.
- Live local restart completed with `scripts\windows\stop.ps1` and `start.ps1`. Fixed worker process tracking so managed state records its executable path; stop falls back to the expected project virtual-environment path for older state entries. Verified old worker processes were gracefully stopped, then the new backend/frontend/worker reported healthy and managed. Dashboard and `/search` both returned HTTP 200; `/api/health` returned `ok` with SQLite. A one-character all-provider search verified the route response without triggering any provider call.
- Read-only `PRAGMA integrity_check` against the real project database returned `ok`. No schema migration, import, catalog mutation or database reset was performed by this increment; all feature tests used in-memory SQLite.

### Files changed

- Backend: `app/api/routes.py`, new `app/api/discovery_routes.py`, `app/api/comick_routes.py`, `tests/test_comick_library_api.py`, and new `tests/test_discovery_import.py`.
- Windows process management: `scripts/windows/start.ps1` and `scripts/windows/stop.ps1`.
- Frontend: `src/app/search/page.tsx`, `src/app/sources/page.tsx`, `src/components/app-header.tsx`.
- Documentation: `README.md`, `docs/API.md`, `docs/PROVIDER_INTEGRATIONS.md`, `docs/COMICK_TOOLS_COMPARISON.md`, and this progress file.

### Status

- Universal local + enabled-provider search/import: implemented and mocked-tested; not live-provider verified.
- Cookie-based ComicK authentication: intentionally not implemented; official ComicK documentation rejects this integration method. Existing OAuth remains.
- Chapter and episode provider discovery: incomplete. No undocumented endpoint has been guessed.
- Project master prompt overall: incomplete; continue with officially documented, permitted sources and exact schemas.

## Strict product correction and MangaDex discovery (2026-12-02)

### Stage 1 — Repository audit

- Inspected current Git branch and working tree (`main`, starting commit `493139a`, clean before edits), source tree, route and connector registry, canonical schemas and SQLite persistence, frontend navigation/search/import/status views, README and architecture/provider/API/Windows docs.
- Baseline: backend 101 passed; frontend lint zero errors/five existing warnings; Next.js production build passed; read-only SQLite `PRAGMA integrity_check` returned `ok`.
- Current `data/database/catalogdesk.sqlite3` was 1,400,832 bytes with the existing migration records, catalog collections and legacy auth-related collection names. No records, schema or settings were changed. Existing validated backup was retained.
- Confirmed the main product gap: before this increment, the only active catalog provider adapters were IMDb and ComicK. Anime episode discovery from a live provider, universal source comparison and provider-backed completeness were not implemented. The Missing and Title Completion screens were local-field-gap views, not source crawlers; their labels were clarified.
- ComicK personal-library synchronization and mutations existed in navigation and were visually prioritized. They remain in code but are no longer primary navigation or the default Import Queue experience.
- ComicK Tools' cookie workflow was compared with current official ComicK docs. Current docs require OAuth for the Library API and explicitly say not to use a website session cookie as an API credential. Cookie input was therefore not implemented. The separate public Catalog API is documented by ComicK but its official explorer/schema returned HTTP 403; no routes were guessed.

### Stage 2 — Product direction correction

- Updated primary navigation to emphasize dashboard, discovery, manga, comics, anime/episodes, chapters, local gaps, scan completeness, duplicates, sources, local import queue and history. Removed Tools and ComicK Connections from primary navigation; settings still links to optional ComicK connection. No code or provider data was deleted.
- Import Queue now lists local jobs independently and no longer calls ComicK library queues as a prerequisite. It links to Discovery instead of the ComicK add flow. ComicK personal-library operations remain optional legacy functionality outside the main path.
- Updated Missing and Title Completion descriptions to state their true local-only behavior.

### First safe core discovery increment — MangaDex

- Added a public MangaDex v5 read-only connector. It searches titles, fetches title details and retrieves translated-language chapter feeds using the documented manga/feed API shape. It sends no cookies or credentials and never retrieves chapter image data.
- Added explicit series import and selected-language chapter import to existing SQLite collections. Original/English/alternate title variants, author/artist, genres, stable provider IDs, provenance and raw observations are retained. Duplicate chapter uploads are grouped by canonical number/language while each source ID/observation remains separate.
- Existing canonical chapter fields are not overwritten. Unnumbered records stay explicitly unnumbered. Provider request errors remain failed/unknown; a capped/paginated listing is marked incomplete, never treated as missing. A single import is capped at 10,000 source rows and one-request-per-second pace.
- Added search UI controls for MangaDex, chapter preview, and explicit series/chapter metadata import; added MangaDex source monitoring. No database migration was needed.

### Bugs found and fixed

- Pagination cap test exposed that a defensive provider could return more rows than the requested page size; response acceptance now enforces the 10,000-row bound and reports incomplete coverage.
- `original_title` normalization could fall back to English when MangaDex lacked a title in the exact original-language key. It now uses the source's original-language title or its romanization only; English remains separate.
- Full regression first exposed an outdated source-list expectation after adding MangaDex and a stale frontend reference after the ComicK queue was removed from the import page. Both were fixed and full checks rerun.
- Unnumbered chapter records were initially classified as special. They are now explicitly `un-numbered` rather than receiving an unsupported type.

### Verification

- Backend: `python -m pytest -q -p no:cacheprovider` — **108 passed, 1 dependency deprecation warning**.
- Frontend: `npm run lint` — **0 errors, 5 existing warnings**; `npm run build` passed after stopping the dev server and includes updated `/search`, `/imports`, and `/sources` routes.
- Live provider: MangaDex title search and English chapter-feed GETs succeeded on 2026-12-02. The CatalogDesk search → series import → chapter import flow also succeeded against the real public MangaDex API with isolated in-memory SQLite: 1 series, 18 canonical chapter rows from 19 source uploads, 20 external IDs and 20 raw observations. Isolated DB health passed. No writes touched `data/database/catalogdesk.sqlite3`.
- Automated tests cover request shape, no cookies/ambient proxy use, title variants, author/artist/genre mapping, chapter data, duplicate source uploads, stable external IDs, provenance, manual verified-field protection, source failure, invalid IDs and incomplete pagination.
- ComicK account/API requests were not performed. No anime provider was live-tested. The managed worker/backend/frontend were stopped and restarted with the Windows scripts. `/api/health` reported SQLite/job-queue health; the live OpenAPI document exposed the MangaDex chapter import route; `/`, `/search`, `/sources`, `/imports`, `/missing`, and `/title-completion` each returned HTTP 200. Both listeners were confirmed on `127.0.0.1`; the status script reported all three managed processes running. Read-only SQLite integrity remained `ok`, with no catalog rows changed.
- Fixed `stop.ps1` for legacy backend process records with a null executable path. It now verifies the expected project Python path and stops a port-8000 uvicorn child only when it belongs to the verified CatalogDesk backend process. A clean stop/build/start cycle now succeeds. An initial build attempted while the dev server was running failed from `.next` output contention; after stopping managed processes, the full test script passed and the production build succeeded.

### Files changed in this increment

- Backend: new `app/connectors/manga/mangadex/` client/normalizer, `app/providers/mangadex.py`, `app/providers/registry.py`, `app/api/discovery_routes.py`, `app/api/routes.py`, new `tests/test_mangadex.py`, and `tests/test_health.py`.
- Frontend: `src/app/search/page.tsx`, `src/app/imports/page.tsx`, `src/app/sources/page.tsx`, `src/app/missing/page.tsx`, `src/app/title-completion/page.tsx`, `src/app/globals.css`, and `src/components/app-header.tsx`.
- Documentation: `README.md`, `docs/API.md`, `docs/PROVIDER_INTEGRATIONS.md`, `docs/WINDOWS_LOCAL_SETUP.md`, new `docs/PROJECT_AUDIT_2026-12-02.md`, and this file.

### Current status and remaining work

- MangaDex manga title/chapter discovery: implemented, automated-tested and live-verified for the exercised title and English feed. This does not verify all MangaDex titles, languages or future API availability.
- ComicK website-cookie connection: blocked by current official authentication guidance and not implemented. Existing OAuth Library API remains available for optional legacy personal-library features; no live account test was run.
- ComicK separate public Catalog API: not implemented until the official schema is retrievable and can be implemented without guessing.
- Live anime episode title/runtime discovery, anime season completeness, Crunchyroll metadata import, generalized provider matching, provider-backed missing-content checks and recurring MangaDex jobs: not implemented.
- No commit or push was made. `.env`, the live SQLite database, backups and local media remain untouched.
