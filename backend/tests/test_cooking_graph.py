"""LangGraph cooking stub (Phase 2 scaffold)."""

from __future__ import annotations

import pytest

from cooking_agent.graph import build_cooking_graph, default_demo_state
from cooking_agent.graph_trace import astream_merge_state


@pytest.mark.asyncio
async def test_live_native_tools_skips_keyword_advance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("COOKING_LIVE_NATIVE_TOOLS", "1")
    g = build_cooking_graph()
    s = dict(default_demo_state())
    s["last_user_text"] = "这一步完成了"
    s["current_step_index"] = 0
    out = await g.ainvoke(s)
    assert out["current_step_index"] == 0


@pytest.mark.asyncio
async def test_live_native_tools_skips_utterance_recipe_switch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("COOKING_LIVE_NATIVE_TOOLS", "1")
    g = build_cooking_graph()
    s = dict(default_demo_state())
    s["last_user_text"] = "我要做海鲜饭"
    out = await g.ainvoke(s)
    assert out["recipe_title"] == "番茄炒蛋"


@pytest.mark.asyncio
async def test_track_progress_advances_on_hint() -> None:
    g = build_cooking_graph()
    s = dict(default_demo_state())
    s["last_user_text"] = "这一步完成了"
    s["current_step_index"] = 0
    out = await g.ainvoke(s)
    assert out["current_step_index"] == 1


@pytest.mark.asyncio
async def test_track_progress_caps_at_last_step() -> None:
    g = build_cooking_graph()
    s = dict(default_demo_state())
    s["current_step_index"] = 3
    s["last_user_text"] = "下一步"
    out = await g.ainvoke(s)
    assert out["current_step_index"] == 3


@pytest.mark.asyncio
async def test_no_advance_without_hint() -> None:
    g = build_cooking_graph()
    s = dict(default_demo_state())
    s["current_step_index"] = 1
    s["last_user_text"] = "盐放多少"
    out = await g.ainvoke(s)
    assert out["current_step_index"] == 1
    assert not (out.get("pending_model_hint") or "").strip()


@pytest.mark.asyncio
async def test_mishap_hint_on_over_salt() -> None:
    g = build_cooking_graph()
    s = dict(default_demo_state())
    s["last_user_text"] = "糟糕我把盐放多了"
    out = await g.ainvoke(s)
    hint = (out.get("pending_model_hint") or "").strip()
    assert hint
    assert "补救" in hint


@pytest.mark.asyncio
async def test_mishap_clears_when_chat() -> None:
    g = build_cooking_graph()
    s = dict(default_demo_state())
    s["pending_model_hint"] = "old"
    s["last_user_text"] = "现在火候怎么样"
    out = await g.ainvoke(s)
    assert (out.get("pending_model_hint") or "") == ""


@pytest.mark.asyncio
async def test_tool_hint_timer_uses_step_duration() -> None:
    g = build_cooking_graph()
    s = dict(default_demo_state())
    s["current_step_index"] = 1
    s["last_user_text"] = "这一步要炒多久"
    out = await g.ainvoke(s)
    hint = (out.get("pending_model_hint") or "").strip()
    assert "3" in hint or "分钟" in hint
    assert out.get("pending_hint_tag") == "tip"


@pytest.mark.asyncio
async def test_astream_merge_matches_ainvoke() -> None:
    g = build_cooking_graph()
    s = dict(default_demo_state())
    s["last_user_text"] = "下一步"
    s["current_step_index"] = 0
    out_invoke = await g.ainvoke(s)
    merged, trace = await astream_merge_state(g, s)
    assert merged == out_invoke
    assert len(trace) == 4


@pytest.mark.asyncio
async def test_switch_recipe_from_catalog_utterance() -> None:
    g = build_cooking_graph()
    s = dict(default_demo_state())
    assert (s.get("recipe_title") or "").strip() == "番茄炒蛋"
    s["last_user_text"] = "我要做海鲜饭"
    out = await g.ainvoke(s)
    assert out.get("recipe_title") == "海鲜饭"
    assert int(out.get("current_step_index") or 0) == 0
    assert out.get("step_labels") and out["step_labels"][0] == "备料与海鲜焯水"


@pytest.mark.asyncio
async def test_tool_substitute_stub() -> None:
    g = build_cooking_graph()
    s = dict(default_demo_state())
    s["last_user_text"] = "没有番茄怎么办"
    out = await g.ainvoke(s)
    assert (out.get("pending_model_hint") or "").strip()
    assert out.get("pending_hint_tag") == "tip"
