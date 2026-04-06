"""Embedding retrieval helpers (no live Gemini calls)."""

from __future__ import annotations

from pathlib import Path

import pytest

from cooking_agent import knowledge_embed as kem
from cooking_agent.knowledge_retrieval import clear_knowledge_cache_for_tests, search_kitchen_knowledge


def test_cosine_similarity_orthogonal() -> None:
    assert kem.cosine_similarity([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)


def test_cosine_similarity_parallel() -> None:
    assert kem.cosine_similarity([1.0, 2.0], [2.0, 4.0]) == pytest.approx(1.0)


@pytest.fixture(autouse=True)
def _reset_embed_and_kb():
    kem.clear_embedding_index_for_tests()
    clear_knowledge_cache_for_tests()
    yield
    kem.clear_embedding_index_for_tests()
    clear_knowledge_cache_for_tests()


def test_search_falls_back_to_keyword_when_embed_on_but_no_key(monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setenv("COOKING_KNOWLEDGE_EMBED", "1")
    p = Path(__file__).resolve().parent.parent / "data" / "knowledge" / "kitchen_snippets.json"
    monkeypatch.setenv("COOKING_KNOWLEDGE_PATH", str(p))
    hits = search_kitchen_knowledge("没有番茄怎么办", top_k=1)
    assert hits
    assert isinstance(hits[0]["score"], int | float)
