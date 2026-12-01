import csv
import gzip
import io
import json
from dataclasses import replace

import pytest

from app.connectors.anime.imdb.connector import IMDbConnector
from app.connectors.anime.imdb.datasets import DATASET_FILES, IMDbBulkDatasetImporter, stream_tsv_gz
from app.connectors.anime.imdb.graphql import IMDbGraphQLConnector, title_by_id_query
from app.connectors.anime.imdb.licensing import IMDB_ATTRIBUTION, bulk_mode_ready, get_imdb_status, graphql_mode_ready
from app.connectors.anime.imdb.reconciliation import (
    CatalogAnimeEpisode,
    duplicate_imdb_episode_ids,
    match_imdb_episode,
    missing_source_episodes,
    propose_missing_metadata,
    reconcile_episode,
)
from app.connectors.anime.imdb.repository import IMDbSQLiteSink
from app.core.config import Settings


def make_settings(**overrides):
    values = {}
    values.update(overrides)
    return Settings(**values)


def write_gz(path, headers, rows):
    with gzip.open(path, "wt", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=headers, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return path


def fixture_files(folder):
    files = {}
    files["basics"] = write_gz(folder / DATASET_FILES["basics"],
        ["tconst", "titleType", "primaryTitle", "originalTitle", "isAdult", "startYear", "endYear", "runtimeMinutes", "genres"], [
            {"tconst":"tt100", "titleType":"tvEpisode", "primaryTitle":"Episode One", "originalTitle":"ã‚¨ãƒ”ã‚½ãƒ¼ãƒ‰ï¼‘", "isAdult":"0", "startYear":"2020", "endYear":"\\N", "runtimeMinutes":"24", "genres":"Animation,Drama"},
            {"tconst":"tt101", "titleType":"tvEpisode", "primaryTitle":"Unknown Runtime", "originalTitle":"Unknown Runtime", "isAdult":"0", "startYear":"\\N", "endYear":"\\N", "runtimeMinutes":"\\N", "genres":"\\N"},
            {"tconst":"tt900", "titleType":"tvSeries", "primaryTitle":"Anime Series Candidate", "originalTitle":"Anime Series Candidate", "isAdult":"0", "startYear":"2020", "endYear":"2021", "runtimeMinutes":"24", "genres":"Animation,Drama"},
        ])
    files["episodes"] = write_gz(folder / DATASET_FILES["episodes"],
        ["tconst", "parentTconst", "seasonNumber", "episodeNumber"], [
            {"tconst":"tt100", "parentTconst":"tt900", "seasonNumber":"1", "episodeNumber":"1"},
            {"tconst":"tt101", "parentTconst":"tt900", "seasonNumber":"1", "episodeNumber":"2"},
        ])
    files["akas"] = write_gz(folder / DATASET_FILES["akas"],
        ["titleId", "ordering", "title", "region", "language", "types", "attributes", "isOriginalTitle"], [
            {"titleId":"tt100", "ordering":"1", "title":"Episode One Japanese", "region":"JP", "language":"ja", "types":"imdbDisplay", "attributes":"\\N", "isOriginalTitle":"0"},
        ])
    files["ratings"] = write_gz(folder / DATASET_FILES["ratings"],
        ["tconst", "averageRating", "numVotes"], [{"tconst":"tt100", "averageRating":"8.1", "numVotes":"22"}])
    files["crew"] = write_gz(folder / DATASET_FILES["crew"],
        ["tconst", "directors", "writers"], [{"tconst":"tt100", "directors":"nm1", "writers":"nm2,nm3"}])
    files["principals"] = write_gz(folder / DATASET_FILES["principals"],
        ["tconst", "ordering", "nconst", "category", "job", "characters"], [
            {"tconst":"tt100", "ordering":"1", "nconst":"nm4", "category":"actor", "job":"\\N", "characters":"[Hero]"},
        ])
    return files


def test_gzip_tsv_is_streamed_and_nulls_are_available(tmp_path):
    path = write_gz(tmp_path / "sample.tsv.gz", ["tconst", "title"], [{"tconst":"tt100", "title":"\\N"}])
    rows = stream_tsv_gz(path)
    assert next(rows) == {"tconst": "tt100", "title": "\\N"}
    with pytest.raises(StopIteration):
        next(rows)


def test_bulk_import_joins_parent_episode_and_metadata(tmp_path):
    rows = []
    summary = IMDbBulkDatasetImporter(include_ratings=True, batch_size=100).import_files(fixture_files(tmp_path), rows.append)
    assert summary.rows == {"basics": 3, "episodes": 2, "akas": 1, "ratings": 1, "crew": 1, "principals": 1}
    assert summary.emitted_episodes == 2 and summary.emitted_series == 1 and summary.coverage_complete
    assert summary.field_coverage["ratings"] == "complete"
    series = next(row for row in rows if row.tconst == "tt900")
    assert series.title_type == "tvSeries" and series.anime_match_status == "unverified"
    assert series.end_year == 2021 and "Animation" in series.genres
    first = next(row for row in rows if row.tconst == "tt100")
    assert first.parent_tconst == "tt900"
    assert (first.season_number, first.episode_number) == (1, 1)
    assert first.source_runtime_minutes == 24
    assert first.alternate_titles[0]["title"] == "Episode One Japanese"
    assert first.rating == 8.1 and first.vote_count == 22
    assert first.directors == ("nm1",) and first.principals[0]["nconst"] == "nm4"
    assert first.provenance["provider_id"] == "tt100"
    assert first.field_provenance["episode_number"]["source_file"] == DATASET_FILES["episodes"]
    assert first.field_provenance["alternate_titles"]["source_file"] == DATASET_FILES["akas"]
    assert next(row for row in rows if row.tconst == "tt101").source_runtime_minutes is None


def test_sqlite_sink_preserves_timestamped_imdb_observations_separately(tmp_path):
    from app.database.sqlite import SQLiteDatabase
    rows = []
    IMDbBulkDatasetImporter().import_files(fixture_files(tmp_path), rows.append)
    db = SQLiteDatabase(":memory:")
    db.connect()
    sink = IMDbSQLiteSink(db, batch_size=100)
    sink(rows[0])
    assert sink.flush() == 1
    stored = db.imdb_source_records.find_one({"tconst": rows[0].tconst})
    assert stored["record_type"] == "episode"
    assert stored["source_title"] == rows[0].source_title
    assert stored["provenance"]["provider"] == "IMDb"
    assert db.imdb_source_records.count_documents({}) == 1
    db.close()


def test_loader_rejects_missing_required_file_and_columns(tmp_path):
    with pytest.raises(ValueError, match="required IMDb datasets"):
        IMDbBulkDatasetImporter().import_files({}, lambda row: None)
    bad = write_gz(tmp_path / "bad.gz", ["wrong"], [{"wrong": "x"}])
    with pytest.raises(ValueError, match="missing columns"):
        IMDbBulkDatasetImporter().import_files({"basics": bad, "episodes": bad, "akas": bad}, lambda row: None)


def test_optional_fields_have_separate_coverage_and_do_not_block_episode_checks(tmp_path):
    files = fixture_files(tmp_path)
    required_only = {name: files[name] for name in ("basics", "episodes", "akas")}
    summary = IMDbBulkDatasetImporter().import_files(required_only, lambda row: None)
    assert summary.coverage_complete is True
    assert summary.field_coverage["ratings"] == "disabled"
    assert summary.field_coverage["crew"] == "unavailable"
    with pytest.raises(ValueError, match="Ratings were enabled"):
        IMDbBulkDatasetImporter(include_ratings=True).import_files(required_only, lambda row: None)


def test_duplicate_imdb_episode_rows_are_reported_not_silently_overwritten(tmp_path):
    files = fixture_files(tmp_path)
    files["episodes"] = write_gz(tmp_path / "duplicate-episodes.tsv.gz",
        ["tconst", "parentTconst", "seasonNumber", "episodeNumber"], [
            {"tconst":"tt100", "parentTconst":"tt900", "seasonNumber":"1", "episodeNumber":"1"},
            {"tconst":"tt100", "parentTconst":"tt900", "seasonNumber":"2", "episodeNumber":"1"},
        ])
    output = []
    with pytest.raises(ValueError, match="Duplicate IMDb row key.*title.episode.tsv.gz"):
        IMDbBulkDatasetImporter().import_files(files, output.append)
    assert output == []


def test_bulk_licence_gate_defaults_off_and_enforces_personal_single_owner():
    settings = make_settings(imdb_bulk_enabled=True)
    assert not bulk_mode_ready(settings)[0]
    assert get_imdb_status(settings).status == "disabled"
    with pytest.raises(PermissionError):
        IMDbConnector(settings).import_bulk_files({}, lambda row: None)
    acknowledged = make_settings(imdb_bulk_enabled=True, imdb_bulk_individual_personal_use_confirmed=True)
    assert bulk_mode_ready(acknowledged) == (True, None)
    multi_user = make_settings(imdb_bulk_enabled=True, imdb_bulk_individual_personal_use_confirmed=True,
                               imdb_catalog_single_owner=False)
    assert not bulk_mode_ready(multi_user)[0]


def test_graphql_requires_subscription_licence_and_credentials():
    settings = make_settings(imdb_graphql_enabled=True)
    assert not graphql_mode_ready(settings)[0]
    with pytest.raises(PermissionError):
        IMDbGraphQLConnector(settings, client=object())
    authorized = make_settings(imdb_graphql_enabled=True, imdb_graphql_license_confirmed=True,
                               imdb_api_key="secret", imdb_data_set_id="ds", imdb_revision_id="rev", imdb_asset_id="asset")
    assert graphql_mode_ready(authorized) == (True, None)
    assert "title(id: \"tt123\")" in title_by_id_query("tt123")
    with pytest.raises(ValueError):
        title_by_id_query("123")


def test_graphql_request_uses_official_sdk_asset_and_parses_response():
    class FakeBody(io.BytesIO):
        pass
    class FakeClient:
        def send_api_asset(self, **kwargs):
            self.request = kwargs
            return {"Body": FakeBody(json.dumps({"data":{"title":{"titleText":{"text":"Series"}}}}).encode())}
    settings = make_settings(imdb_graphql_enabled=True, imdb_graphql_license_confirmed=True,
                             imdb_api_key="secret", imdb_data_set_id="ds", imdb_revision_id="rev", imdb_asset_id="asset")
    fake = FakeClient()
    connector = IMDbGraphQLConnector(settings, client=fake)
    assert connector.get_title_by_id("tt1")["titleText"]["text"] == "Series"
    assert fake.request["Path"] == "/v1" and fake.request["DataSetId"] == "ds"
    assert fake.request["RequestHeaders"]["x-api-key"] == "secret"


def test_id_anime_matching_alias_numbering_and_unclassified_protection(tmp_path):
    rows = []
    IMDbBulkDatasetImporter().import_files(fixture_files(tmp_path), rows.append)
    source = rows[0]
    not_anime = CatalogAnimeEpisode("ep1", "s1", "Episode One", 1, 1, 24,
                                    series_external_ids={"imdb":"tt900"})
    assert match_imdb_episode(source, [not_anime]).catalog_episode_id is None
    known_anime = CatalogAnimeEpisode("ep1", "s1", "Episode One Japanese", 1, 1, 24,
        aliases=("Episode One",), series_external_ids={"imdb":"tt900"},
        verified_anime_by=frozenset({"anilist"}))
    match = match_imdb_episode(source, [known_anime])
    assert match.catalog_episode_id == "ep1" and match.method == "imdb_parent_and_number"
    exact = CatalogAnimeEpisode("ep1", "s1", "Episode One", 1, 1, 24,
        episode_external_ids={"imdb":"tt100"}, verified_anime_by=frozenset({"mal"}))
    assert match_imdb_episode(source, [exact]).method == "imdb_episode_id"
    alias_record = replace(known_anime, episode_title="Episode One Japanese", aliases=())
    alias_match = match_imdb_episode(source, [alias_record])
    alias_issues = reconcile_episode(source, alias_match, alias_record, source_check_succeeded=True, pagination_complete=True)
    assert "alternate_title" in {issue.kind for issue in alias_issues}
    series_alias_record = CatalogAnimeEpisode("ep1", "s1", "Not the episode title", 1, 1, 24,
        series_original_title="Anime Series Candidate", verified_anime_by=frozenset({"anidb"}))
    assert match_imdb_episode(source, [series_alias_record]).method == "series_title_alias_and_number"
    duplicate_exact = replace(exact, catalog_episode_id="ep2")
    assert match_imdb_episode(source, [exact, duplicate_exact]).duplicate_catalog_ids == ("ep1", "ep2")


def test_reconciliation_conflicts_duplicates_missing_and_failed_source(tmp_path):
    rows = []
    IMDbBulkDatasetImporter().import_files(fixture_files(tmp_path), rows.append)
    source = rows[0]
    catalog = CatalogAnimeEpisode("ep1", "s1", "Different title", 2, 1, 23,
                                  episode_external_ids={"imdb":"tt100"}, verified_anime_by=frozenset({"anidb"}))
    match = match_imdb_episode(source, [catalog])
    issues = reconcile_episode(source, match, catalog, source_check_succeeded=True, pagination_complete=True)
    kinds = {issue.kind for issue in issues}
    assert {"different_episode_title", "different_season_numbering", "runtime_conflict"} <= kinds
    assert reconcile_episode(source, match, catalog, source_check_succeeded=False, pagination_complete=True)[0].kind == "source_check_incomplete"
    missing = CatalogAnimeEpisode("ep2", "s1", "Two", 1, 2, 24, episode_external_ids={"imdb":"tt999"}, verified_anime_by=frozenset({"mal"}))
    assert missing_source_episodes(rows, [missing], source_check_succeeded=False, pagination_complete=False) == []
    assert missing_source_episodes(rows, [missing], source_check_succeeded=True, pagination_complete=True) == ["ep2"]
    duplicate = replace(source, tconst="tt102")
    assert duplicate_imdb_episode_ids([source, duplicate])


def test_missing_title_and_runtime_are_review_proposals_not_overwrites(tmp_path):
    rows = []
    IMDbBulkDatasetImporter().import_files(fixture_files(tmp_path), rows.append)
    source = rows[0]
    catalog = CatalogAnimeEpisode("ep1", "s1", None, 1, 1, None,
                                  verified_anime_by=frozenset({"anilist"}))
    proposal = propose_missing_metadata(source, catalog)
    assert proposal["proposed_values"] == {"episode_title":"Episode One", "runtime_minutes":24}
    assert proposal["approval_required"] and proposal["manual_verified_values_preserved"]
    locked = replace(catalog, manual_title_verified=True, manual_runtime_verified=True)
    assert propose_missing_metadata(source, locked)["proposed_values"] == {}
    assert IMDB_ATTRIBUTION == "Information courtesy of\nIMDb\n(https://www.imdb.com).\nUsed with permission."
