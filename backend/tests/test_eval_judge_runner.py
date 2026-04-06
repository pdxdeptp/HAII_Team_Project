"""Gold runner structural exit code (no LLM judge)."""

from __future__ import annotations

from pathlib import Path

import pytest

from cooking_agent.eval_judge_runner import amain


@pytest.mark.asyncio
async def test_eval_runner_structural_all_pass() -> None:
    fx = Path(__file__).resolve().parent / "fixtures" / "cooking_eval_gold.json"
    code = await amain(["--fixture", str(fx)])
    assert code == 0
