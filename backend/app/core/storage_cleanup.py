"""Conservative cleanup for CatalogDesk-owned temporary paths only."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
import json
import logging
import os
from pathlib import Path
import threading
from typing import Iterator

from app.core.paths import data_root

logger = logging.getLogger("catalogdesk.storage_cleanup")
_local_guard = threading.Lock()
_LOCK_NAME = ".catalogdesk-active.lock"


def _ownership_root(root: Path) -> Path:
    base = root.resolve()
    lock_root = base / "jobs" / "locks"
    existing = lock_root if lock_root.exists() else lock_root.parent
    while not existing.exists() and existing != base:
        existing = existing.parent
    if not _inside(existing.resolve(), base):
        raise ValueError("Ownership lock path traverses outside the configured data directory")
    lock_root.mkdir(parents=True, exist_ok=True)
    if lock_root.resolve() != lock_root or not _inside(lock_root.resolve(), base):
        raise ValueError("Ownership lock path escapes the configured data directory")
    return lock_root


def job_staging_lock_path(root: Path, job_id: str) -> Path:
    if not job_id or any(ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for ch in job_id):
        raise ValueError("Invalid job identifier for staging ownership")
    return _ownership_root(root) / f"staging-{job_id}.lock"


def temporary_storage_lock_path(root: Path) -> Path:
    return _ownership_root(root) / "temp-cache.lock"


@contextmanager
def owned_temporary_storage(root: Path) -> Iterator[None]:
    """Writers to data/temp or data/cache hold this while creating or using files."""
    with OwnershipLock(temporary_storage_lock_path(root)):
        yield


class OwnershipLock:
    """Cross-platform exclusive lock stored beside a file or inside a job directory."""

    def __init__(self, lock_path: Path, *, blocking: bool = True):
        self.path = lock_path
        self.blocking = blocking
        self.file = None
        self.locked = False

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.is_symlink():
            raise ValueError("Refusing to use a symbolic link as a storage ownership lock")
        if self.path.exists() and self.path.stat().st_nlink > 1:
            raise ValueError("Refusing to use a hard-linked storage ownership lock")
        self.file = self.path.open("a+b")
        self.file.seek(0, os.SEEK_END)
        if self.file.tell() == 0:
            self.file.write(b"0")
            self.file.flush()
        self.file.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                mode = msvcrt.LK_LOCK if self.blocking else msvcrt.LK_NBLCK
                msvcrt.locking(self.file.fileno(), mode, 1)
            else:
                import fcntl
                flags = fcntl.LOCK_EX | (0 if self.blocking else fcntl.LOCK_NB)
                fcntl.flock(self.file.fileno(), flags)
            self.locked = True
            return self
        except (OSError, BlockingIOError):
            self.file.close()
            self.file = None
            if self.blocking:
                raise
            return None

    def __exit__(self, *_):
        if not self.file:
            return
        try:
            if self.locked:
                if os.name == "nt":
                    import msvcrt
                    self.file.seek(0)
                    msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.file.fileno(), fcntl.LOCK_UN)
        finally:
            self.file.close()
            self.file = None


@contextmanager
def owned_job_staging(root: Path, job_id: str) -> Iterator[Path]:
    staging_root = _allowed_roots(root)["staging"]
    directory = (staging_root / job_id).resolve()
    if not _inside(directory, staging_root) or directory == staging_root:
        raise ValueError("Invalid job staging directory")
    directory.mkdir(parents=True, exist_ok=True)
    with OwnershipLock(job_staging_lock_path(root, job_id)):
        yield directory


def _allowed_roots(root: Path) -> dict[str, Path]:
    base = root.resolve()
    relatives = {"temp": Path("temp"), "cache": Path("cache"),
                 "staging": Path("jobs") / "staging"}
    result = {}
    for name, relative in relatives.items():
        path = base / relative
        if not _inside(path, base):
            raise ValueError("Temporary storage path escapes the configured data directory")
        existing = path if path.exists() else path.parent
        while not existing.exists() and existing != base:
            existing = existing.parent
        if not _inside(existing.resolve(), base):
            raise ValueError("Temporary storage path traverses outside the configured data directory")
        path.mkdir(parents=True, exist_ok=True)
        resolved = path.resolve()
        if resolved != path or not _inside(resolved, base):
            raise ValueError("Temporary storage path escapes the configured data directory")
        result[name] = resolved
    return result


def _inside(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def _walk_values(value, found: set[str], root: Path) -> None:
    if isinstance(value, dict):
        for item in value.values():
            _walk_values(item, found, root)
    elif isinstance(value, (tuple, list)):
        for item in value:
            _walk_values(item, found, root)
    elif isinstance(value, str) and ("\\" in value or "/" in value) and "://" not in value:
        try:
            path = Path(value)
            if path.is_absolute():
                found.add(str(path.resolve()))
            else:
                found.add(str((root / path).resolve()))
                found.add(str((root.parent / path).resolve()))
        except (OSError, RuntimeError):
            pass


def _active_references(db, root: Path) -> tuple[set[str], set[str]]:
    paths: set[str] = set()
    active_ids: set[str] = set()
    for job in db["jobs"].find({"state": {"$in": ["pending", "running"]}}):
        active_ids.add(str(job.get("_id")))
        _walk_values(job.get("payload", {}), paths, root)
        _walk_values(job.get("staging_path", ""), paths, root)
    return paths, active_ids


def _size(path: Path) -> int:
    try:
        if path.is_file() and not path.is_symlink():
            return path.stat().st_size
        if path.is_dir() and not path.is_symlink():
            return sum(child.stat().st_size for child in path.rglob("*") if child.is_file() and not child.is_symlink())
    except OSError:
        return 0
    return 0


def _file_count(path: Path) -> int:
    if path.is_file() and not path.is_symlink():
        return 1
    if path.is_dir() and not path.is_symlink():
        return sum(1 for child in path.rglob("*") if child.is_file() and not child.is_symlink())
    return 0


def storage_usage(root: Path) -> dict:
    roots = _allowed_roots(root)
    values = {}
    for name, folder in roots.items():
        files = [path for path in folder.rglob("*") if path.is_file() and not path.is_symlink()]
        values[name] = {"files": len(files), "bytes": sum(_size(path) for path in files)}
    values["temporary_total_bytes"] = sum(item["bytes"] for item in values.values())
    return values


def _remove_directory_contents(path: Path, allowed_parent: Path) -> None:
    for child in path.iterdir():
        resolved = child.resolve(strict=True)
        if child.is_symlink() or not _inside(resolved, allowed_parent):
            raise ValueError("Refusing to remove a link or path outside the designated temporary directory")
        if child.is_dir():
            _remove_directory_contents(child, allowed_parent)
            child.rmdir()
        else:
            child.unlink()


def _try_remove(path: Path, allowed_parent: Path, referenced: set[str], *, dry_run: bool,
                lock_path: Path | None = None) -> tuple[bool, int, str | None]:
    try:
        resolved = path.resolve(strict=True)
        if not _inside(resolved, allowed_parent) or resolved == allowed_parent or path.is_symlink():
            return False, 0, "outside allowed temporary root or symlink"
        # If an active job refers to any nested file/directory, leave the candidate alone.
        for reference in referenced:
            ref = Path(reference)
            if ref == resolved or _inside(ref, resolved) or _inside(resolved, ref):
                return False, 0, "referenced by an active job"
        lock_path = lock_path or (job_staging_lock_path(allowed_parent.parent.parent, resolved.name)
                                  if allowed_parent.name == "staging" else None)
        lock = OwnershipLock(lock_path, blocking=False) if lock_path else None
        remove_lock_after = False
        context = lock if lock else _NullOwnership()
        with context as acquired:
            if acquired is None:
                return False, 0, "file is actively owned"
            size = _size(resolved)
            if not dry_run:
                if resolved.is_dir():
                    _remove_directory_contents(resolved, allowed_parent)
                    resolved.rmdir()
                else:
                    resolved.unlink()
        return True, size, None
    except FileNotFoundError:
        return False, 0, None
    except Exception as exc:
        return False, 0, type(exc).__name__


class _NullOwnership:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None


def _age_seconds(path: Path, now: datetime) -> float:
    return max(0.0, now.timestamp() - path.stat().st_mtime)


def _job_retention(db, path: Path, active_ids: set[str], settings, now: datetime) -> tuple[bool, str]:
    job_id = path.name
    if job_id in active_ids:
        return False, "active job"
    job = db["jobs"].find_one({"_id": job_id})
    if not job:
        return _age_seconds(path, now) >= settings.local_temp_retention_seconds, "orphan staging retention"
    state = job.get("state")
    if state == "completed":
        return True, "committed job staging"
    if state in {"failed", "cancelled"}:
        changed = job.get("updated_at") or job.get("completed_at") or path.stat().st_mtime
        if isinstance(changed, datetime):
            age = (now - (changed.replace(tzinfo=UTC) if changed.tzinfo is None else changed.astimezone(UTC))).total_seconds()
        else:
            age = _age_seconds(path, now)
        return age >= settings.local_failed_staging_retention_seconds, "failed job retention"
    return False, "job remains retryable"


def cleanup_storage(db, *, root: Path | None = None, settings=None, dry_run: bool = False,
                    now: datetime | None = None) -> dict:
    """Clean only data/temp, data/cache and data/jobs/staging; all other data is out of scope."""
    from app.core.config import get_settings

    settings = settings or get_settings()
    root = (root or data_root(settings.catalogdesk_data_dir or None)).resolve()
    now = now or datetime.now(UTC)
    roots = _allowed_roots(root)
    lock_path = _ownership_root(root) / "cleanup.lock"
    summary = {"dry_run": dry_run, "started_at": now.isoformat(), "deleted_files": 0,
               "deleted_directories": 0, "would_delete_files": 0, "would_delete_directories": 0,
               "reclaimed_bytes": 0, "skipped_active": 0,
               "skipped_retained": 0, "errors": [], "usage_before": storage_usage(root)}
    with _local_guard:
        with OwnershipLock(lock_path, blocking=False) as acquired:
            if acquired is None:
                summary["errors"].append("cleanup already running")
                summary["finished_at"] = datetime.now(UTC).isoformat()
                _record_cleanup(root, summary)
                return summary
            active_paths, active_ids = _active_references(db, root)
            candidates: list[tuple[Path, Path, bool, str]] = []
            temporary_owner = OwnershipLock(temporary_storage_lock_path(root), blocking=False)
            temporary_lock = temporary_owner.__enter__()
            try:
                if temporary_lock is None:
                    summary["skipped_active"] += sum(
                        1 for name in ("temp", "cache") for path in roots[name].rglob("*") if path.is_file())
                else:
                    for name in ("temp", "cache"):
                        folder = roots[name]
                        ttl = settings.local_cache_ttl_seconds if name == "cache" else settings.local_temp_retention_seconds
                        for path in sorted(folder.rglob("*"), key=lambda item: len(item.parts)):
                            if path.name == _LOCK_NAME or path.name.endswith(_LOCK_NAME) or path.is_symlink():
                                continue
                            if path.is_dir():
                                continue
                            try:
                                expired = _age_seconds(path, now) >= ttl
                            except OSError:
                                continue
                            if expired:
                                candidates.append((path, folder, False, name))
                staging = roots["staging"]
                for directory in staging.iterdir():
                    if directory.is_symlink() or not directory.is_dir():
                        continue
                    eligible, reason = _job_retention(db, directory, active_ids, settings, now)
                    if eligible:
                        candidates.append((directory, staging, True, reason))
                    elif reason == "active job":
                        summary["skipped_active"] += 1
                    else:
                        summary["skipped_retained"] += 1

                for path, allowed, is_tree, reason in candidates:
                    candidate_lock = job_staging_lock_path(root, path.name) if allowed == staging else None
                    file_count = _file_count(path)
                    ok, size, error = _try_remove(path, allowed, active_paths, dry_run=dry_run,
                                                  lock_path=candidate_lock)
                    if ok:
                        if dry_run:
                            summary["would_delete_directories"] += int(is_tree)
                            summary["would_delete_files"] += file_count
                        elif is_tree:
                            summary["deleted_directories"] += 1
                            summary["deleted_files"] += file_count
                        else:
                            summary["deleted_files"] += 1
                        summary["reclaimed_bytes"] += size
                    elif error == "referenced by an active job" or error == "file is actively owned":
                        summary["skipped_active"] += 1
                    elif error:
                        summary["errors"].append({"path": str(path.relative_to(root)), "error": error})

                # Retention age remains authoritative even when over quota. Expired files
                # were already considered above; never evict a still-retained working file.
                limit = settings.local_temp_storage_limit_gb * 1024 ** 3
                current_bytes = storage_usage(root)["temporary_total_bytes"]
                if current_bytes > limit and not dry_run and temporary_lock is not None:
                    excess = current_bytes - limit
                    for name in ("cache", "temp"):
                        folder = roots[name]
                        ttl = settings.local_cache_ttl_seconds if name == "cache" else settings.local_temp_retention_seconds
                        files = sorted((p for p in folder.rglob("*") if p.is_file() and not p.is_symlink()
                                        and not p.name.endswith(_LOCK_NAME)
                                        and _age_seconds(p, now) >= ttl), key=lambda p: p.stat().st_mtime)
                        for path in files:
                            if excess <= 0:
                                break
                            ok, size, error = _try_remove(path, folder, active_paths, dry_run=dry_run)
                            if ok:
                                summary["deleted_files"] += 1
                                summary["reclaimed_bytes"] += size
                                excess -= size
                            elif error:
                                summary["skipped_active"] += 1
                    if excess > 0:
                        summary["errors"].append({"error": "temporary storage quota remains exceeded because remaining files are retained or protected",
                                                  "excess_bytes": excess})
                elif current_bytes > limit:
                    why = "dry-run did not evict any files" if dry_run else "temporary files are actively owned"
                    summary["errors"].append({"error": f"temporary storage quota exceeds limit; {why}",
                                              "excess_bytes": current_bytes - limit})
                summary["usage_after"] = storage_usage(root) if not dry_run else summary["usage_before"]
            finally:
                if temporary_lock is not None:
                    temporary_owner.__exit__(None, None, None)
    summary["finished_at"] = datetime.now(UTC).isoformat()
    _record_cleanup(root, summary)
    return summary


def _record_cleanup(root: Path, summary: dict) -> None:
    log_path = root / "logs" / "cleanup.jsonl"
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(summary, default=str, separators=(",", ":")) + "\n")
    except OSError as exc:
        logger.error("cleanup_audit_log_failed error_type=%s", type(exc).__name__)
    logger.info("temporary_storage_cleanup %s", json.dumps(summary, default=str, separators=(",", ":")))

