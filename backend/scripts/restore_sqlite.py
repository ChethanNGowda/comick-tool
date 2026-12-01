"""Preview or apply a validated CatalogDesk SQLite backup."""
from __future__ import annotations
import argparse
from pathlib import Path
import shutil
import sqlite3
import tempfile
import zipfile

from app.core.config import get_settings
from app.core.paths import PROJECT_ROOT, data_root
from scripts.backup_sqlite import create_backup, validate_backup


def restore(archive: Path, *, apply: bool = False) -> dict:
    settings = get_settings(); data = data_root(settings.catalogdesk_data_dir or None)
    backups = (data / "backups").resolve(); archive = archive.resolve()
    if not archive.is_relative_to(backups): raise ValueError("Restore source must be inside project data/backups")
    manifest = validate_backup(archive)
    if not apply: return {"valid": True, "created_at": manifest["created_at"], "applied": False}
    db_path = Path(settings.catalogdesk_sqlite_path)
    if not db_path.is_absolute(): db_path = PROJECT_ROOT / db_path
    db_path.parent.mkdir(parents=True, exist_ok=True)
    data.mkdir(parents=True, exist_ok=True)
    create_backup()
    with zipfile.ZipFile(archive) as bundle, tempfile.TemporaryDirectory(prefix="restore-", dir=data) as temp:
        candidate = Path(temp) / "catalogdesk.sqlite3"
        candidate.write_bytes(bundle.read("catalogdesk.sqlite3"))
        check = sqlite3.connect(str(candidate))
        try:
            if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok": raise ValueError("Restore candidate failed integrity check")
        finally: check.close()
        # Preserve the current file as a sidecar until the replace succeeds.
        safety = db_path.with_suffix(db_path.suffix + ".pre-restore")
        if db_path.exists(): shutil.copy2(db_path, safety)
        # WAL frames from the old database must not be replayed against the restored main file.
        wal_path = Path(str(db_path) + "-wal")
        shm_path = Path(str(db_path) + "-shm")
        try: candidate.replace(db_path)
        except Exception:
            if safety.exists(): shutil.copy2(safety, db_path)
            raise
        wal_path.unlink(missing_ok=True)
        shm_path.unlink(missing_ok=True)
        if safety.exists(): safety.unlink()
        storage_target = data / "storage"
        for member in bundle.namelist():
            if not member.startswith("storage/"): continue
            relative = Path(member).relative_to("storage")
            if ".." in relative.parts: raise ValueError("Invalid storage path in backup")
            source_bytes = bundle.read(member)
            target = (storage_target / relative).resolve()
            if not target.is_relative_to(storage_target.resolve()): raise ValueError("Invalid storage path in backup")
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True); target.write_bytes(source_bytes)
    return {"valid": True, "created_at": manifest["created_at"], "applied": True}


def main() -> None:
    parser = argparse.ArgumentParser(); parser.add_argument("backup", type=Path); parser.add_argument("--apply", action="store_true"); args = parser.parse_args()
    if args.apply and input("This replaces the local SQLite catalog after creating a safety backup. Type RESTORE to continue: ").strip() != "RESTORE":
        raise SystemExit("Restore cancelled; no database was changed.")
    result = restore(args.backup, apply=args.apply)
    print(f"Backup {('restored' if result['applied'] else 'validated')}; created at {result['created_at']}")
    if not args.apply: print("Preview only. Stop CatalogDesk and rerun with --apply after reviewing this backup.")

if __name__ == "__main__": main()
