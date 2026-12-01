# CatalogDesk project audit — 2026-12-02

This audit reflects the checked-out source, API behavior, existing tests and the local SQLite file on December 2, 2026. Status vocabulary follows the product rule: **Implemented** means code and user-facing behavior exist; **Automated-tested** means relevant automated tests pass; **Live-verified** means an authorized or public real provider request succeeded; **Partially implemented**, **Blocked**, and **Not implemented** are not completion claims.

## Repository and preservation checks

- Repository: `ChethanNGowda/comick-tool`, branch `main`, starting commit `493139a`.
- The branch was clean before this audit's changes. No changes were pushed by this task.
- Existing project is the Next.js/TypeScript + FastAPI/Pydantic + built-in SQLite application with local worker, scheduled jobs, filesystem storage, workflow registry and approval previews. These foundations were preserved.
- Existing SQLite file: `data/database/catalogdesk.sqlite3`, 1,400,832 bytes at inspection. Read-only `PRAGMA integrity_check` returned `ok`; schema/migration record remains intact. Existing legacy auth-related collection names were present in the document store, but no records were deleted or modified.
- Existing backup `data/backups/catalogdesk-20261201-162141-308821.zip` remains present. No backup, restore, schema migration, live catalog mutation, `.env` edit or database reset was performed.
- Local app status at inspection was healthy (API/SQLite, frontend and worker managed; no pending or running jobs).

## Feature status before this increment

| Area | Finding |
|---|---|
| Local app foundation | **Implemented; automated-tested.** SQLite persistence, REST CRUD, CSRF/origin checks, loopback launch scripts, local worker, cleanup and backup tools exist. |
| Catalog records | **Partially implemented.** Canonical series/seasons/chapters/episodes and external IDs have CRUD and indexes. Many screens are generic CRUD views, not provider discovery workflows. |
| MangaDex | **Not implemented** before this increment. |
| ComicK | **Partially implemented.** OAuth/PKCE, token storage, profile/library operations and approved personal-library write jobs exist. These were overrepresented in the Discovery and Import Queue user flows relative to the product goal. They were removed from primary navigation and the default import workflow, not deleted. No live ComicK account test was found. |
| ComicK session cookie | The reference ComicK Tools repo asks for a website session cookie and stores it in `.env`. Current official ComicK developer documentation says not to ask for or use a website cookie as an API credential; the official Library API requires OAuth bearer tokens. Cookie entry is therefore **blocked by the provider's documented authentication model** and was not added. |
| ComicK catalog discovery | **Partially implemented.** Existing OAuth title lookup requires `library:read`; it is not the separate unauthenticated Catalog API. The official docs describe public search/detail/chapter browsing, but the API explorer/schema request returned HTTP 403 here. No undocumented route was guessed. |
| IMDb | **Partially implemented; mocked/fixture-tested.** Official TSV processing, reconciliation and licensed GraphQL connector code exist. Bulk import remains opt-in and depends on owner-confirmed individual personal-use terms plus local files; GraphQL requires AWS Data Exchange access. No live IMDb subscription or dataset ingestion was verified in this audit. |
| Anime episodes | **Not implemented as live provider discovery.** Catalog CRUD and IMDb dataset observations exist, but no live-enabled provider currently retrieves season/episode titles and runtimes end-to-end. |
| Reconciliation/completeness | **Partially implemented.** Exact normalized-title duplicate reporting, IMDb episode reconciliation and user-supplied chapter page manifests exist. There is no universal multi-provider identity matcher, provider-backed season completeness engine or global conflicting-metadata review interface. A local blank field is not proof that a provider has no value. |
| Background import | **Partially implemented.** Persistent SQLite jobs and worker support the licensed IMDb dataset task and optional ComicK library batches. MangaDex import in this increment is explicit and synchronous, not a resumable background job. |
| Frontend | **Partially implemented.** Dashboard, search and catalog routes render. Missing-content and title-gap pages currently report local-field gaps; they do not automatically query providers. Duplicate review is exact normalized-title detection, not full metadata comparison. |
| Crunchyroll metadata import | **Not implemented.** No authorized provider API/export workflow was found in this checkout. |
| Scan completeness | **Partially implemented.** The API stores and compares owner-supplied page manifests/hashes; it is not an automated chapter crawler. |

## Work completed after the audit

- Added MangaDex's public read-only API adapter for manga title search, title details and translated-language chapter feeds.
- Added explicit local series import with multilingual title aliases, stable MangaDex ID, source provenance and an immutable source observation.
- Added chapter preview and import for a selected language. It preserves each MangaDex chapter UUID and raw chapter observation; uploads sharing number/language are grouped into a canonical local chapter. Existing canonical values, including owner-verified titles, are not overwritten.
- Pagination is bounded at 10,000 source rows and reports `incomplete` when capped. Provider failures are reported as failed, never missing. The connector does not fetch chapter images.
- Added MangaDex provider status to source monitoring. Search navigation now emphasizes catalog sections and monitoring; Tools and Connections were removed from primary navigation. The default Import Queue now focuses on local jobs rather than ComicK personal-library mutations.
- No database schema change was required; existing `series`, `chapters`, `external_ids`, `metadata_sources`, `aliases` and `source_status` collections are reused.

## Baseline and verification

Before changes:

- Backend: `python -m pytest -q -p no:cacheprovider` — **101 passed**.
- Frontend `npm run lint` — **0 errors, 5 existing warnings**.
- Frontend `npm run build` — passed (Next.js 15.5.29).
- SQLite read-only integrity check — `ok`.

Live MangaDex verification on 2026-12-02:

- Public API title search returned a real MangaDex record for the query `One Piece`.
- A real `GET /manga/{id}/feed` returned 19 English metadata rows for the selected result.
- The complete CatalogDesk search → title import → chapter import route flow then ran against the real MangaDex API with an isolated in-memory SQLite database: 1 series persisted, 18 canonical chapters created from 19 source rows, 20 MangaDex IDs retained, and 20 raw source observations saved. The 19-to-18 grouping represents duplicate uploads in one chapter/translation key.
- The isolated database health check passed. The user's on-disk database was not used for writes.
- MangaDex tests use mocks for deterministic failure, cap and conflict scenarios; the live check was separate from those mocks.

Final verification: the full backend suite passed (**108 passed**, with one dependency deprecation warning); frontend lint reported **zero errors and five existing warnings**; and the production build passed after stopping the dev server to avoid `.next` output contention. The managed worker/backend/frontend were restarted with the Windows scripts. Live `/api/health` reported SQLite and job-queue health, the MangaDex chapter-import route was present in OpenAPI, and `/`, `/search`, `/sources`, `/imports`, `/missing`, and `/title-completion` returned HTTP 200. Both HTTP listeners were verified on `127.0.0.1`; SQLite `PRAGMA integrity_check` returned `ok`. No write was made to the owner's catalog database.

## Next work

1. Re-run regression checks, fix any issues and confirm the app serves the new backend/frontend code locally.
2. Decide whether to schedule long chapter imports as persistent jobs before expanding batch limits.
3. Implement an anime provider only after checking its current terms and endpoint availability; do not revive AniList/Jikan without a permitted live source.
4. Add actual provider-backed title/episode comparison and completeness states; retain incomplete/failed source status as unknown.
5. Retrieve the official ComicK Catalog API schema before adding unauthenticated ComicK discovery.
6. Continue coverage of MangaDex chapter languages, repeated source observations, edition conflicts and source error monitoring.
