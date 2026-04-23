"""Live native tool helpers (no WebSocket)."""

from __future__ import annotations

import pytest

from cooking_agent import recipe_store
from cooking_agent.live_native_tools import (
    apply_tool_calls_sequential,
    live_native_tools_enabled,
    live_tool_google_tools,
    state_snapshot_for_tool_response,
)


def test_live_native_tools_disabled_by_default() -> None:
    assert live_native_tools_enabled() is False


def test_live_tool_google_tools_nonempty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("COOKING_TOOL_ROUTER_ALLOW_ADVANCE", raising=False)
    tools = live_tool_google_tools()
    assert len(tools) == 1
    decls = tools[0].function_declarations or []
    names = {d.name for d in decls}
    assert "switch_recipe_by_title" in names
    assert "advance_cooking_step" not in names


def test_apply_tool_calls_builds_responses_with_id() -> None:
    state = recipe_store.new_session_state()
    calls = [
        (
            "switch_recipe_by_title",
            {"recipe_title": "海鲜饭"},
            "call-1",
        ),
    ]
    delta, responses = apply_tool_calls_sequential(state, calls)
    assert delta.get("recipe_title") == "海鲜饭"
    assert len(responses) == 1
    assert responses[0].id == "call-1"
    assert responses[0].name == "switch_recipe_by_title"
    sess = (responses[0].response or {}).get("session") or {}
    assert sess.get("recipe_title") == "海鲜饭"


def test_apply_tool_calls_skips_missing_id(caplog: pytest.LogCaptureFixture) -> None:
    import logging

    caplog.set_level(logging.WARNING)
    state = recipe_store.new_session_state()
    _, responses = apply_tool_calls_sequential(
        state,
        [("advance_cooking_step", {}, None)],
    )
    assert responses == []


def test_state_snapshot_shape() -> None:
    state = recipe_store.new_session_state()
    snap = state_snapshot_for_tool_response(state)
    assert "recipe_title" in snap
    assert "step_index" in snap
