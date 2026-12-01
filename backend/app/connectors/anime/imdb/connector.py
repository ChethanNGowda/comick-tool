from pathlib import Path
from typing import Callable, Mapping

from app.connectors.anime.imdb.datasets import IMDbBulkDatasetImporter, IMDbEpisode, download_official_dataset
from app.connectors.anime.imdb.graphql import IMDbGraphQLConnector
from app.connectors.anime.imdb.licensing import bulk_mode_ready, get_imdb_status, graphql_mode_ready
from app.core.config import Settings


class IMDbConnector:
    """Opt-in connector facade enforcing the selected IMDb licence mode."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.status = get_imdb_status(settings)

    def download(self, name: str, destination: str | Path, temporary_root: str | Path | None = None) -> Path:
        ready, reason = bulk_mode_ready(self.settings)
        if not ready:
            raise PermissionError(reason or "IMDb bulk connector disabled")
        return download_official_dataset(name, destination, temporary_root=temporary_root)

    def import_bulk_files(self, files: Mapping[str, str | Path], sink: Callable[[IMDbEpisode], None],
                          temporary_root: str | Path | None = None, retain_staging: bool = False):
        ready, reason = bulk_mode_ready(self.settings)
        if not ready:
            raise PermissionError(reason or "IMDb bulk connector disabled")
        importer = IMDbBulkDatasetImporter(include_ratings=self.settings.imdb_include_ratings)
        return importer.import_files(files, sink, temporary_root=temporary_root, retain_staging=retain_staging)

    def graphql(self) -> IMDbGraphQLConnector:
        ready, reason = graphql_mode_ready(self.settings)
        if not ready:
            raise PermissionError(reason or "IMDb GraphQL connector disabled")
        return IMDbGraphQLConnector(self.settings)
