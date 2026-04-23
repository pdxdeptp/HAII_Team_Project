"""
Gemini **Live** native function calling: tools registered on ``live.connect``,
executed when the server sends ``tool_call``, replies via ``send_tool_response``.

Enable with ``COOKING_LIVE_NATIVE_TOOLS=1``. When on, the separate
``generate_content`` tool router and slow-track fillers are skipped on the Live
path; LangGraph also skips utterance-based recipe switch and keyword step advance
so the Live model does not race duplicate tool effects.
"""

from __future__ import annotations

import logging
import os
from typing import Any

from google.genai import types

from cooking_agent.cooking_tools import apply_cooking_tool
from cooking_agent.recipe_catalog import list_recipe_titles
from cooking_agent.tool_call_router import (
    cooking_function_declarations_for_live,
    router_allow_advance_tool,
)

logger = logging.getLogger(__name__)


def _step_line_for_snapshot(state: dict[str, Any], idx: int) -> str:
    details = state.get("steps_detail") or []
    if details and idx < len(details):
        d = details[idx]
        lab = str(d.get("label") or "").strip() or (state.get("step_labels") or [""])[idx]
        parts = [lab]
        dm = d.get("duration_min")
        if dm is not None:
            parts.append(f"参考约 {int(dm)} 分钟")
        note = (d.get("notes") or "").strip() if isinstance(d.get("notes"), str) else ""
        if note:
            parts.append(f"要点：{note}")
        return " — ".join(parts)
    steps = state.get("step_labels") or []
    return steps[idx] if idx < len(steps) else ""


def _env_bool(name: str, default: bool) -> bool:
    v = os.environ.get(name, "").strip().lower()
    if not v:
        return default
    return v in ("1", "true", "yes", "on")


def live_native_tools_enabled() -> bool:
    return _env_bool("COOKING_LIVE_NATIVE_TOOLS", False)


def live_tool_google_tools() -> list[types.Tool]:
    """Declarations bound to the Live session (same subset as the LLM tool router)."""
    decls = cooking_function_declarations_for_live(
        include_advance=router_allow_advance_tool()
    )
    return [types.Tool(function_declarations=decls)]


def state_snapshot_for_tool_response(state: dict[str, Any]) -> dict[str, Any]:
    """Structured context so the model can speak after tools without extra sync text."""
    title = (state.get("recipe_title") or "").strip()
    steps = state.get("step_labels") or []
    idx = max(0, int(state.get("current_step_index") or 0))
    if steps:
        idx = min(idx, len(steps) - 1)
    ings = state.get("ingredients") or []
    current_line = ""
    if steps and idx < len(steps):
        current_line = _step_line_for_snapshot(state, idx)
    return {
        "recipe_title": title,
        "step_index": idx,
        "step_count": len(steps),
        "current_step_label": steps[idx] if steps and idx < len(steps) else "",
        "current_step_detail": current_line,
        "ingredients": [str(x) for x in ings],
    }


def apply_tool_calls_sequential(
    state: dict[str, Any],
    calls: list[tuple[str, dict[str, Any], str | None]],
) -> tuple[dict[str, Any], list[types.FunctionResponse]]:
    """
    Apply each call in order; build FunctionResponses with matching ids (required on AI Studio).

    ``calls`` items are ``(name, args_dict, call_id)``.
    """
    work = dict(state)
    merged_delta: dict[str, Any] = {}
    responses: list[types.FunctionResponse] = []

    for name, args, call_id in calls:
        n = (name or "").strip()
        if not call_id:
            logger.warning(
                "Skipping Live tool %r: missing call id (required for send_tool_response)",
                n,
            )
            continue

        delta, log_msg = apply_cooking_tool(n, args, work)
        if delta:
            work.update(delta)
            merged_delta.update(delta)

        snap = state_snapshot_for_tool_response(work)
        payload: dict[str, Any] = {
            "ok": bool(delta),
            "backend_note": log_msg,
            "session": snap,
        }
        if not delta:
            payload["available_recipes"] = list_recipe_titles()
            payload["hint"] = (
                "Tool did not change state (catalog mismatch, invalid args, or no change). "
                "For a dish **not** in `available_recipes`, call `set_improvised_recipe` with "
                "recipe_title + step_labels (and optional ingredients). For a listed dish, use exact "
                "titles or `switch_recipe_from_utterance`. Do not claim the server has 'no cookbook'."
            )

        responses.append(
            types.FunctionResponse(
                id=call_id,
                name=n,
                response=payload,
            )
        )

    return merged_delta, responses
