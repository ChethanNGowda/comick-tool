# API

FastAPI OpenAPI docs are available at `http://127.0.0.1:8000/docs` while the local API is running. There is no account or login requirement. The supported launcher binds the services to `127.0.0.1`. Mutating API requests require a CSRF token and browser origins are checked against the configured loopback allowlist. Lists use pagination where supported. Data is stored in project-local SQLite.

| Method | Path | Purpose |
|---|---|---|
| GET | `/health`, `/api/health` | Public local API/SQLite readiness |
| GET | `/api/security/csrf` | Issue double-submit CSRF cookie/token for browser mutations |
| GET | `/api/local/status` | SQLite status, queue counts, local storage use and last source/backup |
| GET/POST | `/api/catalog` | Search/list or create series |
| GET/PATCH/DELETE | `/api/catalog/{id}` | Read, update or archive series |
| GET/POST/PATCH/DELETE | `/api/seasons[/{id}]` | Season CRUD |
| GET/POST/PATCH/DELETE | `/api/chapters[/{id}]` | Chapter CRUD |
| GET/POST/PATCH/DELETE | `/api/episodes[/{id}]` | Episode CRUD |
| GET | `/api/dashboard` | Catalog counts and metadata gaps |
| GET | `/api/catalog/completeness` | Missing titles, runtimes and page counts |
| GET | `/api/catalog/title-gaps` | Chapter and episode title gaps |
| POST | `/api/scan/manifests` | Store an authorized page manifest for a local chapter (metadata only; no media transfer) |
| GET | `/api/scan/manifests` | List stored page manifests, paginated and optionally filtered by chapter |
| GET | `/api/scan/completeness` | Compare chapter page counts, listed numbers, reported unavailability and supplied SHA-256 values; discrepancies are advisory |
| GET | `/api/duplicates` | Read-only exact-title duplicate candidates, paginated for review; includes per-type scan coverage and no automatic merges |
| GET/POST/DELETE | `/api/external-ids[/{id}]` | Manage unique external source IDs |
| GET/POST | `/api/catalog/{id}/metadata` | Read/add provider observations |
| GET | `/api/catalog/{id}/compare` | Compare observations against canonical values |
| GET | `/api/sources/{provider}/records/{provider_record_id}` | Provider observations |
| GET | `/api/history`, `/api/catalog/{id}/history` | Audit history |
| GET | `/api/search?source=all&q=...&media_type=manga` | Local UI merges catalog search with enabled IMDb, MangaDex and ComicK title lookup; `source` supports `imdb`, `mangadex`, `comick`, or `all`; MangaDex is manga-only |
| POST | `/api/discovery/comick/{hid}/import` | Re-fetch an explicitly selected ComicK title by HID, create a local series with external ID/aliases/provenance, and save the raw provider observation atomically; requires `library:read` |
| POST | `/api/discovery/mangadex/{manga_id}/import` | Re-fetch a selected title from the public MangaDex API and import the series, title variants, stable UUID, provenance, and source observation. `content_kind` can be manga/manhwa/manhua/webtoon/comic/graphic_novel/light_novel/one_shot/doujinshi. |
| GET | `/api/discovery/mangadex/{manga_id}/chapters?language=en` | Retrieve a paginated, language-filtered chapter metadata preview. Reports source total and pagination completeness; does not retrieve chapter images. |
| POST | `/api/discovery/mangadex/{manga_id}/chapters/import` | Import the selected language's chapter numbers/titles/volumes/page counts/dates/scanlation groups and source IDs for an already imported MangaDex series. Duplicate uploads are grouped by number/language while individual provider IDs and observations are retained. Existing canonical metadata is not overwritten. |
| GET | `/api/sources`, `/api/sources/imdb` | Provider capabilities, licensing and monitoring, including MangaDex request and pagination status |
| GET | `/api/comick/status` | Safe ComicK OAuth connection status, profile, scopes, expiry and capabilities |
| POST | `/api/comick/oauth/start` | Create state-bound PKCE authorization URL; request read and optional library-write scope |
| GET | `/api/comick/oauth/callback` | Registered loopback OAuth callback; validates one-use state before code exchange |
| POST | `/api/comick/disconnect` | Revoke held ComicK tokens and always remove local credentials |
| GET | `/api/comick/profile`, `/api/comick/library`, `/api/comick/library/{hid}` | Read connected public profile and personal library by stable HID |
| GET | `/api/comick/search`, `/api/comick/titles/{hid}` | Search official ComicK title index and read title details |
| PUT/PATCH | `/api/comick/library/{hid}` | Add/update a followed title or update status, progress and rating; requires `library:write` and `confirmed: true` |
| POST | `/api/comick/links` | Link a local series to an existing ComicK HID |
| GET | `/api/comick/sync/preview`, `/api/comick/operations` | Read-only HID comparison and external operation history |
| GET/POST | `/api/comick/queue[/{id}]` | Read persistent ComicK library queues; create an explicitly approved, sequential batch (1–100 titles) |
| POST | `/api/comick/queue/{id}/pause`, `/resume`, `/cancel` | Pause after current item, resume saved work, or cancel remaining items |
| POST | `/api/comick/queue/{id}/retry` | Create a new queue for known failed items only; uncertain outcomes cannot be retried automatically |
| GET/POST | `/api/tools` and `/api/tools/{tool_id}/preview` | List validated built-in workflows and create a ten-minute, read-only preflight preview |
| POST | `/api/tools/{tool_id}/run` | Consume a one-use preview after explicit approval; starts a persistent job or records a read-only report |
| GET | `/api/tools/runs` | Unified workflow job and report history |
| GET | `/api/reconciliation/imdb/{tconst}/preview` | Read-only IMDb reconciliation against catalog records |
| GET | `/api/jobs` | Local job list and state counts |
| POST | `/api/jobs/imdb-bulk-import` | Queue IMDb import only when licensing is enabled; optional timezone-aware `run_at` and `Idempotency-Key` |
| POST | `/api/jobs/{id}/cancel`, `/pause`, `/resume` | Cancel jobs; pause/resume are supported for ComicK sequential batches |
| POST | `/api/media/assets` | Upload permitted local image with `multipart/form-data` |
| GET | `/api/media/assets` | List stored image metadata |
| GET | `/api/media/assets/{id}/content` | Read image from project-local storage |

