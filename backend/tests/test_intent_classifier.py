from __future__ import annotations

import pytest

from cooking_agent.intent_classifier import keyword_mishap_hint


def test_keyword_salt_mishap() -> None:
    h = keyword_mishap_hint("我把盐放多了")
    assert h
    assert "补救" in h


def test_keyword_not_question_salt_amount() -> None:
    assert keyword_mishap_hint("盐放多少合适") == ""


@pytest.mark.asyncio
async def test_classify_respects_env_off(monkeypatch) -> None:
    monkeypatch.setenv("COOKING_INTENT_USE_LLM", "0")
    from cooking_agent.intent_classifier import classify_mishap_intent

    h = await classify_mishap_intent("酱油倒多了")
    assert h
    assert "补救" in h
