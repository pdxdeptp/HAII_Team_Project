"""
Run gold JSON cases + print report; optional semantic judge (needs API key).

  cd backend && python -m cooking_agent.eval_judge_runner
  cd backend && python -m cooking_agent.eval_judge_runner --llm-judge
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from cooking_agent.eval_judge import judge_semantic_async
from cooking_agent.graph import build_cooking_graph, default_demo_state


def _check_structural(case: dict[str, Any], out: dict[str, Any]) -> bool:
    exp = case.get("expect")
    if isinstance(exp, dict):
        for k, v in exp.items():
            if out.get(k) != v:
                return False
    sub = case.get("expect_pending_substring")
    if sub:
        if str(sub) not in (out.get("pending_model_hint") or ""):
            return False
    return True


async def _run_case(
    case: dict[str, Any],
    *,
    llm_judge: bool,
) -> dict[str, Any]:
    g = build_cooking_graph()
    state = dict(default_demo_state())
    patch = case.get("patch") or {}
    if isinstance(patch, dict):
        state.update(patch)
    state["last_user_text"] = str(case.get("user_text") or "")
    out = await g.ainvoke(state)
    cid = str(case.get("id") or "?")
    structural = _check_structural(case, out)
    row: dict[str, Any] = {
        "id": cid,
        "structural_ok": structural,
        "llm_pass": None,
        "llm_rationale": None,
    }
    crit = (case.get("judge_criteria_zh") or "").strip()
    if llm_judge and crit:
        j = await judge_semantic_async(
            case_id=cid,
            user_text=str(case.get("user_text") or ""),
            state_after=out,
            criteria_zh=crit,
        )
        row["llm_pass"] = j.get("pass")
        row["llm_rationale"] = j.get("rationale_zh")
    return row


async def amain(argv: list[str] | None) -> int:
    p = argparse.ArgumentParser(description="Cooking graph gold eval runner")
    p.add_argument(
        "--fixture",
        type=Path,
        default=Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "cooking_eval_gold.json",
        help="Path to gold JSON cases",
    )
    p.add_argument(
        "--llm-judge",
        action="store_true",
        help="Run LLM judge when judge_criteria_zh is set on a case",
    )
    args = p.parse_args(argv)

    data = json.loads(args.fixture.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        print("Fixture must be a JSON array", file=sys.stderr)
        return 2

    rows: list[dict[str, Any]] = []
    for case in data:
        if not isinstance(case, dict):
            continue
        rows.append(await _run_case(case, llm_judge=args.llm_judge))

    ok = sum(1 for r in rows if r["structural_ok"])
    print(f"Structural: {ok}/{len(rows)} passed")
    for r in rows:
        line = f"  {r['id']}: structural={'OK' if r['structural_ok'] else 'FAIL'}"
        if r.get("llm_pass") is not None:
            line += f" llm_judge={'OK' if r['llm_pass'] else 'FAIL'}"
            if r.get("llm_rationale"):
                line += f" — {r['llm_rationale']}"
        print(line)

    return 0 if ok == len(rows) else 1


def main() -> None:
    raise SystemExit(asyncio.run(amain(sys.argv[1:])))


if __name__ == "__main__":
    main()
