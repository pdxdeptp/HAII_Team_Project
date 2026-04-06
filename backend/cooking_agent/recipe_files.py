"""
CRUD for recipe JSON files under the catalog directory (user-managed library on disk).

v2 files store ``{ "version": 2, "zh": RecipePayload, "en": RecipePayload }``.
Legacy single-recipe JSON is read as both zh and en until rewritten.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from cooking_agent.recipe_bilingual import bilingual_file_dict, parse_library_file_dict
from cooking_agent.recipe_catalog import load_catalog, recipes_directory
from cooking_agent.recipe_schema import RecipePayload
from cooking_agent.recipe_translate import translate_recipe_payload

logger = logging.getLogger(__name__)

# Single-segment .json name; allows letters (Unicode), digits, dot, underscore, hyphen, space.
_SAFE_NAME = re.compile(r"^[\w.\- ]+\.json$", re.UNICODE)


def assert_safe_filename(name: str) -> str:
    raw = (name or "").strip()
    if not raw.endswith(".json"):
        raw = f"{raw}.json"
    base = Path(raw).name
    if base != raw or ".." in raw or "/" in raw or "\\" in raw:
        raise HTTPException(status_code=400, detail="invalid filename")
    if not _SAFE_NAME.match(base):
        raise HTTPException(
            status_code=400,
            detail="filename must be like my_dish.json (no path segments)",
        )
    return base


def norm_locale(locale: str | None) -> str:
    loc = (locale or "zh").strip().lower()
    return loc if loc in ("zh", "en") else "zh"


def list_library_items(locale: str | None = None) -> list[dict[str, Any]]:
    loc = norm_locale(locale)
    root = recipes_directory()
    out: list[dict[str, Any]] = []
    if not root.is_dir():
        return out
    for path in sorted(root.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            sides, _ = parse_library_file_dict(data)
            payload = sides[loc]
            detail = payload.steps_detail()
            out.append(
                {
                    "filename": path.name,
                    "recipe_title": payload.recipe_title.strip(),
                    "step_count": len(detail),
                    "ingredient_count": len(payload.normalized_ingredients()),
                }
            )
        except Exception:
            logger.warning("Skip unreadable recipe file %s", path, exc_info=True)
    return out


def read_library_file(filename: str, locale: str | None = None) -> dict[str, Any]:
    fn = assert_safe_filename(filename)
    loc = norm_locale(locale)
    path = recipes_directory() / fn
    if not path.is_file():
        raise HTTPException(status_code=404, detail="file not found")
    data = json.loads(path.read_text(encoding="utf-8"))
    sides, _ = parse_library_file_dict(data)
    return sides[loc].model_dump(mode="json")


async def merge_write_library_recipe(
    filename: str,
    payload: RecipePayload,
    locale: str | None,
    *,
    overwrite: bool,
) -> Path:
    """
    Write one locale slice and refresh the other via translation, always as v2 bilingual file.
    """
    loc = norm_locale(locale)
    other = "en" if loc == "zh" else "zh"
    fn = assert_safe_filename(filename)
    root = recipes_directory()
    root.mkdir(parents=True, exist_ok=True)
    path = root / fn
    if path.exists() and not overwrite:
        raise HTTPException(status_code=409, detail="file already exists")

    prev_other: RecipePayload | None = None
    if path.is_file():
        try:
            raw_prev = json.loads(path.read_text(encoding="utf-8"))
            sides_prev, _ = parse_library_file_dict(raw_prev)
            prev_other = sides_prev[other]
        except Exception:
            logger.warning("Could not read previous library file for merge: %s", path)

    sides: dict[str, RecipePayload]
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            sides, _ = parse_library_file_dict(raw)
        except Exception:
            sides = {loc: payload, other: payload}
    else:
        sides = {loc: payload, other: payload}

    sides[loc] = payload
    try:
        sides[other] = await translate_recipe_payload(
            payload,
            source_locale=loc,
            target_locale=other,
        )
    except Exception:
        logger.exception("recipe translate %s → %s failed; using fallback", loc, other)
        if prev_other is not None:
            sides[other] = prev_other
        else:
            sides[other] = payload

    body = bilingual_file_dict(sides["zh"], sides["en"])
    path.write_text(json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8")
    load_catalog(force=True)
    logger.info("Wrote bilingual recipe library file %s", path)
    return path


def delete_library_file(filename: str) -> None:
    fn = assert_safe_filename(filename)
    path = recipes_directory() / fn
    if not path.is_file():
        raise HTTPException(status_code=404, detail="file not found")
    path.unlink()
    load_catalog(force=True)
    logger.info("Deleted recipe library file %s", path)


def suggest_new_filename(title: str) -> str:
    """Human-readable base name from title; ensures uniqueness."""
    t = (title or "").strip() or "recipe"
    safe = "".join(c if c.isalnum() or c in (" ", "-", "_", ".") else "_" for c in t)
    safe = safe.strip("._ ")[:80] or "recipe"
    base = f"{safe}.json"
    root = recipes_directory()
    if not (root / base).exists():
        return base
    stem = Path(base).stem
    for i in range(2, 1000):
        cand = f"{stem}_{i}.json"
        if not (root / cand).exists():
            return cand
    raise HTTPException(status_code=500, detail="could not allocate filename")
