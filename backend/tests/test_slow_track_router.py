"""Slow-path gating keywords (no LLM)."""

from __future__ import annotations

import pytest

from cooking_agent.slow_track_router import (
    keyword_needs_slow_track,
    keyword_needs_slow_track_partial,
    slow_path_gate_enabled,
)


def test_slow_gate_default_on() -> None:
    assert slow_path_gate_enabled() is True


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("我要做海鲜饭", True),
        ("换成番茄炒蛋吧", True),
        ("换菜", True),
        ("下一步", False),
        ("盐放多了", False),
        ("这一步炒多久", False),
    ],
)
def test_keyword_needs_slow_track(text: str, want: bool) -> None:
    assert keyword_needs_slow_track(text) is want


def test_partial_shorter_threshold() -> None:
    assert keyword_needs_slow_track_partial("换") is False
    assert keyword_needs_slow_track_partial("我要做") is False
    assert keyword_needs_slow_track_partial("我要做海") is True
