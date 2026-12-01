# CatalogDesk and ComicK Tools feature audit

Audit date: 2026-12-01. Reference checkout: `Russhvith/comick-tools` commit `43ea5d6` (2026-11-11). The reference repository is GPL-3.0; CatalogDesk does not copy its source.

## Findings

| Capability | ComicK Tools reference | CatalogDesk before this upgrade | Status / feasible path |
|---|---|---|---|
| Season episode metadata import | Crunchyroll season JSON formatting and ComicK upload, including titles, date, duration, description, image | ComicK title/library search plus local IMDb observations; no authorized episode create schema | Unsupported as ComicK publishing. The official public docs reviewed do not expose an episode creation request schema; only documented library progress can be updated. Authorized metadata manifests and local record imports remain a separate future path. |
| ComicK API | Uses ComicK browser-session cookie and website endpoints to read/write catalog and upload media | Official OAuth Library API with S256 PKCE, ComicK title search, profile, library reads, follow/status/progress/rating writes | Implemented for documented library capabilities. OAuth uses the owner's app and explicit scope consent; no cookie or private endpoint. |
| Bulk chapter / episode management | Mass deletion tool with selection/ranges, permission checks, confirmation and per-item results | Sequential queue for approved library follow/status/progress/rating operations, plus individual local catalog CRUD | Library updates are queued and per-item. ComicK chapter/episode creation and deletion are not supported by the reviewed documented API. |
| Duplicate handling | Importer lists existing ComicK episodes and skips duplicates | Per-HID duplicate pre-check before each ComicK write; local exact-title review page and uniqueness rules | Implemented for library follows by ComicK HID. Uncertain writes are read-verified and not automatically retried. |
| Progress, retries, errors | Persistent runs, progress/log output, retry handling, cancellation | SQLite persistent jobs, lease recovery, per-item results, pause/resume/cancel, failed-item retries and uncertain-outcome review | Sequential ComicK library queue implemented. Account-level live operation still requires user consent and has not been verified. |
| Runtime, dates, descriptions, images | Crunchyroll formatter extracts these fields and downloads preview images | Episode schema supports runtime/date/description/thumbnail; local asset uploads exist; no Crunchyroll source | Fields exist; authorized source acquisition is missing. User-supplied authorized manifests are feasible. |
| Chapter metadata | Mass delete; no rich multi-provider chapter enrichment workflow | Chapter CRUD supports numbering, title, language, page count, dates and provenance | Partial; acquisition, range import and cross-provider comparison are missing. |
| UI / settings | Next.js dashboard, run history, settings, progress and confirmation screens | Simplified Home, Add to ComicK workflow, local catalog sections, sequential Import Queue, connections and settings | Implemented for available local and ComicK library operations; other provider connectors remain unavailable. |
| Authentication / permission | Local app asks users to paste a ComicK session cookie; deleter checks remote roles | Private local app with loopback binding, origin/CSRF checks; no account login | CatalogDesk's local request protections remain. Reference's cookie auth is intentionally not adopted. |
| Source reachability | Crunchyroll data is supplied by copying a browser network response from a site endpoint | IMDb bulk/GraphQL code exists; no other connector live-verified | Crunchyroll browser endpoint is undocumented and cannot be adopted under the stated rules. A permitted official export could be supported as a file import. |
| External publishing | ComicK upload/delete operations in reference tooling | Official OAuth library follow/status/progress/rating writes | Library writes are enabled with `library:write` and per-queue approval. Episode creation is disabled pending a documented schema; chapter publishing is unsupported. |

## Implemented increment in this audit

- Add a duplicate-review endpoint and page over persisted local records, with identity-aware groups, links to inspect records, and an explicit incomplete-scan indicator if the 20,000-record per-type safety limit is reached. It is an advisory report; no records are merged, changed or deleted.
- Preserve existing SQLite schemas, databases, queue, worker, IMDb importer, local security and storage.

## Reference security and licensing decision

The reference requires a user-provided `__Secure-comick-auth.session_token` and calls website API routes for operations. CatalogDesk will not accept this cookie, scrape pages, invoke private endpoints, or re-use the reference implementation. Crunchyroll ingestion will require an authorized metadata file/export unless a documented permitted API becomes available.

## Provider references

