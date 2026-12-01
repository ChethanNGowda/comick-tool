# ComicK account connection

CatalogDesk implements the documented ComicK OAuth Library API. This connects to the owner's ComicK account; it is distinct from importing metadata into the local CatalogDesk catalog.

## Register the local app

In ComicK Developers, register a **public/native** app (CatalogDesk is a Windows desktop app with a loopback backend) and add this callback exactly:

```text
http://127.0.0.1:8000/api/comick/oauth/callback
```

Put the registered client ID in the ignored, project-local `.env` file:

```text
COMICK_CLIENT_ID=your-registered-client-id
COMICK_CLIENT_TYPE=public
COMICK_REDIRECT_URI=http://127.0.0.1:8000/api/comick/oauth/callback
```

Do not add a client secret for a public client. Do not put provider passwords, session cookies, access tokens, authorization codes or PKCE verifiers into `.env`, source files, browser storage, logs, or support messages. CatalogDesk stores OAuth tokens encrypted with Windows DPAPI for the current Windows user in SQLite. A database backup moved to a different Windows user/machine cannot decrypt those tokens; disconnect/reconnect there.

Restart CatalogDesk after editing `.env`, then open **Connections → ComicK** at `http://127.0.0.1:3000/connections/comick`. Choose read-only access or separately request `library:write`. Consent is granted on ComicK. The app requests `offline_access` by default; ComicK may decline it. The exact granted scopes are displayed.

## Supported documented operations

- S256 PKCE, random one-use OAuth state with five-minute expiry, code exchange, connected public profile, scope display, token expiration, refresh and disconnect/revocation.
- Search titles with `GET /integrations/v1/titles`, read title details by opaque HID, read a cursor-paginated personal library, and inspect individual library entries.
- The **Add to ComicK** flow searches manga/anime titles, displays provider-supplied covers and alternate titles, and lets you prepare one or more library operations without editing JSON.
- With granted `library:write`, add a title to a follow list or update status, chapter/episode progress and series rating. The workflow asks for confirmation before a persistent SQLite worker queue is created. The worker handles one title at a time, checks whether it is already followed, records each item result, continues after individual failures, and supports pause, resume, cancellation and retry of known failures.
- Every queue item requires an explicit approved operation. A failed write is not marked successful. An ambiguous write is checked with a remote read; if the result still cannot be confirmed, it is marked uncertain and is not automatically retried. Successful operations and skips are recorded in local history.
- Compare the remote library with local series using explicit ComicK HID mappings. Preview is read-only and does not auto-sync or overwrite local data.

The provider enforces the write scope in addition to CatalogDesk's local grant check. Do not run competing writers: ComicK documents last-write-wins without a compare-and-swap version. Requests are paced below the documented library read limit; safe reads retry 429/503 with `Retry-After`. Writes are not blindly retried after transport failure. Refresh requests honor 429/503 retry windows; an ambiguous network refresh forces reconnect rather than replaying the old refresh token.

## Explicitly unavailable

- **Anime episode creation:** the official docs mention an optional `episodes:create` scope, app opt-in and current uploader eligibility, but the reviewed public documentation does not define a request endpoint/schema or the supported episode fields. CatalogDesk does not request the scope or invent an operation. The UI labels it disabled.
- **Manga chapter creation/upload:** no official authorized chapter creation/upload schema was found in the reviewed documentation. Chapter publishing remains unsupported; no website-private endpoint or browser cookie is used.
- The library API does not modify ComicK catalog metadata, custom lists, notes or written reviews. It only synchronizes the connected user's normal manga/anime library fields.

## API routes

See [API.md](API.md) for the complete local route table. ComicK endpoints are under `/api/comick`: status, OAuth start/callback, disconnect, profile, title search/detail, library reads/writes, HID linking, sync preview, sequential queue management and operation history. Mutations retain CatalogDesk loopback origin and CSRF checks.

## Official references

- [ComicK developer documentation](https://comick.dev/docs)
- [OAuth reference](https://comick.dev/docs/oauth)
- [Register your app and exact callback rules](https://comick.dev/docs/register-app)
- [Library API and its request schemas](https://comick.dev/docs/library)
- [Refresh and disconnect, including rotation behavior](https://comick.dev/docs/refresh-and-disconnect)
- [Errors and rate limits](https://comick.dev/docs/errors)