IMDb imports use `IMDB_DATASET_DIR` (default project `data/imdb`) and official source files; they do not download arbitrary URLs. Failures or incomplete dataset joins remain job/source errors, not missing episodes.

Catalog request schemas live in `backend/app/schemas/catalog.py`. Standard validation errors return 422, CSRF/origin errors 403, invalid Host headers 400, duplicate/conflicting writes 409 and disabled IMDb operations 403. There are no authentication endpoints. Internal exceptions do not return tracebacks.

ComicK OAuth configuration and operation limits are documented in [COMICK_INTEGRATION.md](COMICK_INTEGRATION.md). No ComicK account or live provider test is implied by these local route tests. MangaDex requests use its public metadata API from the backend; the connector is paced at one request per second and caps one chapter listing at 10,000 source rows. A capped or changing listing is marked incomplete and is never evidence that content is missing.

ComicK batches contain only stable HIDs, approved library fields and item results; access and refresh tokens remain in the encrypted connection record and are never placed in job payloads. The local worker checks each title before writing, rechecks the persisted write grant before each item, records each result in SQLite, and continues past ordinary per-item failures. It verifies ambiguous writes by reading the entry; unresolved outcomes require manual review. `comick.library_mass_management` also supports approved `unfollow` items. It calls the documented `DELETE /me/library/{hid}` for the connected owner's follow only and reports success only after a follow-up GET returns 404. This operation removes the owner's follow record and may remove associated notes, rating, and custom-list membership. It does not delete catalog titles, chapters, or episodes. Authentication/permission/rate-limit failures pause the batch; uncertain deletes are never retried automatically.
