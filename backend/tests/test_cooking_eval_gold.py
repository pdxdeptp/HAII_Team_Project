"""
Gold JSON regression cases for the cooking graph (offline, no API keys required).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cooking_agent.graph import build_cooking_graph, default_demo_state

_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "cooking_eval_gold.json"
_CASES: list[dict] = json.loads(_FIXTURE.read_text(encoding="utf-8"))


def _ids() -> list[str]:
    return [str(c.get("id", "?")) for c in _CASES]


@pytest.mark.parametrize("case", _CASES, ids=_ids())
@pytest.mark.asyncio
async def test_cooking_eval_gold(case: dict) -> None:
    g = build_cooking_graph()
    state = dict(default_demo_state())
    patch = case.get("patch") or {}
    if isinstance(patch, dict):
        state.update(patch)
    state["last_user_text"] = str(case.get("user_text") or "")
    out = await g.ainvoke(state)

    exp = case.get("expect")
    if isinstance(exp, dict):
        for k, v in exp.items():
            assert out.get(k) == v, f"{case.get('id')}: {k} expected {v!r} got {out.get(k)!r}"

    sub = case.get("expect_pending_substring")
    if sub:
        hint = (out.get("pending_model_hint") or "").strip()
        assert sub in hint, f"{case.get('id')}: expected {sub!r} in pending_model_hint"
