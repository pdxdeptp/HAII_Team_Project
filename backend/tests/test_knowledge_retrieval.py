"""Kitchen snippet retrieval (RAG v0)."""

from __future__ import annotations

from pathlib import Path

import pytest

from cooking_agent import knowledge_retrieval as kr


@pytest.fixture(autouse=True)
def _clear_kb_cache():
    kr.clear_knowledge_cache_for_tests()
    yield
    kr.clear_knowledge_cache_for_tests()


def test_search_finds_tomato(monkeypatch) -> None:
    p = Path(__file__).resolve().parent.parent / "data" / "knowledge" / "kitchen_snippets.json"
    monkeypatch.setenv("COOKING_KNOWLEDGE_PATH", str(p))
    hits = kr.search_kitchen_knowledge("没有番茄怎么办", top_k=1)
    assert hits
    assert "罐头" in hits[0]["body"] or "番茄" in hits[0]["body"]


def test_best_hint_respects_env_off(monkeypatch) -> None:
    monkeypatch.delenv("COOKING_KNOWLEDGE_RAG", raising=False)
    assert kr.best_substitute_hint_from_knowledge("没有番茄") is None


def test_best_hint_when_rag_on(monkeypatch) -> None:
    p = Path(__file__).resolve().parent.parent / "data" / "knowledge" / "kitchen_snippets.json"
    monkeypatch.setenv("COOKING_KNOWLEDGE_PATH", str(p))
    monkeypatch.setenv("COOKING_KNOWLEDGE_RAG", "1")
    h = kr.best_substitute_hint_from_knowledge("没有牛奶可以代替吗")
    assert h
    assert "豆浆" in h or "燕麦" in h
