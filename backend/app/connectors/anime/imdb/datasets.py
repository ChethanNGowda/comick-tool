"""Streaming readers and disk-backed join for IMDb's official TSV.GZ datasets."""

from __future__ import annotations

import csv
import gzip
import json
import sqlite3
import tempfile
import shutil
from uuid import uuid4
from collections.abc import Callable, Iterator, Mapping
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from app.core.config import get_settings
from app.core.paths import data_root
from app.core.storage_cleanup import owned_temporary_storage

import httpx

DATASET_BASE_URL = "https://datasets.imdbws.com/"
DATASET_FILES = {
    "basics": "title.basics.tsv.gz",
    "episodes": "title.episode.tsv.gz",
    "akas": "title.akas.tsv.gz",
    "ratings": "title.ratings.tsv.gz",
    "crew": "title.crew.tsv.gz",
    "principals": "title.principals.tsv.gz",
}
REQUIRED_FILES = ("basics", "episodes", "akas")
NULL = "\\N"


@dataclass(frozen=True)
class IMDbEpisode:
    tconst: str
    parent_tconst: str
    parent_title: str | None
    parent_original_title: str | None
    parent_alternate_titles: tuple[dict[str, str | int | bool | None], ...]
    source_title: str
    original_title: str
    alternate_titles: tuple[dict[str, str | int | bool | None], ...]
    source_runtime_minutes: int | None
    release_year: int | None
    genres: tuple[str, ...]
    season_number: int | None
    episode_number: int | None
    rating: float | None
    vote_count: int | None
    directors: tuple[str, ...]
    writers: tuple[str, ...]
    principals: tuple[dict[str, str | int | None], ...]
    field_provenance: dict[str, dict]
    provenance: dict
    anime_match_status: str


@dataclass(frozen=True)
class IMDbSeries:
    tconst: str
    title_type: str
    source_title: str
    original_title: str
    alternate_titles: tuple[dict[str, str | int | bool | None], ...]
    source_runtime_minutes: int | None
    release_year: int | None
    end_year: int | None
    genres: tuple[str, ...]
    rating: float | None
    vote_count: int | None
    anime_match_status: str
    field_provenance: dict[str, dict]
    provenance: dict


@dataclass
class ImportSummary:
    rows: dict[str, int]
    emitted_episodes: int = 0
    emitted_series: int = 0
    skipped_unjoined_episodes: int = 0
    coverage_complete: bool = True
    imported_at: str = ""
    field_coverage: dict[str, str] | None = None


def download_official_dataset(name: str, destination: str | Path, timeout: float = 60.0,
                              temporary_root: str | Path | None = None) -> Path:
    """Stream one official public dataset file to disk; never fetch arbitrary URLs."""
    if name not in DATASET_FILES:
        raise ValueError(f"Unknown IMDb dataset: {name}")
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary_dir = Path(temporary_root) if temporary_root else data_root(get_settings().catalogdesk_data_dir or None) / "temp"
    temporary_dir.mkdir(parents=True, exist_ok=True)
    designated_temp = (data_root(get_settings().catalogdesk_data_dir or None) / "temp").resolve()
    resolved_temp = temporary_dir.resolve()
    if resolved_temp != designated_temp and designated_temp not in resolved_temp.parents:
        raise ValueError("IMDb partial downloads must be stored under CatalogDesk data/temp")
    temporary = temporary_dir / f"imdb-{uuid4().hex}-{target.name}.part"
    url = DATASET_BASE_URL + DATASET_FILES[name]
    try:
        with owned_temporary_storage(data_root(get_settings().catalogdesk_data_dir or None)):
            with httpx.stream("GET", url, timeout=timeout, follow_redirects=False) as response:
                response.raise_for_status()
                if response.url.host != "datasets.imdbws.com":
                    raise ValueError("IMDb dataset download redirected away from the official host")
                with temporary.open("wb") as output:
                    for chunk in response.iter_bytes(chunk_size=1024 * 1024):
                        output.write(chunk)
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary.replace(target)
        return target
    except Exception:
        raise


