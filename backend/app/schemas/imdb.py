from pydantic import BaseModel, ConfigDict, Field


class CatalogEpisodePreview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    catalog_episode_id: str = Field(min_length=1, max_length=200)
    catalog_series_id: str = Field(min_length=1, max_length=200)
    episode_title: str | None = Field(default=None, max_length=1000)
    season_number: int | None = Field(default=None, ge=0)
    episode_number: int | None = Field(default=None, ge=0)
    runtime_minutes: int | None = Field(default=None, ge=0)
    aliases: list[str] = Field(default_factory=list, max_length=200)
    series_original_title: str | None = Field(default=None, max_length=1000)
    series_aliases: list[str] = Field(default_factory=list, max_length=500)
    series_external_ids: dict[str, str] = Field(default_factory=dict)
    episode_external_ids: dict[str, str] = Field(default_factory=dict)
    verified_anime_by: set[str] = Field(default_factory=set)
    manual_title_verified: bool = False
    manual_runtime_verified: bool = False
