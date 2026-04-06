"""On-disk recipe library format: bilingual zh/en under ``version: 2``."""

from __future__ import annotations

from typing import Literal

from cooking_agent.recipe_schema import RecipePayload

Locale = Literal["zh", "en"]
FILE_VERSION = 2


def parse_library_file_dict(data: dict) -> tuple[dict[str, RecipePayload], bool]:
    """
    Parse JSON object from a library ``*.json`` file.

    Returns ``(sides, was_legacy)`` where ``sides`` maps ``zh`` / ``en`` to payloads.
    Legacy single-``RecipePayload`` files are duplicated to both locales.
    """
    if (
        int(data.get("version") or 0) == FILE_VERSION
        and isinstance(data.get("zh"), dict)
        and isinstance(data.get("en"), dict)
    ):
        zh = RecipePayload.model_validate(data["zh"])
        en = RecipePayload.model_validate(data["en"])
        return {"zh": zh, "en": en}, False
    legacy = RecipePayload.model_validate(data)
    return {"zh": legacy, "en": legacy}, True


def bilingual_file_dict(zh: RecipePayload, en: RecipePayload) -> dict:
    return {
        "version": FILE_VERSION,
        "zh": zh.model_dump(mode="json", exclude_none=True),
        "en": en.model_dump(mode="json", exclude_none=True),
    }