def _optional_int(value: str | None) -> int | None:
    if value in (None, "", NULL):
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _optional_float(value: str | None) -> float | None:
    if value in (None, "", NULL):
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _array(value: str | None) -> tuple[str, ...]:
    if value in (None, "", NULL):
        return ()
    return tuple(part for part in value.split(",") if part and part != NULL)


def stream_tsv_gz(path: str | Path) -> Iterator[dict[str, str]]:
    """Yield one row at a time; memory use is bounded by the current TSV line."""
    file_path = Path(path)
    try:
        with gzip.open(file_path, "rt", encoding="utf-8", newline="") as source:
            reader = csv.DictReader(source, delimiter="\t")
            if not reader.fieldnames:
                raise ValueError(f"IMDb dataset {file_path.name} has no header")
            for row in reader:
                yield {str(key): (value or "") for key, value in row.items() if key is not None}
    except (OSError, EOFError) as exc:
        raise ValueError(f"Could not read IMDb gzip dataset {file_path}: {exc}") from exc


def _expect(path: str | Path, fields: set[str]) -> Iterator[dict[str, str]]:
    rows = stream_tsv_gz(path)
    try:
        first = next(rows)
    except StopIteration as exc:
        raise ValueError(f"IMDb dataset {Path(path).name} is empty") from exc
    # Validate against the actual header without buffering the file: the first row keys are headers.
    missing = fields.difference(first.keys())
    if missing:
        raise ValueError(f"IMDb dataset {Path(path).name} is missing columns: {', '.join(sorted(missing))}")
    yield first
    yield from rows


def _grouped(cursor: sqlite3.Cursor) -> Iterator[tuple[str, list[sqlite3.Row]]]:
    current_id: str | None = None
    values: list[sqlite3.Row] = []
    for row in cursor:
        row_id = row[0]
        if current_id is not None and row_id != current_id:
            yield current_id, values
            values = []
        current_id = row_id
        values.append(row)
    if current_id is not None:
        yield current_id, values


