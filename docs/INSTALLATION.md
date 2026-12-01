# Installation

CatalogDesk runs on Windows with project-local SQLite. MongoDB, Redis, Docker, Celery, an account and login are not required. Follow [Windows local setup](WINDOWS_LOCAL_SETUP.md).

```powershell
.\scripts\windows\check-environment.ps1
.\scripts\windows\setup.ps1
.\scripts\windows\start.ps1
```

Open <http://127.0.0.1:3000> to reach the dashboard directly. The API is available at <http://127.0.0.1:8000>. SQLite defaults to `<project>\data\database\catalogdesk.sqlite3`; both web services bind to loopback. If SQLite cannot open its configured path, startup reports the path and permissions issue; it does not use memory or a remote database. Stop managed processes with `scripts\windows\stop.ps1`.

Run `scripts\windows\test.ps1`, inspect `status.ps1`, and use `backup.ps1` / `restore.ps1` for recovery. Do not delete the data directory during setup or troubleshooting.

IMDb licensing is documented in [IMDB_CONNECTOR.md](IMDB_CONNECTOR.md). Provider availability is in [PROVIDER_INTEGRATIONS.md](PROVIDER_INTEGRATIONS.md).
