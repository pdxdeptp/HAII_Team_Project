"""
Thread-safe template for new voice sessions.

New WebRTC connections copy `new_session_state()` at handler `start_up`.
Changing the recipe via API affects subsequent sessions only (not in-flight calls).
"""

from __future__ import annotations

import copy
import json
import logging
import threading
from pathlib import Path
from typing import Any

from cooking_agent.recipe_schema import RecipePayload

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_BUILTIN_TITLE = "番茄炒蛋"
_BUILTIN_STEPS_DETAIL: list[dict[str, Any]] = [
    {"label": "打蛋", "duration_min": None, "notes": "加少许盐更易打散"},
    {"label": "切番茄", "duration_min": 3, "notes": None},
    {"label": "下锅炒", "duration_min": 5, "notes": "中火，蛋液稍定型再推"},
    {"label": "调味出锅", "duration_min": 1, "notes": None},
]
_BUILTIN_INGREDIENTS = ["鸡蛋", "番茄", "盐", "糖", "油"]

_title: str = _BUILTIN_TITLE
_steps_detail: list[dict[str, Any]] = copy.deepcopy(_BUILTIN_STEPS_DETAIL)
_ingredients: list[str] = list(_BUILTIN_INGREDIENTS)


def _labels_from_detail(detail: list[dict[str, Any]]) -> list[str]:
    return [str(x.get("label", "")).strip() for x in detail if str(x.get("label", "")).strip()]


def reset_to_builtin_demo() -> None:
    """Test helper: restore template to repo default."""
    global _title, _steps_detail, _ingredients
    with _lock:
        _title = _BUILTIN_TITLE
        _steps_detail = copy.deepcopy(_BUILTIN_STEPS_DETAIL)
        _ingredients = list(_BUILTIN_INGREDIENTS)


def new_session_state() -> dict[str, Any]:
    """Initial `CookingState` fields for a fresh Live session."""
    with _lock:
        labels = _labels_from_detail(_steps_detail)
        return {
            "recipe_title": _title,
            "step_labels": list(labels),
            "steps_detail": copy.deepcopy(_steps_detail),
            "ingredients": list(_ingredients),
            "current_step_index": 0,
            "last_user_text": "",
            "pending_model_hint": "",
            "pending_hint_tag": "",
        }


def get_recipe_template() -> dict[str, Any]:
    with _lock:
        return {
            "recipe_title": _title,
            "step_labels": _labels_from_detail(_steps_detail),
            "steps_detail": copy.deepcopy(_steps_detail),
            "ingredients": list(_ingredients),
        }


def set_recipe(payload: RecipePayload) -> None:
    global _title, _steps_detail, _ingredients

    detail = payload.steps_detail()
    ings = payload.normalized_ingredients()
    with _lock:
        _title = payload.recipe_title.strip()
        _steps_detail = detail
        _ingredients = ings
    logger.info(
        "Active recipe template set: %s (%d steps, %d ingredients)",
        _title,
        len(detail),
        len(ings),
    )


def load_json_file(path: Path) -> None:
    raw = path.expanduser().resolve().read_text(encoding="utf-8")
    data = json.loads(raw)
    set_recipe(RecipePayload.model_validate(data))
