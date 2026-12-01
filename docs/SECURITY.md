# Local security

CatalogDesk has no owner account, password login, session management, public registration or login throttling. The dashboard and local APIs are available immediately to the person using the Windows PC. They are not intended to be exposed to another device or the public internet.

## Local request protections

- The supported PowerShell launcher binds Next.js and FastAPI to `127.0.0.1` only.
- API Host headers accept loopback names only, which helps prevent DNS-rebinding access.
- CORS allows only explicitly configured loopback origins. The default frontend origin is `http://127.0.0.1:3000`.
- API requests carrying an `Origin` header must use an allowed origin.
- Mutating API requests require a CSRF token issued at `GET /api/security/csrf`. The API sets a `SameSite=Strict` cookie and the frontend echoes its token in `X-CSRF-Token`; both values must match. The token is not an authentication credential.
- Security headers include a restrictive Content Security Policy, frame denial, `nosniff`, no-referrer, permissions policy and `no-store`.
- Internal errors omit tracebacks. Logs should not include provider credentials.

Keep services bound to loopback. Do not set up port forwarding, a reverse proxy or a firewall rule that makes the app remotely reachable. Anyone with access to the Windows account can use the local application; protect the PC account and its files accordingly.

## Local data and secrets

SQLite is stored at `data/database/catalogdesk.sqlite3` by default. It enables foreign keys, WAL journaling, a 30-second lock wait and full synchronous durability. `.env`, `data/`, database files, backups, logs and local files are ignored by Git. Setup never overwrites an existing `.env` or database. Use the application backup command rather than copying a live SQLite file. AWS credentials for a licensed IMDb GraphQL subscription should come from the authorized AWS credential provider configuration and must not be pasted into logs or chat.

ComicK OAuth access and rotating refresh tokens are protected with Windows DPAPI for the current Windows user before being stored in SQLite. OAuth state is random, hashed in SQLite, short-lived and consumed once; the PKCE verifier is DPAPI-protected. Tokens and provider request headers are never returned to the frontend or logged. Public ComicK client IDs are identifiers, not secrets. Confidential client secrets, if a confidential client is deliberately registered, remain server-side in `.env`. Restoring encrypted tokens under another Windows account will require reconnecting ComicK.

The login requirement was removed without deleting any existing SQLite records. Any legacy account, session or throttle documents already present remain inert and are not queried by the application. New startup no longer creates authentication collections or indexes. The optional Mongo JSON importer does not import legacy authentication collections.

MongoDB, Redis and Celery are not runtime dependencies. Preserve any old MongoDB data and Docker volumes until you have verified migration and backup results. See [Windows local setup](WINDOWS_LOCAL_SETUP.md).

## IMDb privacy and license gate

IMDb bulk import remains disabled unless individual non-commercial personal use is confirmed and the catalog remains private. GraphQL remains disabled unless an AWS Data Exchange subscription is authorized and licensed. Review [IMDb connector terms](IMDB_CONNECTOR.md) before enabling either mode.

## Local file safety

The media API accepts PNG, JPEG, GIF and WebP files, applies upload/storage limits, uses generated filenames, checks basic signatures, stores files under the project data root and returns no-store content. It does not accept arbitrary scripts or download protected streams. Backups omit `.env`.

## Verification

Automated tests verify local requests work without login, mutation CSRF/origin checks, loopback Host validation, security headers, catalog CRUD, job handling, cleanup, backup and restore. They do not establish a security guarantee for a machine that has been remotely exposed. Provider APIs have not been live-verified unless the implementation progress document says otherwise.
