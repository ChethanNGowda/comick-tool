# Temporary storage cleanup

CatalogDesk cleanup may inspect and remove files only under `data/temp`, `data/cache` and `data/jobs/staging`. It never targets the MongoDB database, catalog storage, authorised media or backups. Configured roots are resolved and checked against `data`; symbolic links and paths escaping the data root are skipped and logged.

## Default policy

| Area | Default policy |
|---|---|
| Successful job staging | Eligible immediately after MongoDB records the successful result |
| Provider response cache | 24 hours (`LOCAL_CACHE_TTL_SECONDS`) |
| Abandoned temporary files/downloads | 48 hours (`LOCAL_TEMP_RETENTION_SECONDS`) |
| Failed or cancelled job staging | 24 hours after the terminal state (`LOCAL_FAILED_STAGING_RETENTION_SECONDS`); pending retries are retained |
| Aggregate temp/cache/staging quota | 10 GiB (`LOCAL_TEMP_STORAGE_LIMIT_GB`) |
| Automatic pass | Hourly (`LOCAL_CLEANUP_INTERVAL_SECONDS`), after a successful job, and on API/worker shutdown |

Active and pending jobs protect their staging directories and any paths referenced in their payload. The worker holds an exclusive per-job lock in `data/jobs/locks`; temporary/cache writers and cleanup coordinate through a shared lock there. Lock files are outside managed temporary usage and are not removed, avoiding lock-file replacement races. Cleanup also serializes concurrent passes. If the quota is exceeded but remaining items are fresh, active, referenced, or within failed-job retention, CatalogDesk reports the overage and preserves those files.

IMDb gzip downloads use `data/temp`. Its disk-backed SQLite join uses job staging when run by the worker. An interrupted/failed import leaves staging for retry or the configured failure retention; a successful import is marked completed in MongoDB before its staging is removed. The original dataset files in `data/imdb` are source inputs and are never cleanup targets.

## Manual operations

From PowerShell at the project root:

```powershell
# Report file counts and bytes in each managed area (does not require MongoDB).
.\scripts\windows\cleanup.ps1 -Report

# Dry run is the default. It reports eligible files and projected reclaimed bytes.
.\scripts\windows\cleanup.ps1

# Apply eligible cleanup. MongoDB must be available so active-job references can be checked.
.\scripts\windows\cleanup.ps1 -Apply
```

Both dry-run and apply modes connect to MongoDB so active-job paths and retry states can be checked before any deletion. `-Report` reads disk usage only and works while MongoDB is stopped.

The equivalent backend CLI is `python -m scripts.cleanup_storage --report`, `--dry-run`, or (with no flags) apply. Run it from `backend` using `.venv\Scripts\python.exe`.

Each pass appends a JSON record to `data/logs/cleanup.jsonl` with timestamps, eligible/deleted file and directory counts, reclaimed bytes, usage before/after, retained/active skips and errors. The backend logger also records the summary. The cleanup module is designed to be restart-safe: interrupted jobs remain pending/running in MongoDB, and active/retryable records protect staging until a worker safely resumes or completes them.

## Configuration

Set these optional values in `.env`; the defaults above apply if omitted:

```dotenv
LOCAL_CLEANUP_INTERVAL_SECONDS=3600
LOCAL_CACHE_TTL_SECONDS=86400
LOCAL_TEMP_RETENTION_SECONDS=172800
LOCAL_FAILED_STAGING_RETENTION_SECONDS=86400
LOCAL_TEMP_STORAGE_LIMIT_GB=10
```

Retention values must be at least one minute. Storage limits constrain cleanup-managed temporary usage; permanent asset uploads have their separate `LOCAL_STORAGE_LIMIT_GB` and `LOCAL_UPLOAD_LIMIT_MB` settings.
