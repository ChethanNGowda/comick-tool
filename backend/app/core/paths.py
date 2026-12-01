from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DATA_DIRECTORIES = (
    "database", "storage/covers", "storage/screenshots", "storage/authorised_media",
    "storage/exports", "storage/thumbnails", "backups", "cache", "jobs", "jobs/staging", "jobs/locks", "logs", "temp", "imdb",
)


def data_root(configured: str | None = None) -> Path:
    raw = configured or "data"
    path = Path(raw)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path.resolve()


def ensure_data_directories(configured: str | None = None) -> Path:
    root = data_root(configured)
    root.mkdir(parents=True, exist_ok=True)
    for child in DATA_DIRECTORIES:
        (root / child).mkdir(parents=True, exist_ok=True)
    return root
