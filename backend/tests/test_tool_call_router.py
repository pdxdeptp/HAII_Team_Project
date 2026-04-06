"""Unit tests for tool_call_router (no live Gemini calls)."""

from __future__ import annotations

from cooking_agent.graph import default_demo_state
from cooking_agent.tool_call_router import (
    accumulate_tool_deltas_sequential,
    function_calls_from_response,
    tool_router_enabled,
)


def test_tool_router_enabled_override() -> None:
    assert tool_router_enabled(False) is False
    assert tool_router_enabled(True) is True


def test_accumulate_switch_by_title() -> None:
    s = dict(default_demo_state())
    delta = accumulate_tool_deltas_sequential(
        s,
        [("switch_recipe_by_title", {"recipe_title": "海鲜饭"})],
    )
    assert delta.get("recipe_title") == "海鲜饭"
    assert int(delta.get("current_step_index") or 0) == 0


def test_accumulate_chained_calls() -> None:
    s = dict(default_demo_state())
    delta = accumulate_tool_deltas_sequential(
        s,
        [
            ("switch_recipe_by_title", {"recipe_title": "海鲜饭"}),
            ("advance_cooking_step", {}),
        ],
    )
    assert delta.get("recipe_title") == "海鲜饭"
    assert int(delta.get("current_step_index") or 0) == 1


def test_function_calls_from_response_parsing() -> None:
    class _FC:
        name = "switch_recipe_by_title"
        args = {"recipe_title": "番茄炒蛋"}

    class _Part:
        function_call = _FC()

    class _Content:
        parts = [_Part()]

    class _Cand:
        content = _Content()

    class _Resp:
        candidates = [_Cand()]

    calls = function_calls_from_response(_Resp())
    assert calls == [("switch_recipe_by_title", {"recipe_title": "番茄炒蛋"})]
