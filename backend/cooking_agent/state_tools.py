"""
State mutations for the cooking agent — **business data**, not LangGraph topology.

Graph nodes call these helpers so recipe / step changes stay in State fields only.
"""

from __future__ import annotations

import logging
from typing import Any

from cooking_agent.recipe_catalog import match_recipe_title_from_text

logger = logging.getLogger(__name__)

_MAX_IMPROV_STEPS = 30

ADVANCE_HINTS = (
    "完成",
    "好了",
    "下一步",
    "做完",
    "搞定",
    "done",
    "next",
    "ok",
)


def tool_advance_step_from_keywords(state: dict[str, Any]) -> dict[str, object]:
    """Bump current_step_index when user says advance phrases (same turn, post recipe switch)."""
    text = (state.get("last_user_text") or "").lower()
    idx = int(state.get("current_step_index") or 0)
    steps = state.get("step_labels") or []
    if not steps:
        return {}
    if any(h in text for h in ADVANCE_HINTS):
        idx = min(idx + 1, len(steps) - 1)
        return {"current_step_index": idx}
    return {}


def tool_advance_step_explicit(state: dict[str, Any]) -> dict[str, object]:
    """Advance one step (for explicit tool calls / tests); no keyword gate."""
    idx = int(state.get("current_step_index") or 0)
    steps = state.get("step_labels") or []
    if not steps:
        return {}
    idx = min(idx + 1, len(steps) - 1)
    return {"current_step_index": idx}


def tool_switch_recipe_from_utterance(state: dict[str, Any]) -> dict[str, object]:
    """
    If utterance names another catalog recipe, replace recipe fields and reset step index.

    Returns empty dict if no switch. Caller may set ``recipe_switch_applied`` in trace only
    via graph wrapper.
    """
    text = (state.get("last_user_text") or "").strip()
    if not text:
        return {}
    title = match_recipe_title_from_text(text)
    if not title:
        return {}
    current = (state.get("recipe_title") or "").strip()
    if title == current:
        return {}

    from cooking_agent.recipe_catalog import load_catalog

    catalog = load_catalog()
    payload = catalog.get(title)
    if not payload:
        return {}

    out: dict[str, object] = {
        "recipe_title": payload["recipe_title"],
        "step_labels": list(payload["step_labels"]),
        "steps_detail": list(payload["steps_detail"]),
        "ingredients": list(payload["ingredients"]),
        "current_step_index": 0,
        # Clear stale hints from previous dish
        "pending_model_hint": "",
        "pending_hint_tag": "",
    }
    return out


def tool_switch_recipe_by_title(state: dict[str, Any], recipe_title: str) -> dict[str, object]:
    """
    Switch to a catalog recipe by **exact** ``recipe_title`` key (LLM tool calls).

    Returns empty dict if unknown title or same as current.
    """
    want = (recipe_title or "").strip()
    if not want:
        return {}
    current = (state.get("recipe_title") or "").strip()
    if want == current:
        return {}

    from cooking_agent.recipe_catalog import load_catalog

    catalog = load_catalog()
    payload = catalog.get(want)
    if not payload:
        return {}

    return {
        "recipe_title": payload["recipe_title"],
        "step_labels": list(payload["step_labels"]),
        "steps_detail": list(payload["steps_detail"]),
        "ingredients": list(payload["ingredients"]),
        "current_step_index": 0,
        "pending_model_hint": "",
        "pending_hint_tag": "",
    }


def tool_set_improvised_recipe(
    state: dict[str, Any],
    arguments: dict[str, Any] | None,
) -> dict[str, object]:
    """
    Apply a model-authored working recipe (not necessarily in the on-disk catalog).

    Validates via ``RecipePayload``; returns {} on invalid input or no change vs current.
    """
    from cooking_agent.recipe_schema import RecipePayload

    args = dict(arguments or {})
    title = str(args.get("recipe_title") or "").strip()
    if not title:
        return {}

    raw_ing = args.get("ingredients")
    if raw_ing is None:
        ingredients: list[str] = []
    elif isinstance(raw_ing, list):
        ingredients = [str(x).strip() for x in raw_ing if str(x).strip()]
    else:
        return {}

    step_labels = args.get("step_labels")
    steps_raw = args.get("steps")
    raw_payload: dict[str, Any] = {
        "recipe_title": title,
        "ingredients": ingredients,
    }
    if steps_raw is not None:
        if not isinstance(steps_raw, list) or not steps_raw:
            return {}
        if len(steps_raw) > _MAX_IMPROV_STEPS:
            return {}
        raw_payload["steps"] = steps_raw
    elif step_labels is not None:
        if not isinstance(step_labels, list) or not step_labels:
            return {}
        labels = [str(x).strip() for x in step_labels if str(x).strip()]
        if not labels:
            return {}
        if len(labels) > _MAX_IMPROV_STEPS:
            return {}
        raw_payload["step_labels"] = labels
    else:
        return {}

    try:
        payload = RecipePayload.model_validate(raw_payload)
    except Exception:
        logger.debug("set_improvised_recipe: RecipePayload validation failed", exc_info=True)
        return {}

    detail = payload.steps_detail()
    labels_out = [str(d["label"]) for d in detail]

    current_title = (state.get("recipe_title") or "").strip()
    current_labels = [str(x) for x in (state.get("step_labels") or [])]
    if current_title == payload.recipe_title.strip() and current_labels == labels_out:
        return {}

    return {
        "recipe_title": payload.recipe_title.strip(),
        "step_labels": labels_out,
        "steps_detail": detail,
        "ingredients": payload.normalized_ingredients(),
        "current_step_index": 0,
        "pending_model_hint": "",
        "pending_hint_tag": "",
    }
