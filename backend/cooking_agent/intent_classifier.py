"""
Small-model intent classification for cooking utterances (mishap vs chat).

Uses Gemini generate_content (not Live). Model id: set **COOKING_INTENT_MODEL** in `.env`
(manual override); otherwise uses code default below. Falls back to keyword heuristics on
failure or when COOKING_INTENT_USE_LLM=0.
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

DEFAULT_INTENT_MODEL = "gemini-3-flash-preview"


def _env_bool(name: str, default: bool) -> bool:
    v = os.environ.get(name, "").strip().lower()
    if not v:
        return default
    return v in ("1", "true", "yes", "on")


def _looks_salty_or_over_seasoned(text: str) -> bool:
    t = text.lower()
    if any(q in t for q in ("多少", "几克", "怎么用", "怎么放", "可以吗")):
        return False
    if not any(k in t for k in ("盐", "咸", "甜", "辣", "醋", "酱油", "糖")):
        return False
    return any(
        k in t
        for k in (
            "太多",
            "太重",
            "过头",
            "放多了",
            "放多",
            "倒多了",
            "倒多",
            "手抖",
            "齁",
            "多放了",
        )
    )


def _looks_burnt_or_stuck(text: str) -> bool:
    return any(k in text for k in ("糊", "焦", "粘锅", "烧黑", "冒烟", "苦了"))


def keyword_mishap_hint(text: str) -> str:
    """Legacy keyword router (offline)."""
    if _looks_salty_or_over_seasoned(text):
        return (
            "用户反馈调味可能过重或盐糖过量。请用一两句中文给出可操作的补救"
            "（如加水/加主料稀释、加酸/加甜平衡），语气平和，不要责备。"
        )
    if _looks_burnt_or_stuck(text):
        return (
            "用户反馈可能粘锅、烧焦或火候过大。请用一两句中文给出补救"
            "（关火、刮开未糊部分、是否可加水焖软等），语气平和。"
        )
    return ""


_JSON_FENCE = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", re.I)


def _parse_json_object(raw: str) -> dict[str, Any]:
    raw = (raw or "").strip()
    m = _JSON_FENCE.search(raw)
    if m:
        raw = m.group(1).strip()
    return json.loads(raw)


async def classify_mishap_intent(user_text: str) -> str:
    """
    Return `pending_model_hint` text, or empty string if no mishap / only chat.

    Step advancement is handled separately (keyword `track_progress`).
    """
    text = (user_text or "").strip()
    if not text:
        return ""

    if not _env_bool("COOKING_INTENT_USE_LLM", True):
        return keyword_mishap_hint(text)

    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        logger.warning("No API key for intent classifier; using keyword fallback")
        return keyword_mishap_hint(text)

    model = os.environ.get("COOKING_INTENT_MODEL", DEFAULT_INTENT_MODEL)
    sys = (
        "你是中文烹饪对话意图分类器。根据用户原话判断是否与「操作失误需补救」相关。\n"
        "仅输出一个 JSON 对象，不要其它文字。字段：\n"
        '- intent: 必须是 "mishap_seasoning" | "mishap_burnt" | "chat" 之一。\n'
        "  - mishap_seasoning: 调味过重、太咸/太甜/倒多了调料、手抖等。\n"
        "  - mishap_burnt: 糊锅、烧焦、粘锅、冒烟等。\n"
        "  - chat: 正常提问、闲聊、确认步骤、问时间火候但不属于上述事故。\n"
        '- remediation_zh: 若 intent 为 mishap_*，用一两句中文写「给语音助手朗读的补救提示」'
        "（平和、可操作）；若为 chat 则填空字符串。\n"
        "不要把「盐放多少」这类疑问句判为 mishap。"
    )
    try:
        client = genai.Client(api_key=api_key)
        resp = await client.aio.models.generate_content(
            model=model,
            contents=f"用户说：{text}",
            config=types.GenerateContentConfig(
                system_instruction=sys,
                response_mime_type="application/json",
                temperature=0.2,
                max_output_tokens=256,
            ),
        )
        out = (resp.text or "").strip()
        data = _parse_json_object(out)
        intent = str(data.get("intent", "chat")).strip().lower()
        hint = str(data.get("remediation_zh", "")).strip()
        if intent == "mishap_seasoning" and hint:
            return hint
        if intent == "mishap_burnt" and hint:
            return hint
        if intent in ("mishap_seasoning", "mishap_burnt") and not hint:
            return keyword_mishap_hint(text)
        return ""
    except Exception:
        logger.exception("Intent LLM failed; keyword fallback")
        return keyword_mishap_hint(text)
