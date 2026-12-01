from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


ToolHandler = Literal["comick_library_batch", "imdb_bulk_import", "scan_completeness"]


class ToolInputField(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    label: str = Field(min_length=1, max_length=100)
    type: Literal["text", "number", "select", "boolean", "catalog_series", "catalog_chapter", "guided"]
    required: bool = False
    help: str = Field(default="", max_length=500)
    options: list[dict[str, str]] = Field(default_factory=list, max_length=30)
    validation: dict[str, int | float | str | bool] = Field(default_factory=dict)


class ToolStep(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    title: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=500)


class ToolDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str = Field(pattern=r"^[a-z][a-z0-9_.-]{1,100}$")
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=1000)
    category: str = Field(min_length=1, max_length=80)
    visible: bool = True
    handler: ToolHandler
    required_permissions: list[str] = Field(default_factory=list, max_length=20)
    input_fields: list[ToolInputField] = Field(default_factory=list, max_length=50)
    workflow_steps: list[ToolStep] = Field(default_factory=list, max_length=20)
    preview_required: bool = True
    approval_required: bool = True
    progress_display: str = Field(min_length=1, max_length=200)
    result_format: str = Field(min_length=1, max_length=200)
    retry_behavior: str = Field(min_length=1, max_length=500)
    ui_route: str | None = Field(default=None, pattern=r"^/[a-zA-Z0-9_/-]*$")