class IMDbBulkDatasetImporter:
    """Parse the six official files using a temporary disk-backed SQLite join.

    `sink` receives normalized episode records. Callers should persist these as source
    observations/proposals; they must not overwrite verified manual catalog fields.
    """

    def __init__(self, include_ratings: bool = False, batch_size: int = 3000):
        self.include_ratings = include_ratings
        self.batch_size = max(100, batch_size)

    def import_files(self, files: Mapping[str, str | Path], sink: Callable[[IMDbEpisode | IMDbSeries], None],
                     temporary_root: str | Path | None = None, retain_staging: bool = False) -> ImportSummary:
        missing = set(REQUIRED_FILES).difference(files)
        if missing:
            raise ValueError(f"Missing required IMDb datasets: {', '.join(sorted(missing))}")
        if self.include_ratings and "ratings" not in files:
            raise ValueError("Ratings were enabled but title.ratings.tsv.gz was not supplied")
        from app.core.config import get_settings
        from app.core.paths import data_root
        configured_root = data_root(get_settings().catalogdesk_data_dir or None)
        if temporary_root is None:
            temporary_root = configured_root / ("jobs/staging" if retain_staging else "temp")
        temporary_path = Path(temporary_root).resolve()
        expected_root = (configured_root / ("jobs/staging" if retain_staging else "temp")).resolve()
        if temporary_path != expected_root and expected_root not in temporary_path.parents:
            raise ValueError("IMDb processing temporary files must remain under CatalogDesk data/temp or data/jobs/staging")
        context = nullcontext() if retain_staging else owned_temporary_storage(configured_root)
        with context:
            if temporary_root:
                Path(temporary_root).mkdir(parents=True, exist_ok=True)
            if retain_staging:
                folder = Path(temporary_root) / "imdb-extraction"
                # The caller holds the parent job ownership lock, so stale work from a
                # prior failed attempt can be reset without racing another worker.
                if folder.exists():
                    shutil.rmtree(folder)
                folder.mkdir(parents=True)
                staging_context = None
            else:
                staging_context = tempfile.TemporaryDirectory(prefix="catalogdesk-imdb-", dir=temporary_root)
                folder = None
            if staging_context:
                folder = Path(staging_context.name)
            try:
                db_path = Path(folder) / "staging.sqlite3"
                connection = sqlite3.connect(db_path)
                connection.row_factory = sqlite3.Row
                try:
                    self._schema(connection)
                    rows: dict[str, int] = {}
                    self._load_basics(connection, files["basics"], rows)
                    self._load_episodes(connection, files["episodes"], rows)
                    self._load_akas(connection, files["akas"], rows)
                    for name, loader in (("ratings", self._load_ratings), ("crew", self._load_crew), ("principals", self._load_principals)):
                        if name in files and (name != "ratings" or self.include_ratings):
                            loader(connection, files[name], rows)
                    connection.commit()
                    summary = ImportSummary(rows=rows, imported_at=datetime.now(UTC).isoformat())
                    summary.field_coverage = {
                        "series_and_episode_identity": "complete",
                        "alternate_titles": "complete" if "akas" in files else "unavailable",
                        "ratings": "complete" if self.include_ratings and "ratings" in files else "disabled" if not self.include_ratings else "unavailable",
                        "crew": "complete" if "crew" in files else "unavailable",
                        "principals": "complete" if "principals" in files else "unavailable",
                    }
                    summary.emitted_episodes, summary.skipped_unjoined_episodes = self._emit(connection, sink, summary)
                    summary.emitted_series = self._emit_series(connection, sink, summary)
                    summary.coverage_complete = summary.skipped_unjoined_episodes == 0
                    summary.field_coverage["series_and_episode_identity"] = "complete" if summary.coverage_complete else "partial"
                    return summary
                finally:
                    connection.close()
            finally:
                if staging_context:
                    staging_context.cleanup()

    @staticmethod
    def _schema(db: sqlite3.Connection) -> None:
        db.executescript("""
            CREATE TABLE basics(tconst TEXT PRIMARY KEY, title_type TEXT, primary_title TEXT, original_title TEXT,
              start_year INTEGER, end_year INTEGER, runtime_minutes INTEGER, genres TEXT);
            CREATE TABLE episodes(tconst TEXT PRIMARY KEY, parent_tconst TEXT, season_number INTEGER, episode_number INTEGER);
            CREATE TABLE akas(tconst TEXT, ordering INTEGER, title TEXT, region TEXT, language TEXT, types TEXT,
              attributes TEXT, is_original INTEGER, UNIQUE(tconst, ordering));
            CREATE TABLE ratings(tconst TEXT PRIMARY KEY, average_rating REAL, num_votes INTEGER);
            CREATE TABLE crew(tconst TEXT PRIMARY KEY, directors TEXT, writers TEXT);
            CREATE TABLE principals(tconst TEXT, ordering INTEGER, nconst TEXT, category TEXT, job TEXT, characters TEXT,
              UNIQUE(tconst, ordering));
        """)

    def _insert(self, db: sqlite3.Connection, sql: str, values: Iterator[tuple], count: dict[str, int], name: str) -> None:
        batch: list[tuple] = []
        try:
            for value in values:
                batch.append(value)
                if len(batch) >= self.batch_size:
                    db.executemany(sql, batch)
                    count[name] += len(batch)
                    batch.clear()
            if batch:
                db.executemany(sql, batch)
                count[name] += len(batch)
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"Duplicate IMDb row key or invalid row in {DATASET_FILES[name]}: {exc}") from exc
        db.commit()

    def _load_basics(self, db: sqlite3.Connection, path: str | Path, counts: dict[str, int]) -> None:
        counts["basics"] = 0
        self._insert(db, "INSERT INTO basics VALUES(?,?,?,?,?,?,?,?)", (
            (r["tconst"], r["titleType"], r["primaryTitle"], r["originalTitle"], _optional_int(r["startYear"]),
             _optional_int(r["endYear"]), _optional_int(r["runtimeMinutes"]), r["genres"])
            for r in _expect(path, {"tconst", "titleType", "primaryTitle", "originalTitle", "startYear", "endYear", "runtimeMinutes", "genres"})
        ), counts, "basics")

    def _load_episodes(self, db: sqlite3.Connection, path: str | Path, counts: dict[str, int]) -> None:
        counts["episodes"] = 0
        self._insert(db, "INSERT INTO episodes VALUES(?,?,?,?)", (
            (r["tconst"], r["parentTconst"], _optional_int(r["seasonNumber"]), _optional_int(r["episodeNumber"]))
            for r in _expect(path, {"tconst", "parentTconst", "seasonNumber", "episodeNumber"})
        ), counts, "episodes")

    def _load_akas(self, db: sqlite3.Connection, path: str | Path, counts: dict[str, int]) -> None:
        counts["akas"] = 0
        self._insert(db, "INSERT INTO akas VALUES(?,?,?,?,?,?,?,?)", (
            (r["titleId"], _optional_int(r["ordering"]), r["title"], r["region"], r["language"], r["types"],
             r["attributes"], int(r["isOriginalTitle"] == "1"))
            for r in _expect(path, {"titleId", "ordering", "title", "region", "language", "types", "attributes", "isOriginalTitle"})
        ), counts, "akas")

    def _load_ratings(self, db: sqlite3.Connection, path: str | Path, counts: dict[str, int]) -> None:
        counts["ratings"] = 0
        self._insert(db, "INSERT INTO ratings VALUES(?,?,?)", (
            (r["tconst"], _optional_float(r["averageRating"]), _optional_int(r["numVotes"]))
            for r in _expect(path, {"tconst", "averageRating", "numVotes"})
        ), counts, "ratings")

    def _load_crew(self, db: sqlite3.Connection, path: str | Path, counts: dict[str, int]) -> None:
        counts["crew"] = 0
        self._insert(db, "INSERT INTO crew VALUES(?,?,?)", (
            (r["tconst"], json.dumps(_array(r["directors"])), json.dumps(_array(r["writers"])))
            for r in _expect(path, {"tconst", "directors", "writers"})
        ), counts, "crew")

    def _load_principals(self, db: sqlite3.Connection, path: str | Path, counts: dict[str, int]) -> None:
        counts["principals"] = 0
        self._insert(db, "INSERT INTO principals VALUES(?,?,?,?,?,?)", (
            (r["tconst"], _optional_int(r["ordering"]), r["nconst"], r["category"], r["job"], r["characters"])
            for r in _expect(path, {"tconst", "ordering", "nconst", "category", "job", "characters"})
        ), counts, "principals")

    @staticmethod
    def _emit(db: sqlite3.Connection, sink: Callable[[IMDbEpisode], None], summary: ImportSummary) -> tuple[int, int]:
        aka_query = "SELECT tconst, ordering, title, region, language, types, attributes, is_original FROM akas ORDER BY tconst, ordering"
        aka_groups = iter(_grouped(db.execute(aka_query)))
        parent_aka_groups = iter(_grouped(db.execute(aka_query)))
        rating_groups = iter(_grouped(db.execute("SELECT tconst, average_rating, num_votes FROM ratings ORDER BY tconst")))
        crew_groups = iter(_grouped(db.execute("SELECT tconst, directors, writers FROM crew ORDER BY tconst")))
        principal_groups = iter(_grouped(db.execute("SELECT tconst, ordering, nconst, category, job, characters FROM principals ORDER BY tconst, ordering")))
        current = {"akas": next(aka_groups, None), "parent_akas": next(parent_aka_groups, None),
                   "ratings": next(rating_groups, None), "crew": next(crew_groups, None), "principals": next(principal_groups, None)}
        cursors = {"akas": aka_groups, "parent_akas": parent_aka_groups,
                   "ratings": rating_groups, "crew": crew_groups, "principals": principal_groups}

        def take_group(name: str, tconst: str):
            group = current[name]
            while group is not None and group[0] < tconst:
                group = next(cursors[name], None)
            if group is not None and group[0] == tconst:
                current[name] = next(cursors[name], None)
                return group[1]
            current[name] = group
            return []

        emitted = skipped = 0
        cursor = db.execute("""SELECT e.tconst, e.parent_tconst, e.season_number, e.episode_number,
            b.primary_title, b.original_title, b.start_year, b.runtime_minutes, b.genres,
            parent.primary_title AS parent_title, parent.original_title AS parent_original_title
            FROM episodes e LEFT JOIN basics b ON b.tconst=e.tconst
            LEFT JOIN basics parent ON parent.tconst=e.parent_tconst ORDER BY e.tconst""")
        for row in cursor:
            tconst = row["tconst"]
            if row["primary_title"] is None:
                skipped += 1
                continue
            akas = take_group("akas", tconst)
            parent_akas = take_group("parent_akas", row["parent_tconst"])
            ratings = take_group("ratings", tconst)
            crew = take_group("crew", tconst)
            principals = take_group("principals", tconst)
            rating = ratings[0] if ratings else None
            crew_row = crew[0] if crew else None
            episode = IMDbEpisode(
                tconst=tconst,
                parent_tconst=row["parent_tconst"],
                parent_title=row["parent_title"],
                parent_original_title=row["parent_original_title"],
                parent_alternate_titles=tuple({"title": aka[2], "region": aka[3], "language": aka[4], "types": aka[5],
                                               "attributes": aka[6], "is_original": bool(aka[7])} for aka in parent_akas),
                source_title=row["primary_title"],
                original_title=row["original_title"],
                alternate_titles=tuple({"title": aka[2], "region": aka[3], "language": aka[4], "types": aka[5],
                                        "attributes": aka[6], "is_original": bool(aka[7])} for aka in akas),
                source_runtime_minutes=row["runtime_minutes"],
                release_year=row["start_year"],
                genres=_array(row["genres"]),
                season_number=row["season_number"],
                episode_number=row["episode_number"],
                rating=rating[1] if rating else None,
                vote_count=rating[2] if rating else None,
                directors=tuple(json.loads(crew_row[1])) if crew_row else (),
                writers=tuple(json.loads(crew_row[2])) if crew_row else (),
                principals=tuple({"nconst": principal[2], "category": principal[3], "job": principal[4],
                                  "characters": principal[5], "ordering": principal[1]} for principal in principals),
                field_provenance={
                    **{field: {"provider": "IMDb", "source_file": DATASET_FILES["basics"],
                               "provider_id": tconst, "observed_at": summary.imported_at}
                       for field in ("source_title", "original_title", "release_year", "source_runtime_minutes", "genres")},
                    **{field: {"provider": "IMDb", "source_file": DATASET_FILES["episodes"],
                               "provider_id": tconst, "parent_provider_id": row["parent_tconst"],
                               "observed_at": summary.imported_at}
                       for field in ("season_number", "episode_number", "parent_tconst")},
                    **{field: {"provider": "IMDb", "source_file": DATASET_FILES["basics"],
                               "provider_id": row["parent_tconst"], "observed_at": summary.imported_at}
                       for field in ("parent_title", "parent_original_title")},
                    "alternate_titles": {"provider": "IMDb", "source_file": DATASET_FILES["akas"],
                                         "provider_id": tconst, "observed_at": summary.imported_at},
                    "parent_alternate_titles": {"provider": "IMDb", "source_file": DATASET_FILES["akas"],
                                                "provider_id": row["parent_tconst"], "observed_at": summary.imported_at},
                    **({"rating": {"provider": "IMDb", "source_file": DATASET_FILES["ratings"],
                                    "provider_id": tconst, "observed_at": summary.imported_at},
                        "vote_count": {"provider": "IMDb", "source_file": DATASET_FILES["ratings"],
                                       "provider_id": tconst, "observed_at": summary.imported_at}} if rating else {}),
                    **({"directors": {"provider": "IMDb", "source_file": DATASET_FILES["crew"],
                                       "provider_id": tconst, "observed_at": summary.imported_at},
                        "writers": {"provider": "IMDb", "source_file": DATASET_FILES["crew"],
                                    "provider_id": tconst, "observed_at": summary.imported_at}} if crew_row else {}),
                    **({"principals": {"provider": "IMDb", "source_file": DATASET_FILES["principals"],
                                        "provider_id": tconst, "observed_at": summary.imported_at}} if principals else {}),
                },
                provenance={"provider": "IMDb", "provider_id": tconst, "parent_provider_id": row["parent_tconst"],
                            "source_file": DATASET_FILES["basics"],
                            "source_files": {name: DATASET_FILES[name] for name in ("basics", "episodes", "akas", "ratings", "crew", "principals") if summary.rows.get(name)},
                            "observed_at": summary.imported_at,
                            "license_mode": "individual_personal_use", "verified": True},
                anime_match_status="unverified",
            )
            sink(episode)
            emitted += 1
        return emitted, skipped

    @staticmethod
    def _emit_series(db: sqlite3.Connection, sink: Callable[[IMDbSeries], None], summary: ImportSummary) -> int:
        aka_groups = iter(_grouped(db.execute("SELECT tconst, ordering, title, region, language, types, attributes, is_original FROM akas ORDER BY tconst, ordering")))
        rating_groups = iter(_grouped(db.execute("SELECT tconst, average_rating, num_votes FROM ratings ORDER BY tconst")))
        current_akas = next(aka_groups, None)
        current_ratings = next(rating_groups, None)

        emitted = 0
        cursor = db.execute("""SELECT tconst, title_type, primary_title, original_title, start_year, end_year,
            runtime_minutes, genres FROM basics WHERE title_type IN ('tvSeries','tvMiniSeries') ORDER BY tconst""")
        # Use simple stream-aligned group joins; each title holds only its own aliases/rating.
        for row in cursor:
            tconst = row["tconst"]
            aka_group = current_akas
            while aka_group is not None and aka_group[0] < tconst:
                aka_group = next(aka_groups, None)
            if aka_group is not None and aka_group[0] == tconst:
                akas = aka_group[1]
                current_akas = next(aka_groups, None)
            else:
                akas = []
                current_akas = aka_group
            rating_group = current_ratings
            while rating_group is not None and rating_group[0] < tconst:
                rating_group = next(rating_groups, None)
            if rating_group is not None and rating_group[0] == tconst:
                ratings = rating_group[1]
                current_ratings = next(rating_groups, None)
            else:
                ratings = []
                current_ratings = rating_group
            rating = ratings[0] if ratings else None
            sink(IMDbSeries(
                tconst=tconst, title_type=row["title_type"], source_title=row["primary_title"],
                original_title=row["original_title"],
                alternate_titles=tuple({"title": aka[2], "region": aka[3], "language": aka[4], "types": aka[5],
                                        "attributes": aka[6], "is_original": bool(aka[7])} for aka in akas),
                source_runtime_minutes=row["runtime_minutes"], release_year=row["start_year"],
                end_year=row["end_year"], genres=_array(row["genres"]), rating=rating[1] if rating else None,
                vote_count=rating[2] if rating else None, anime_match_status="unverified",
                field_provenance={
                    **{field: {"provider": "IMDb", "source_file": DATASET_FILES["basics"],
                               "provider_id": tconst, "observed_at": summary.imported_at}
                       for field in ("title_type", "source_title", "original_title", "release_year", "end_year", "source_runtime_minutes", "genres")},
                    "alternate_titles": {"provider": "IMDb", "source_file": DATASET_FILES["akas"],
                                         "provider_id": tconst, "observed_at": summary.imported_at},
                    **({"rating": {"provider": "IMDb", "source_file": DATASET_FILES["ratings"],
                                    "provider_id": tconst, "observed_at": summary.imported_at},
                        "vote_count": {"provider": "IMDb", "source_file": DATASET_FILES["ratings"],
                                       "provider_id": tconst, "observed_at": summary.imported_at}} if rating else {}),
                },
                provenance={"provider": "IMDb", "provider_id": tconst, "source_file": DATASET_FILES["basics"],
                            "source_files": {"basics": DATASET_FILES["basics"], "akas": DATASET_FILES["akas"],
                                             **({"ratings": DATASET_FILES["ratings"]} if rating else {})},
                            "observed_at": summary.imported_at, "license_mode": "individual_personal_use",
                            "verified": True},
            ))
            emitted += 1
        return emitted
