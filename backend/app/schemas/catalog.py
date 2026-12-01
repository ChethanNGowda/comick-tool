from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

ContentKind = Literal["manga", "manhwa", "manhua", "webtoon", "comic", "graphic_novel", "light_novel", "one_shot", "doujinshi", "anime", "movie", "ova", "ona", "special"]


class SourceID(BaseModel):
    provider: str = Field(min_length=1, max_length=80)
    external_id: str = Field(min_length=1, max_length=200)


class TitleAlias(BaseModel):
    title: str = Field(min_length=1, max_length=1000)
    language: str | None = Field(default=None, max_length=20)
    kind: str = "alternate"


class SeriesCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=1000)
    original_title: str | None = Field(default=None, max_length=1000)
    english_title: str | None = Field(default=None, max_length=1000)
    aliases: list[TitleAlias] = Field(default_factory=list, max_length=500)
    original_language: str | None = None
    content_kind: ContentKind
    genres: list[str] = Field(default_factory=list)
    description: str | None = None
    author: list[str] = Field(default_factory=list)
    artist: list[str] = Field(default_factory=list)
    publisher: str | None = None
    release_year: int | None = Field(default=None, ge=0, le=3000)
    status: str | None = None
    cover_image: str | None = None
    external_ids: list[SourceID] = Field(default_factory=list)
    source_links: list[str] = Field(default_factory=list)
    relationships: list[dict[str, str]] = Field(default_factory=list)
    provenance: dict[str, Any] = Field(default_factory=dict)
    verified_fields: list[str] = Field(default_factory=list)


class SeriesUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, min_length=1, max_length=1000)
    original_title: str | None = None
    english_title: str | None = None
    aliases: list[TitleAlias] | None = None
    original_language: str | None = None
    content_kind: ContentKind | None = None
    genres: list[str] | None = None
    description: str | None = None
    author: list[str] | None = None
    artist: list[str] | None = None
    publisher: str | None = None
    release_year: int | None = Field(default=None, ge=0, le=3000)
    status: str | None = None
    cover_image: str | None = None
    source_links: list[str] | None = None
    relationships: list[dict[str, str]] | None = None
    provenance: dict[str, Any] | None = None
    verified_fields: list[str] | None = None
    correct_verified_fields: list[str] = Field(default_factory=list)


class SeasonCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    series_id: str
    season_number: int = Field(ge=0)
    title: str | None = None
    aliases: list[TitleAlias] = Field(default_factory=list)
    year: int | None = Field(default=None, ge=0, le=3000)
    external_ids: list[SourceID] = Field(default_factory=list)
    provenance: dict[str, Any] = Field(default_factory=dict)


class SeasonUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    season_number: int | None = Field(default=None, ge=0)
    title: str | None = None
    aliases: list[TitleAlias] | None = None
    year: int | None = Field(default=None, ge=0, le=3000)
    provenance: dict[str, Any] | None = None
    correct_verified_fields: list[str] = Field(default_factory=list)


class ChapterCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    series_id: str
    number: str = Field(min_length=1, max_length=100)
    volume: str | None = None
    title: str | None = None
    aliases: list[TitleAlias] = Field(default_factory=list)
    page_count: int | None = Field(default=None, ge=0)
    estimated_reading_minutes: int | None = Field(default=None, ge=0)
    language: str | None = None
    publication_date: date | None = None
    chapter_type: str = "regular"
    external_ids: list[SourceID] = Field(default_factory=list)
    provenance: dict[str, Any] = Field(default_factory=dict)
    verified_fields: list[str] = Field(default_factory=list)


class ChapterUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    number: str | None = Field(default=None, min_length=1, max_length=100)
    volume: str | None = None
    title: str | None = None
    aliases: list[TitleAlias] | None = None
    page_count: int | None = Field(default=None, ge=0)
    estimated_reading_minutes: int | None = Field(default=None, ge=0)
    language: str | None = None
    publication_date: date | None = None
    chapter_type: str | None = None
    provenance: dict[str, Any] | None = None
    verified_fields: list[str] | None = None
    correct_verified_fields: list[str] = Field(default_factory=list)


class EpisodeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    series_id: str
    season_id: str | None = None
    season_number: int | None = Field(default=None, ge=0)
    episode_number: str = Field(min_length=1, max_length=100)
    absolute_number: str | None = None
    title: str | None = None
    original_title: str | None = None
    romaji_title: str | None = None
    english_title: str | None = None
    aliases: list[TitleAlias] = Field(default_factory=list)
    runtime_minutes: float | None = Field(default=None, ge=0)
    description: str | None = None
    thumbnail: str | None = None
    air_date: date | None = None
    episode_type: str = "regular"
    external_ids: list[SourceID] = Field(default_factory=list)
    provenance: dict[str, Any] = Field(default_factory=dict)
    verified_fields: list[str] = Field(default_factory=list)


class EpisodeUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    season_id: str | None = None
    season_number: int | None = Field(default=None, ge=0)
    episode_number: str | None = Field(default=None, min_length=1, max_length=100)
    absolute_number: str | None = None
    title: str | None = None
    original_title: str | None = None
    romaji_title: str | None = None
    english_title: str | None = None
    aliases: list[TitleAlias] | None = None
    runtime_minutes: float | None = Field(default=None, ge=0)
    description: str | None = None
    thumbnail: str | None = None
    air_date: date | None = None
    episode_type: str | None = None
    provenance: dict[str, Any] | None = None
    verified_fields: list[str] | None = None
    correct_verified_fields: list[str] = Field(default_factory=list)


class MetadataObservation(BaseModel):
    provider: str
    provider_record_id: str
    record_type: str
    record_id: str
    values: dict[str, Any]
    observed_at: str | None = None