- [ComicK developer documentation](https://comick.dev/docs)
- [ComicK OAuth documentation](https://comick.dev/docs/oauth)
- [ComicK Library API](https://comick.dev/docs/library)
- [ComicK error and rate-limit documentation](https://comick.dev/docs/errors)
- [Reference repository and license](https://github.com/Russhvith/comick-tools)

The documented ComicK OAuth flow uses PKCE and explicit scopes; it is distinct from the reference tool's browser-session cookie.

## Direct ComicK account integration increment

| Operation | Implementation state |
|---|---|
| OAuth Authorization Code + S256 PKCE, state, callback, token storage/refresh/revocation | Implemented. Requires a user-registered public client ID and exact local callback; not live-tested without that setup. Windows DPAPI encrypts tokens and verifier at rest. |
| Profile, followed library read, title search/details and HID matching | Implemented against documented Library API paths; mocked tests only, no live account test. |
| Follow/status/progress/rating updates | Implemented with `library:write`, scope checks and per-operation explicit confirmation; mocked tests only. |
| Local/remote library difference preview | Implemented read-only and matched by opaque ComicK HID; no inferred title match or automatic overwrite. |
| Anime `episodes:create` | Disabled. The official overview names the scope, app opt-in and uploader eligibility, but the reviewed public docs do not specify a creation endpoint/request schema or supported fields. |
| Manga chapter publishing/upload | Unsupported. No official authorized creation/upload endpoint/schema found in the reviewed docs. |

Detailed setup, scopes, callback, rate limits and limitations are in [COMICK_INTEGRATION.md](COMICK_INTEGRATION.md). The direct account connector is distinct from CatalogDesk's local metadata import. It will not use ComicK Tools' cookie-based API calls.

## Workflow redesign increment

- Replaced the developer-oriented long navigation with Home, Add to ComicK, Manga & Comics, Anime & Episodes, Import Queue, Missing Content, History, Connections and Settings.
- Added a guided Add to ComicK workflow: select manga/anime, search ComicK, review returned titles/alternate names/covers, choose add vs. update, set supported status/progress/rating, review the operation list and explicitly approve the persistent queue.
- Added a local sequential worker task for ComicK library operations. It checks current follows, persists each item outcome, continues after an item failure, pauses between titles, resumes after restart, cancels remaining items and retries only known failures. Uncertain writes are read-verified and never automatically resent.
- Episode/chapter creation and upload remain disabled because the reviewed official API docs do not publish sufficient supported request schemas. The UI labels local records and ComicK library changes separately.
- No ComicK owner authorization was completed as part of this change. Queue behavior is covered by mocked worker/API tests; no live ComicK write was sent.

## Complete workflow rework increment (2026-12-01)

- Added separate Manga & Manhwa and Comics & Webtoons catalog routes, and a global Scan Completeness destination.
- Added SQLite-backed authorized page-manifest submission and comparison by chapter, edition and language. Reports detect gaps in a declared page sequence, source-reported unavailable pages, count differences and page hashes where supplied. Cross-source count/hash differences are explicitly possible discrepancies; they do not establish missing scans.
- The manifest path is metadata-only: it does not retrieve image URLs or transfer copyrighted scan content.
- Audited the referenced Comix API docs and wrapper description. It documents chapter listing, but also describes dynamically signed/decrypted page image URLs and a proxy. The public information reviewed does not establish permission/licensing for CatalogDesk use or a service reliability/rate-limit commitment, so no live Comix adapter was enabled.
- The larger universal discovery and multi-provider rework remains incomplete; see the latest status in `docs/IMPLEMENTATION_PROGRESS.md`.

## Declarative tool architecture and ComicK library management (2026-12-01)

- Added a trusted JSON tool registry. Definitions are validated with Pydantic and can select only fixed built-in Python handlers; they cannot execute scripts, load arbitrary modules, or provide a URL/path to access.
- Added a shared provider adapter boundary and provider error classification. ComicK currently is the only live adapter; no other provider is advertised as operational.
- Added one-use ten-minute preview records, explicit run approval, SQLite-backed job association and unified tool-run history. Expired previews are discarded and preview IDs cannot be executed twice.
- Added `ComicK library mass management` and a dedicated UI page. It reads followed manga/anime, selects by stable HID, previews each desired status update or own-library unfollow, asks for confirmation, and queues per-item work.
- Implemented documented ComicK library `DELETE /me/library/{hid}` as unfollow only. The worker skips already-absent titles, rechecks write permission before each item, stops on auth/permission/rate-limit errors, verifies removal using a follow-up library read, and records uncertain outcomes without automatic retry. This endpoint removes a personal follow and its saved notes/rating/custom-list memberships; it does not delete ComicK catalog content.
- The reference repository is GPL-3.0 and no code was copied. Its session-cookie and website-private-endpoint workflows remain excluded.
- Full backend suite: 97 passed. Frontend lint: zero errors, seven existing warnings. Production build passed and includes `/comick/manage`.
- No ComicK client/account was authorized during this verification. These integration tests use mocked provider responses; no live read, update, or unfollow was sent.
- Official docs currently describe `episodes:create` consent/uploader prerequisites but not a create request schema; episode publishing remains disabled. The reviewed docs do not expose official chapter publishing; it remains unsupported.

## Local catalog discovery increment (2026-12-01)

- Reworked the Discovery page to combine local catalog search with enabled remote sources and filters for ComicK manga/anime catalog search or IMDb.
- ComicK results are normalized with their source/HID, aliases, cover, year, detail, and provenance. Each explicit import re-fetches title metadata from the documented OAuth API and atomically creates the local series, external ID, aliases, provenance, and separate raw source observation. Duplicate identifiers remain a conflict; existing records are not overwritten.
- Added ComicK catalog search monitoring, including successful/failed times, returned count, bounded-search coverage, and incomplete source reporting.
- Removed ComicK add/library-manager from primary navigation; those account-management tools remain optional under Tools and Connections.
- Retained OAuth and rejected session-cookie authentication for API calls because current official ComicK docs explicitly say not to use website session cookies. No cookie is accepted, read, stored, or transmitted.
- AniList was not integrated because its current API terms prohibit use in competing non-complementary anime/manga list or tracker services. Jikan's maintainers discontinued its public API on 2026-10-01. ComicK's separate public Catalog API explorer returned HTTP 403 from this environment, so its undocumented chapter-listing routes were not guessed.
- Automated checks: full backend 101 passed; frontend lint zero errors (five warnings in existing pages); production build passed. ComicK interactions were tested only with mock providers, not live.
