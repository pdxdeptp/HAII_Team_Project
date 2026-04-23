"""
Cooking agent tools — **schemas + apply** for LLM function calling.

Used by ``GET /api/cooking/tools``, optional ``generate_content`` tool router, and
optional **Gemini Live** native tools (``COOKING_LIVE_NATIVE_TOOLS=1``) via
``live_native_tools.live_tool_google_tools``.
"""

from __future__ import annotations

from typing import Any

from cooking_agent.state_tools import (
    tool_advance_step_explicit,
    tool_set_improvised_recipe,
    tool_switch_recipe_by_title,
    tool_switch_recipe_from_utterance,
)

# OpenAI-compatible function spec subset (name + description + parameters schema).
TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "switch_recipe_from_utterance",
        "description": (
            "当用户用自然语言说要换菜或新做一道菜时调用（如「我要做海鲜饭」「换成番茄炒蛋」）。"
            "命中菜谱目录则切换菜谱并将步骤重置为第 1 步。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "utterance": {
                    "type": "string",
                    "description": "用户原话或转写文本片段。",
                },
            },
            "required": ["utterance"],
        },
    },
    {
        "name": "switch_recipe_by_title",
        "description": (
            "Switch to a catalog recipe by **exact** `recipe_title` as listed in the system prompt "
            "Recipe catalog block (e.g. 海鲜饭, 番茄炒蛋). Wrong spelling or unofficial names return ok=false; "
            "prefer `switch_recipe_from_utterance` if the user spoke loosely."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "recipe_title": {
                    "type": "string",
                    "description": "目录中的精确菜名。",
                },
            },
            "required": ["recipe_title"],
        },
    },
    {
        "name": "set_improvised_recipe",
        "description": (
            "Replace the **session working recipe** when the user pivots mid-cook or wants a dish **not in** "
            "the server catalog (wrong ingredient, change of mind, use what's on hand). Supply a practical "
            "short plan you will coach. Call **before** detailed step guidance so state updates. "
            "Prefer `switch_recipe_from_utterance` / `switch_recipe_by_title` when the user names a **listed** catalog title."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "recipe_title": {
                    "type": "string",
                    "description": "Short name for the new plan (need not match any catalog entry).",
                },
                "ingredients": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "What the user has now (recommended).",
                },
                "step_labels": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Ordered actionable steps in the user's language (typically 4–12).",
                    "minItems": 1,
                    "maxItems": 30,
                },
                "steps": {
                    "type": "array",
                    "description": "Optional: richer steps with per-step notes or duration_min; use **instead of** step_labels.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "label": {"type": "string"},
                            "duration_min": {"type": "integer"},
                            "notes": {"type": "string"},
                        },
                        "required": ["label"],
                    },
                    "maxItems": 30,
                },
            },
            "required": ["recipe_title"],
        },
    },
    {
        "name": "advance_cooking_step",
        "description": (
            "在用户明确完成当前步骤、需要进入下一步时调用（不依赖关键词匹配）。"
            "不会超过最后一步。"
        ),
        "parameters": {"type": "object", "properties": {}},
    },
]


def tool_definitions_for_api() -> list[dict[str, Any]]:
    return list(TOOL_DEFINITIONS)


def apply_cooking_tool(
    name: str,
    arguments: dict[str, Any] | None,
    state: dict[str, Any],
) -> tuple[dict[str, object], str]:
    """
    Execute one tool against a **copy** of relevant fields; returns (state_delta, message).

    ``message`` is a short human-readable outcome for logging (not shown to the user).
    """
    args = dict(arguments or {})
    n = (name or "").strip()

    if n == "switch_recipe_from_utterance":
        u = str(args.get("utterance") or "").strip()
        if not u:
            return {}, "skip: empty utterance"
        merged = {**state, "last_user_text": u}
        delta = tool_switch_recipe_from_utterance(merged)
        if not delta:
            return {}, "no matching catalog recipe"
        return delta, f"switched via utterance → {delta.get('recipe_title', '')!r}"

    if n == "switch_recipe_by_title":
        t = str(args.get("recipe_title") or "").strip()
        if not t:
            return {}, "skip: empty recipe_title"
        delta = tool_switch_recipe_by_title(state, t)
        if not delta:
            return {}, f"unknown or same recipe: {t!r}"
        return delta, f"switched by title → {t!r}"

    if n == "advance_cooking_step":
        delta = tool_advance_step_explicit(state)
        if not delta:
            return {}, "no steps to advance"
        return delta, f"step index → {delta.get('current_step_index')}"

    if n == "set_improvised_recipe":
        delta = tool_set_improvised_recipe(state, args)
        if not delta:
            return {}, "improvised recipe unchanged or invalid args"
        return delta, f"improvised recipe → {delta.get('recipe_title', '')!r}"

    return {}, f"unknown tool: {n!r}"
