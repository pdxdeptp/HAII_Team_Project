"""Graph log package includes optional LLM tool router fields."""

from __future__ import annotations

from cooking_agent.graph_trace import package_run_for_client


def test_package_run_includes_llm_delta_and_summary() -> None:
    initial = {"recipe_title": "A", "current_step_index": 0}
    merged = {"recipe_title": "B", "current_step_index": 0}
    row = package_run_for_client(
        user_text="换菜",
        trace=[],
        initial=initial,
        merged=merged,
        llm_tool_delta={"recipe_title": "B", "step_labels": ["x"]},
        tool_router_checked=True,
    )
    assert row.get("llm_tool_delta")
    assert row.get("tool_router_checked") is True
    assert any("Tool Router" in line for line in row["summary"])


def test_package_run_no_extra_line_when_router_off() -> None:
    row = package_run_for_client(
        user_text="hi",
        trace=[],
        initial={"recipe_title": "A"},
        merged={"recipe_title": "A"},
        tool_router_checked=False,
    )
    assert "llm_tool_delta" not in row
    assert not any("Tool Router" in line for line in row["summary"])
