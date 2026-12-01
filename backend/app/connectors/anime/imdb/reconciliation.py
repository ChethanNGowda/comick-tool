"""Conservative IMDb matching and proposal generation for known anime records."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from app.connectors.anime.imdb.datasets import IMDbEpisode

RECOGNIZED_ANIME_SOURCES = frozenset({"anilist", "mal", "anidb"})


def normalize_title(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold()
    return re.sub(r"[^\w]+", " ", value, flags=re.UNICODE).strip()


@dataclass(frozen=True)
class CatalogAnimeEpisode:
    catalog_episode_id: str
    catalog_series_id: str
    episode_title: str | None
    season_number: int | None
    episode_number: int | None
    runtime_minutes: int | None
    aliases: tuple[str, ...] = ()
    series_original_title: str | None = None
    series_aliases: tuple[str, ...] = ()
    series_external_ids: dict[str, str] = field(default_factory=dict)
    episode_external_ids: dict[str, str] = field(default_factory=dict)
    verified_anime_by: frozenset[str] = frozenset()
    manual_title_verified: bool = False
    manual_runtime_verified: bool = False


@dataclass(frozen=True)
class EpisodeMatch:
    imdb_tconst: str
    catalog_episode_id: str | None
    method: str | None
    confidence: float
    duplicate_catalog_ids: tuple[str, ...] = ()
    requires_review: bool = True


@dataclass(frozen=True)
class ReconciliationIssue:
    kind: str
    imdb_tconst: str
    catalog_episode_id: str | None
    imdb_value: Any = None
    catalog_value: Any = None
    provenance: dict = field(default_factory=dict)


def match_imdb_episode(source: IMDbEpisode, catalog: list[CatalogAnimeEpisode]) -> EpisodeMatch:
    eligible = [item for item in catalog if item.verified_anime_by.intersection(RECOGNIZED_ANIME_SOURCES)]
    exact_episode = [item for item in eligible if item.episode_external_ids.get("imdb") == source.tconst]
    if len(exact_episode) == 1:
        return EpisodeMatch(source.tconst, exact_episode[0].catalog_episode_id, "imdb_episode_id", 1.0)
    if len(exact_episode) > 1:
        return EpisodeMatch(source.tconst, None, "imdb_episode_id", 1.0,
                            tuple(item.catalog_episode_id for item in exact_episode))
    source_series_keys = {normalize_title(source.parent_title or ""), normalize_title(source.parent_original_title or ""),
                          *(normalize_title(str(alias.get("title", ""))) for alias in source.parent_alternate_titles)}
    source_series_keys.discard("")
    exact_series = [item for item in eligible if item.series_external_ids.get("imdb") == source.parent_tconst]
    alias_series = [item for item in eligible
                    if source_series_keys.intersection({normalize_title(item.series_original_title or ""),
                                                        *(normalize_title(alias) for alias in item.series_aliases)})]
    matched_series = exact_series or alias_series
    numbered = [item for item in matched_series if item.season_number == source.season_number
                and item.episode_number == source.episode_number and source.episode_number is not None]
    if len(numbered) == 1:
        method = "imdb_parent_and_number" if exact_series else "series_title_alias_and_number"
        return EpisodeMatch(source.tconst, numbered[0].catalog_episode_id, method, 0.99 if exact_series else 0.86)
    if len(numbered) > 1:
        method = "imdb_parent_and_number" if exact_series else "series_title_alias_and_number"
        return EpisodeMatch(source.tconst, None, method, 0.99 if exact_series else 0.86,
                            tuple(item.catalog_episode_id for item in numbered))
    title_keys = {normalize_title(source.source_title),
                  *(normalize_title(str(alias.get("title", ""))) for alias in source.alternate_titles)}
    alias_candidates = []
    for item in matched_series:
        item_keys = {normalize_title(item.episode_title or ""), *(normalize_title(alias) for alias in item.aliases)}
        same_number = item.season_number == source.season_number and item.episode_number == source.episode_number
        if same_number and title_keys.intersection(item_keys):
            alias_candidates.append(item)
    if len(alias_candidates) == 1:
        return EpisodeMatch(source.tconst, alias_candidates[0].catalog_episode_id, "episode_title_alias", 0.94)
    if len(alias_candidates) > 1:
        return EpisodeMatch(source.tconst, None, "episode_title_alias", 0.94,
                            tuple(item.catalog_episode_id for item in alias_candidates))
    return EpisodeMatch(source.tconst, None, None, 0.0)


def reconcile_episode(source: IMDbEpisode, match: EpisodeMatch, catalog: CatalogAnimeEpisode | None,
                      *, source_check_succeeded: bool, pagination_complete: bool) -> list[ReconciliationIssue]:
    if not source_check_succeeded or not pagination_complete:
        return [ReconciliationIssue("source_check_incomplete", source.tconst, None,
                                    provenance=source.provenance)]
    if match.duplicate_catalog_ids:
        return [ReconciliationIssue("duplicate_episode_match", source.tconst, None,
                                    match.duplicate_catalog_ids, None, source.provenance)]
    if catalog is None:
        return [ReconciliationIssue("missing_catalog_episode", source.tconst, None,
                                    source.source_title, None, source.provenance)]
    issues: list[ReconciliationIssue] = []
    if not catalog.episode_title:
        issues.append(ReconciliationIssue("missing_episode_title", source.tconst, catalog.catalog_episode_id,
                                          source.source_title, None, source.provenance))
    elif catalog.episode_title and normalize_title(catalog.episode_title) != normalize_title(source.source_title):
        alternate = any(normalize_title(str(alias.get("title", ""))) == normalize_title(catalog.episode_title)
                        for alias in source.alternate_titles)
        issues.append(ReconciliationIssue("alternate_title" if alternate else "different_episode_title",
                                          source.tconst, catalog.catalog_episode_id, source.source_title,
                                          catalog.episode_title, source.provenance))
    if (catalog.season_number, catalog.episode_number) != (source.season_number, source.episode_number):
        issues.append(ReconciliationIssue("different_season_numbering", source.tconst,
                                          catalog.catalog_episode_id,
                                          {"season": source.season_number, "episode": source.episode_number},
                                          {"season": catalog.season_number, "episode": catalog.episode_number},
                                          source.provenance))
    if source.source_runtime_minutes is None:
        issues.append(ReconciliationIssue("missing_imdb_runtime", source.tconst, catalog.catalog_episode_id,
                                          None, catalog.runtime_minutes, source.provenance))
    elif catalog.runtime_minutes is None:
        issues.append(ReconciliationIssue("missing_catalog_runtime", source.tconst, catalog.catalog_episode_id,
                                          source.source_runtime_minutes, None, source.provenance))
    elif source.source_runtime_minutes != catalog.runtime_minutes:
        issues.append(ReconciliationIssue("runtime_conflict", source.tconst, catalog.catalog_episode_id,
                                          source.source_runtime_minutes, catalog.runtime_minutes,
                                          source.provenance))
    return issues


def propose_missing_metadata(source: IMDbEpisode, catalog: CatalogAnimeEpisode) -> dict:
    """Create review proposals only; preserve verified owner-approved values."""
    proposals: dict[str, Any] = {}
    conflicts: dict[str, dict[str, Any]] = {}
    if not catalog.episode_title:
        if not catalog.manual_title_verified:
            proposals["episode_title"] = source.source_title
    elif normalize_title(catalog.episode_title) != normalize_title(source.source_title):
        conflicts["episode_title"] = {"catalog": catalog.episode_title, "imdb": source.source_title}
    if catalog.runtime_minutes is None and source.source_runtime_minutes is not None and not catalog.manual_runtime_verified:
        proposals["runtime_minutes"] = source.source_runtime_minutes
    elif catalog.runtime_minutes is not None and source.source_runtime_minutes not in (None, catalog.runtime_minutes):
        conflicts["runtime_minutes"] = {"catalog": catalog.runtime_minutes, "imdb": source.source_runtime_minutes}
    return {"proposed_values": proposals, "conflicts": conflicts, "approval_required": bool(proposals or conflicts),
            "provenance": source.provenance, "provider_values_preserved": True,
            "manual_verified_values_preserved": True}


def duplicate_imdb_episode_ids(sources: list[IMDbEpisode]) -> dict[str, list[str]]:
    grouped: dict[tuple[str, int | None, int | None], list[str]] = {}
    for source in sources:
        grouped.setdefault((source.parent_tconst, source.season_number, source.episode_number), []).append(source.tconst)
    return {"|".join(map(str, key)): ids for key, ids in grouped.items() if len(ids) > 1}


def missing_source_episodes(source_records: list[IMDbEpisode], catalog: list[CatalogAnimeEpisode],
                            *, source_check_succeeded: bool, pagination_complete: bool) -> list[str]:
    if not source_check_succeeded or not pagination_complete:
        return []
    imdb_ids = {source.tconst for source in source_records}
    return [episode.catalog_episode_id for episode in catalog
            if episode.verified_anime_by.intersection(RECOGNIZED_ANIME_SOURCES)
            and episode.episode_external_ids.get("imdb")
            and episode.episode_external_ids["imdb"] not in imdb_ids]
