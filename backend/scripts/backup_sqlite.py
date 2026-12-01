"""Create and validate a project-local SQLite snapshot backup."""
from __future__ import annotations

import argparse
from datetime import UTC, datetime
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import zipfile

from app.core.config import get_settings
from app.core.paths import PROJECT_ROOT, data_root


def create_backup(*, keep: int = 10) -> Path:
    settings = get_settings()
    data = data_root(settings.catalogdesk_data_dir or None)
    db_path = Path(settings.catalogdesk_sqlite_path)
    if not db_path.is_absolute(): db_path = PROJECT_ROOT / db_path
    if not db_path.is_file(): raise FileNotFoundError(f"SQLite database does not exist: {db_path}")
    backups = data / "backups"; backups.mkdir(parents=True, exist_ok=True)
    (data / "temp").mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S-%f")
    with tempfile.TemporaryDirectory(prefix="backup-", dir=data / "temp") as work:
        stage = Path(work); snapshot = stage / "catalogdesk.sqlite3"
        source = sqlite3.connect(str(db_path), timeout=30)
        target = sqlite3.connect(str(snapshot))
        try: source.backup(target)
        finally: target.close(); source.close()
        check = sqlite3.connect(str(snapshot))
        try:
            if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok": raise RuntimeError("SQLite snapshot failed integrity_check")
        finally: check.close()
        storage = data / "storage"
        if storage.is_dir(): shutil.copytree(storage, stage / "storage")
        (stage / "manifest.json").write_text(json.dumps({
            "application": "CatalogDesk", "version": "0.1.0", "created_at": datetime.now(UTC).isoformat(),
            "database_file": "catalogdesk.sqlite3", "database_integrity": "ok",
            "includes": ["SQLite online backup snapshot", "project storage assets", "configuration template"],
            "secrets_included": False,
        }, indent=2), encoding="utf-8")
        shutil.copy2(PROJECT_ROOT / ".env.example", stage / ".env.example")
        archive = backups / f"catalogdesk-{stamp}.zip"
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            for item in stage.rglob("*"):
                if item.is_file(): bundle.write(item, item.relative_to(stage))
        validate_backup(archive)
    older = sorted(backups.glob("catalogdesk-*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in older[max(1, keep):]: old.unlink()
    return archive


def validate_backup(archive: Path) -> dict:
    with zipfile.ZipFile(archive) as bundle:
        bad = bundle.testzip()
        if bad: raise ValueError(f"Backup archive member failed CRC: {bad}")
        manifest = json.loads(bundle.read("manifest.json"))
        if manifest.get("application") != "CatalogDesk" or manifest.get("database_file") != "catalogdesk.sqlite3":
            raise ValueError("Backup manifest is invalid")
        with tempfile.TemporaryDirectory() as temp:
            db = Path(temp) / "catalogdesk.sqlite3"
            db.write_bytes(bundle.read("catalogdesk.sqlite3"))
            connection = sqlite3.connect(str(db))
            try:
                if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok": raise ValueError("Backup SQLite integrity check failed")
            finally: connection.close()
        return manifest


def main() -> None:
    parser = argparse.ArgumentParser(); parser.add_argument("--keep", type=int, default=10); args = parser.parse_args()
    result = create_backup(keep=max(1, args.keep)); print(f"Backup validated: {result}")

if __name__ == "__main__": main()
