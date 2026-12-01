"""SQLite persistence for private IMDb source observations and provenance."""

from __future__ import annotations

import re
from dataclasses import asdict


from app.connectors.anime.imdb.datasets import IMDbEpisode, IMDbSeries


class IMDbSQLiteSink:
    def __init__(self, database, batch_size: int = 1000):
        self.collection = database["imdb_source_records"]
        self.batch_size = batch_size
        self.operations: list[dict] = []
        self.written = 0
        self.collection.create_index([("tconst", 1), ("observed_at", 1)], unique=True)
        self.collection.create_index([("parent_tconst", 1), ("season_number", 1), ("episode_number", 1)])

    def __call__(self, episode: IMDbEpisode | IMDbSeries) -> None:
        document = asdict(episode)
        document["record_type"] = "episode" if isinstance(episode, IMDbEpisode) else "series"
        document["observed_at"] = episode.provenance["observed_at"]
        # Immutable, timestamped observations preserve each imported dataset value.
        self.operations.append(document)
        if len(self.operations) >= self.batch_size:
            self.flush()

    def flush(self) -> int:
        if self.operations:
            count = 0
            for document in self.operations:
                result = self.collection.replace_one({"tconst": document["tconst"], "observed_at": document["observed_at"]}, document, upsert=True)
                count += result.upserted_id is not None or result.modified_count > 0
            self.written += count
            self.operations.clear()
        return self.written


def search_private_imdb_records(database, query: str, limit: int = 25) -> list[dict]:
    query = query.strip()
    if len(query) < 2:
        return []
    pattern = re.compile(re.escape(query), re.IGNORECASE)
    collection = database["imdb_source_records"]
    cursor = collection.find({"$or": [
        {"tconst": pattern}, {"parent_tconst": pattern}, {"source_title": pattern},
        {"original_title": pattern}, {"alternate_titles.title": pattern},
    ]}).sort("observed_at", -1).limit(max(1, min(limit, 100)))
    newest_by_id: dict[str, dict] = {}
    for record in cursor:
        newest_by_id.setdefault(record["tconst"], record)
    for record in newest_by_id.values():
        record.pop("_id", None)
    return list(newest_by_id.values())


