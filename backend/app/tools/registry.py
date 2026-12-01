"""Load only shipped, validated tool descriptions; handlers remain allow-listed code."""

import json
from functools import lru_cache
from pathlib import Path

from app.tools.models import ToolDefinition

DEFINITION_ROOT = Path(__file__).with_name("definitions").resolve()


@lru_cache(maxsize=1)
def get_tool_definitions() -> dict[str, ToolDefinition]:
    definitions: dict[str, ToolDefinition] = {}
    for file_path in sorted(DEFINITION_ROOT.glob("*/tool.json")):
        resolved = file_path.resolve()
        if not resolved.is_relative_to(DEFINITION_ROOT):
            raise RuntimeError("Tool definition resolved outside the trusted registry")
        definition = ToolDefinition.model_validate_json(resolved.read_text(encoding="utf-8"))
        if definition.id in definitions:
            raise RuntimeError(f"Duplicate workflow tool ID: {definition.id}")
        definitions[definition.id] = definition
    if not definitions:
        raise RuntimeError("No trusted workflow tool definitions were found")
    return definitions


def get_tool(tool_id: str) -> ToolDefinition | None:
    return get_tool_definitions().get(tool_id)


def public_tool(definition: ToolDefinition, availability: dict) -> dict:
    return {**definition.model_dump(mode="json"), "availability": availability}
