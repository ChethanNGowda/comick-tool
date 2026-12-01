"""Import official IMDb bulk files from an owner-provided local directory."""

from pathlib import Path
from datetime import UTC, datetime

from app.connectors.anime.imdb.connector import IMDbConnector
from app.connectors.anime.imdb.datasets import DATASET_FILES
from app.connectors.anime.imdb.licensing import bulk_mode_ready
from app.connectors.anime.imdb.repository import IMDbSQLiteSink
from app.core.config import get_settings
from app.database.sqlite import SQLiteDatabase
from app.core.paths import PROJECT_ROOT


def main() -> None:
    settings = get_settings()
    ready, reason = bulk_mode_ready(settings)
    if not ready:
        raise SystemExit(reason or "IMDb bulk connector disabled")
    connector = IMDbConnector(settings)
    data_dir = Path(settings.imdb_dataset_dir)
    if not data_dir.is_absolute():
        data_dir = PROJECT_ROOT / data_dir
    expected = {name: data_dir / filename for name, filename in DATASET_FILES.items()}
    files = {name: path for name, path in expected.items() if path.is_file()}
    missing = [name for name in ("basics", "episodes", "akas") if name not in files]
    if missing:
        raise SystemExit(f"Missing required official IMDb files in {data_dir}: {', '.join(missing)}")
    database_path = Path(settings.catalogdesk_sqlite_path)
    if not database_path.is_absolute():
        database_path = PROJECT_ROOT / database_path
    database = SQLiteDatabase(database_path)
    try:
        database.connect()
        sink = IMDbSQLiteSink(database)
        try:
            summary = connector.import_bulk_files(files, sink)
            sink.flush()
            database["source_status"].update_one(
            {"source_id": "imdb", "mode": "bulk"},
            {"$set": {"source_id": "imdb", "mode": "bulk", "status": "success",
                      "coverage_status": "complete" if summary.coverage_complete else "partial",
                      "pagination_status": "complete", "returned_record_count": summary.emitted_episodes + summary.emitted_series,
                      "returned_episode_count": summary.emitted_episodes, "returned_series_count": summary.emitted_series,
                      "skipped_unjoined_episodes": summary.skipped_unjoined_episodes,
                      "last_successful_request": summary.imported_at, "last_failed_request": None,
                      "rows": summary.rows, "field_coverage": summary.field_coverage}},
            upsert=True,
            )
            print(f"Imported {summary.emitted_series} series and {summary.emitted_episodes} episode observations; skipped {summary.skipped_unjoined_episodes} unmatched rows.")
        except Exception as exc:
            database["source_status"].update_one(
                {"source_id": "imdb", "mode": "bulk"},
                {"$set": {"source_id": "imdb", "mode": "bulk", "status": "failed",
                          "last_failed_request": datetime.now(UTC).isoformat(),
                          "error_details": str(exc)}},
                upsert=True,
            )
            raise
    finally:
        database.close()


if __name__ == "__main__":
    main()
