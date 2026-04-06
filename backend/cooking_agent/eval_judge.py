"""
Optional **LLM-as-judge** for cooking graph regression (offline / CI opt-in).

Uses Gemini ``generate_content`` with JSON output. Does **not** run unless
called from ``eval_judge_runner`` or tests with a key present.
"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

from google import genai
from google.genai import types

logger = logging.getLogger(__name__)

DEFAULT_JUDGE_MODEL = "gemini-2.5-flash"
_JSON_FENCE = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", re.I)


def _parse_json_object(raw: str) -> dict[str, Any]:
    raw = (raw or "").strip()
    m = _JSON_FENCE.search(raw)
    if m:
        raw = m.group(1).strip()
    return json.loads(raw)


async def judge_semantic_async(
    *,
    case_id: str,
    user_text: str,
    state_after: dict[str, Any],
    criteria_zh: str,
) -> dict[str, Any]:
    """
    Ask a model whether ``state_after`` satisfies ``criteria_zh`` given ``user_text``.

    Returns ``{"pass": bool, "confidence": float, "rationale_zh": str}`` (best effort).
    """
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        return {
            "pass": False,
            "confidence": 0.0,
            "rationale_zh": "无 API key，跳过裁判",
        }

    model = os.environ.get("COOKING_EVAL_JUDGE_MODEL", DEFAULT_JUDGE_MODEL).strip()
    summary = {
        "recipe_title": state_after.get("recipe_title"),
        "current_step_index": state_after.get("current_step_index"),
        "pending_model_hint": (state_after.get("pending_model_hint") or "")[:200],
    }
    sys = (
        "你是烹饪语音助手自动化测试裁判。根据用户话与系统最终状态判断是否满足「验收标准」。\n"
        "只输出 JSON：{\"pass\": true/false, \"confidence\": 0~1 小数, \"rationale_zh\": \"一句中文理由\"}。\n"
        "状态里的 pending_model_hint 可能含给模型的提示，可作为辅助依据。"
    )
    payload = (
        f"用例 id：{case_id}\n"
        f"用户说：{user_text}\n"
        f"验收标准：{criteria_zh}\n"
        f"最终状态摘要：{json.dumps(summary, ensure_ascii=False)}\n"
    )
    try:
        client = genai.Client(api_key=api_key)
        resp = await client.aio.models.generate_content(
            model=model,
            contents=payload,
            config=types.GenerateContentConfig(
                system_instruction=sys,
                response_mime_type="application/json",
                temperature=0.1,
                max_output_tokens=256,
            ),
        )
        data = _parse_json_object((resp.text or "").strip())
        return {
            "pass": bool(data.get("pass")),
            "confidence": float(data.get("confidence") or 0.0),
            "rationale_zh": str(data.get("rationale_zh") or "").strip(),
        }
    except Exception:
        logger.exception("Eval judge LLM failed case_id=%s", case_id)
        return {
            "pass": False,
            "confidence": 0.0,
            "rationale_zh": "裁判调用异常",
        }
