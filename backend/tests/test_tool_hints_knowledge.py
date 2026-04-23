"""Graph tool_hints branch with COOKING_KNOWLEDGE_RAG."""

from __future__ import annotations

from pathlib import Path

import pytest

from cooking_agent.graph import build_cooking_graph, default_demo_state
from cooking_agent.knowledge_retrieval import clear_knowledge_cache_for_tests


@pytest.mark.asyncio
async def test_substitute_uses_knowledge_when_rag_on(monkeypatch) -> None:
    p = Path(__file__).resolve().parent.parent / "data" / "knowledge" / "kitchen_snippets.json"
    monkeypatch.setenv("COOKING_KNOWLEDGE_PATH", str(p))
    monkeypatch.setenv("COOKING_KNOWLEDGE_RAG", "1")
    clear_knowledge_cache_for_tests()
    g = build_cooking_graph()
    s = dict(default_demo_state())
    s["last_user_text"] = "没有罗勒叶用什么代替"
    out = await g.ainvoke(s)
    hint = (out.get("pending_model_hint") or "").strip()
    assert "知识库参考" in hint
    assert "九层塔" in hint or "罗勒" in hint
