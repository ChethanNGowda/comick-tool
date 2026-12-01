from pathlib import Path
from app.core.config import get_settings
from app.database.sqlite import SQLiteDatabase
from app.core.paths import PROJECT_ROOT


def main() -> None:
    settings = get_settings()
    database_path = Path(settings.catalogdesk_sqlite_path)
    if not database_path.is_absolute():
        database_path = PROJECT_ROOT / database_path
    database = SQLiteDatabase(database_path)
    try:
        database.connect()
        db = database
        print("SQLite: connected")
        for state in ("pending", "running", "completed", "failed", "cancelled"):
            print(f"Jobs {state}: {db['jobs'].count_documents({'state': state})}")
        worker = db["local_worker_status"].find_one({"_id": "local"}) or {}
        print(f"Worker: {'running' if worker.get('active') else 'offline'}")
        failed = db["jobs"].count_documents({"state": "failed"})
        print(f"Failed jobs: {failed}")
        source = db["source_status"].find_one({}, {"source_id": 1, "last_successful_request": 1}, sort=[("last_successful_request", -1)])
        print(f"Last provider sync: {source.get('source_id')} {source.get('last_successful_request')}" if source else "Last provider sync: none")
    except Exception as exc:
        print(f"SQLite: unavailable ({type(exc).__name__})")
    finally:
        database.close()


if __name__ == "__main__":
    main()
