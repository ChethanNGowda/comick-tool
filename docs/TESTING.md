# Testing

From the project root in Windows PowerShell:

```powershell
.\scripts\windows\test.ps1
```

The script runs the backend pytest suite and then frontend ESLint and production build. Select a portion with `-BackendOnly` or `-FrontendOnly`. To run backend tests directly:

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m pytest -q
```

The backend suite covers configuration, health, unauthenticated local dashboard/catalog access, CSRF/origin/Host protections, catalog CRUD/reference integrity, IMDb streaming/licensing/search/reconciliation, local job idempotency/claims/leases/retries/cancellation, storage cleanup, SQLite file persistence/backup/restore, and JSON migration. Tests use temporary database files or in-memory SQLite; they do not establish interactive browser or provider API behavior.

Frontend verification includes ESLint and Next production compilation. There is no React component test or Playwright end-to-end suite in this project yet. Windows start/status/stop and SQLite persistence were verified previously. Backup/restore is automated-tested against temporary SQLite files, not against the user's actual catalog.

Never report a mocked connector check as live provider verification. See [implementation progress](IMPLEMENTATION_PROGRESS.md) for the latest results and blockers.
