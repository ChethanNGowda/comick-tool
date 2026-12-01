# Backup and restore

CatalogDesk stores the database at `data/database/catalogdesk.sqlite3` by default. Backups use SQLite's supported online backup API rather than copying a live database file. WAL sidecar files are not copied separately. A backup includes the consistent database snapshot, `data/storage` assets, `.env.example`, and a manifest; it never includes `.env` or provider credentials.

## Create and inspect a backup

```powershell
.\scripts\windows\backup.ps1
Get-ChildItem .\data\backups
```

The script creates a uniquely named ZIP under `data/backups`, checks archive CRCs and SQLite `PRAGMA integrity_check`, and retains ten newest archives by default. `-Keep 20` adjusts retention. Temporary backup work is confined to `data/temp` and removed after a successful or failed attempt.

## Preview a restore

```powershell
.\scripts\windows\restore.ps1 -Backup 'catalogdesk-YYYYMMDD-HHMMSS-ffffff.zip'
```

Preview validates that the archive is within the project backup directory, verifies its manifest, ZIP CRC and database integrity, and changes nothing.

## Apply a restore

Stop CatalogDesk before applying:

```powershell
.\scripts\windows\stop.ps1
.\scripts\windows\restore.ps1 -Backup 'catalogdesk-YYYYMMDD-HHMMSS-ffffff.zip' -Apply
```

The script requires typing `RESTORE`, first creates a fresh safety backup, rechecks the candidate, replaces the SQLite main file, removes stale WAL/SHM sidecars, and then merges backed-up storage files only when a destination does not already exist. It does not remove current storage assets or the input backup. Restart and verify:

```powershell
.\scripts\windows\start.ps1
.\scripts\windows\status.ps1
```

Keep the previous backup until the restored application and a new backup have been checked. Store copies only on owner-controlled storage. IMDb-derived data remains private and subject to its license.

## MongoDB migration preservation

The SQLite migration does not delete Mongo database files, old backups or Docker volumes. Use MongoDB's official `mongoexport --jsonArray` for an old database and `scripts.import_mongo_export` to copy JSON records into SQLite. The original remains untouched. Existing IDs are skipped, and foreign-key failures roll the import back. Details are in [Windows local setup](WINDOWS_LOCAL_SETUP.md).

## Verification

Automated tests create SQLite database files, change records after a snapshot, apply restore, and confirm the restored record and preserved storage asset. This verifies the backup/restore code path on the current Windows machine using temporary test data; it does not constitute a recovery test of the owner's catalog. Make and preview a backup before relying on it.
