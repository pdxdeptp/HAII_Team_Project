"""
LangGraph: **fixed cognitive topology** — recipe data lives in State only.

Nodes: resolve_recipe_intent (tool-style switch) → track_progress (keyword advance) →
classify_mishap → quick_tool_hints. Cooking steps are **not** graph nodes.

Gemini Live transcription feeds `last_user_text`; step changes push `[菜谱状态]`;
mishaps push `[纠错]`; timer / substitute stubs push `[步骤提示]`.
"""

from __future__ import annotations

from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from cooking_agent.intent_classifier import classify_mishap_intent
from cooking_agent.live_native_tools import live_native_tools_enabled
from cooking_agent.state_tools import (
    tool_advance_step_from_keywords,
    tool_switch_recipe_from_utterance,
)
from cooking_agent.tool_hints import quick_tool_hints as run_quick_tool_hints


class CookingState(TypedDict, total=False):
    recipe_title: str
    step_labels: list[str]
    steps_detail: list[dict[str, object]]
    ingredients: list[str]
    current_step_index: int
    last_user_text: str
    """One-shot remediation / tool text for Live (consumed by handler after send)."""
    pending_model_hint: str
    """'' | 'mishap' | 'tip' — how to prefix pending_model_hint for the model."""
    pending_hint_tag: str


def _resolve_recipe_intent(state: CookingState) -> dict[str, object]:
    """Apply ``tool_switch_recipe_from_utterance`` — State-only recipe change."""
    if live_native_tools_enabled():
        return {}
    delta = tool_switch_recipe_from_utterance(state)
    return delta


def _track_progress(state: CookingState) -> dict[str, object]:
    if live_native_tools_enabled():
        return {}
    return tool_advance_step_from_keywords(state)


async def _classify_mishap(state: CookingState) -> dict[str, object]:
    text = (state.get("last_user_text") or "").strip()
    if not text:
        return {"pending_model_hint": "", "pending_hint_tag": ""}
    hint = await classify_mishap_intent(text)
    if hint:
        return {"pending_model_hint": hint, "pending_hint_tag": "mishap"}
    return {"pending_model_hint": "", "pending_hint_tag": ""}


def _quick_tool_hints_node(state: CookingState) -> dict[str, object]:
    return run_quick_tool_hints(state)


def build_cooking_graph():
    g = StateGraph(CookingState)
    g.add_node("resolve_recipe_intent", _resolve_recipe_intent)
    g.add_node("track_progress", _track_progress)
    g.add_node("classify_mishap", _classify_mishap)
    g.add_node("quick_tool_hints", _quick_tool_hints_node)
    g.add_edge(START, "resolve_recipe_intent")
    g.add_edge("resolve_recipe_intent", "track_progress")
    g.add_edge("track_progress", "classify_mishap")
    g.add_edge("classify_mishap", "quick_tool_hints")
    g.add_edge("quick_tool_hints", END)
    return g.compile()


_compiled_cooking_graph = None


def get_compiled_cooking_graph():
    """Lazy singleton (safe for tests that patch `build_cooking_graph`)."""
    global _compiled_cooking_graph
    if _compiled_cooking_graph is None:
        _compiled_cooking_graph = build_cooking_graph()
    return _compiled_cooking_graph


def reset_compiled_graph_cache() -> None:
    global _compiled_cooking_graph
    _compiled_cooking_graph = None


def default_demo_state() -> CookingState:
    from cooking_agent import recipe_store

    return recipe_store.new_session_state()
