"""
Load multiple recipe JSON files from disk into a title-indexed catalog.

Session state fields come from validated RecipePayload (same shape as API / single template).
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from pathlib import Path

from cooking_agent.recipe_bilingual import parse_library_file_dict
from cooking_agent.recipe_schema import RecipePayload

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_catalog_by_title: dict[str, dict[str, object]] = {}
_loaded_dir: str | None = None


def _recipes_dir() -> Path:
    raw = os.environ.get("COOKING_RECIPES_DIR", "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    return Path(__file__).resolve().parent.parent / "recipes"


def recipes_directory() -> Path:
    """Resolved directory for ``*.json`` catalog files (same as ``COOKING_RECIPES_DIR``)."""
    return _recipes_dir()


def _state_from_payload(payload: RecipePayload) -> dict[str, object]:
    detail = payload.steps_detail()
    labels = [str(x.get("label", "")).strip() for x in detail if str(x.get("label", "")).strip()]
    return {
        "recipe_title": payload.recipe_title.strip(),
        "step_labels": labels,
        "steps_detail": detail,
        "ingredients": payload.normalized_ingredients(),
    }


def load_catalog(*, force: bool = False) -> dict[str, dict[str, object]]:
    """title (exact) -> session-shaped dict (no last_user_text / pending_*)."""
    global _catalog_by_title, _loaded_dir
    d = str(_recipes_dir())
    with _lock:
        if not force and _loaded_dir == d and _catalog_by_title:
            return dict(_catalog_by_title)
        idx: dict[str, dict[str, object]] = {}
        root = Path(d)
        if root.is_dir():
            for path in sorted(root.glob("*.json")):
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    sides, _ = parse_library_file_dict(data)
                    for _loc in ("zh", "en"):
                        payload = sides[_loc]
                        t = payload.recipe_title.strip()
                        if t:
                            idx[t] = _state_from_payload(payload)
                except Exception:
                    logger.exception("Skip invalid recipe file %s", path)
        _catalog_by_title = idx
        _loaded_dir = d
        logger.debug("Recipe catalog: %d entries from %s", len(idx), root)
        return dict(_catalog_by_title)


def list_recipe_titles() -> list[str]:
    return sorted(load_catalog().keys())


def list_recipe_catalog_ui_items(locale: str) -> list[dict[str, str]]:
    """One row per file: filename + localized title (for web picker)."""
    loc = (locale or "zh").strip().lower()
    if loc not in ("zh", "en"):
        loc = "zh"
    root = _recipes_dir()
    out: list[dict[str, str]] = []
    if not root.is_dir():
        return out
    for path in sorted(root.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            sides, _ = parse_library_file_dict(data)
            p = sides[loc]
            t = p.recipe_title.strip()
            if t:
                out.append({"filename": path.name, "recipe_title": t})
        except Exception:
            logger.exception("Skip invalid recipe file %s", path)
    return out


def catalog_recipe_as_payload_dict(title: str) -> dict[str, object] | None:
    """
    One catalog dish as a dict suitable for ``RecipePayload`` / ``PUT /api/cooking/recipe``
    (recipe_title, ingredients, steps with label/duration_min/notes).
    """
    t = (title or "").strip()
    if not t:
        return None
    catalog = load_catalog()
    entry = catalog.get(t)
    if not entry:
        return None
    steps_detail = entry.get("steps_detail") or []
    steps: list[dict[str, object]] = []
    for d in steps_detail:
        if not isinstance(d, dict):
            continue
        lab = str(d.get("label") or "").strip()
        if not lab:
            continue
        raw_note = d.get("notes")
        note_out: str | None
        if raw_note is None or raw_note == "":
            note_out = None
        else:
            note_out = str(raw_note).strip() or None
        steps.append(
            {
                "label": lab,
                "duration_min": d.get("duration_min"),
                "notes": note_out,
            }
        )
    if not steps:
        return None
    return {
        "recipe_title": str(entry.get("recipe_title") or t).strip(),
        "ingredients": list(entry.get("ingredients") or []),
        "steps": steps,
    }


def match_recipe_title_from_text(text: str) -> str | None:
    """
    Return catalog recipe_title if user utterance names a known dish.

    Uses light patterns (我要做/改做/换成…) + substring match against catalog titles.
    """
    raw = (text or "").strip()
    if len(raw) < 2:
        return None
    catalog = load_catalog()
    if not catalog:
        return None

    candidates: list[str] = []
    for pat in (
        r"我要(?:做|吃|煮|弄)?\s*[「『\"']?(.{2,32}?)[」』\"']?(?:[，。！？\s]|$)",
        r"改(?:做|成)\s*[「『\"']?(.{2,32}?)[」』\"']?(?:[，。！？\s]|$)",
        r"换成\s*[「『\"']?(.{2,32}?)[」』\"']?(?:[，。！？\s]|$)",
        r"想做\s*[「『\"']?(.{2,32}?)[」』\"']?(?:[，。！？\s]|$)",
        r"换(?:个|一道)?菜\s*[，,]?\s*[「『\"']?(.{2,32}?)[」』\"']?(?:[，。！？\s]|$)",
    ):
        m = re.search(pat, raw)
        if m:
            chunk = re.sub(r"[，。！？\s]+$", "", m.group(1).strip())
            if len(chunk) >= 2:
                candidates.append(chunk)

    norm = raw.replace(" ", "")
    for title in sorted(catalog.keys(), key=len, reverse=True):
        if title in norm or title in raw:
            return title

    for chunk in candidates:
        c = chunk.strip()
        for title in sorted(catalog.keys(), key=len, reverse=True):
            if title in c or c in title:
                return title
            if len(c) >= 3 and (c in norm or c in raw):
                if c in title or title.startswith(c):
                    return title
    return None


def clear_catalog_cache_for_tests() -> None:
    global _catalog_by_title, _loaded_dir
    with _lock:
        _catalog_by_title = {}
        _loaded_dir = None
