"""Isolate developer `.env` and global recipe template between tests."""

from __future__ import annotations

import pytest

from cooking_agent import recipe_store


@pytest.fixture(autouse=True)
def _isolate_cooking_test_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Graph tests assume utterance switch + keyword advance unless they set native tools."""
    monkeypatch.delenv("COOKING_LIVE_NATIVE_TOOLS", raising=False)
    recipe_store.reset_to_builtin_demo()
