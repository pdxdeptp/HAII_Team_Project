"""
Fast / slow track routing for Gemini Live + Tool Router.

When **slow path** is needed (ambiguous recipe change, etc.), we should **not**
blindly run the Tool Router on every utterance — and we inject a **[慢轨]** line
so the Live model says a short filler while the router runs.

``COOKING_SLOW_PATH_GATE=1`` (default): only call ``maybe_route_tools_via_llm`` when
this module says ``needs_slow``. ``=0``: legacy behavior (router runs whenever
``COOKING_TOOL_ROUTER_LLM`` is on).
"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

from google import genai
from google.genai import types

from cooking_agent.recipe_catalog import match_recipe_title_from_text

logger = logging.getLogger(__name__)

_DEFAULT_SLOW_ROUTER_MODEL = "gemini-2.5-flash"
_JSON_FENCE = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", re.I)

# Looser than full catalog match — early partial transcript probe
_PARTIAL_SWITCH_RE = re.compile(
    r"(换菜|改做|换成|不想做|换一下|换个菜|换一道|我要做|想做|改做|换成)"
)


def _env_bool(name: str, default: bool) -> bool:
    v = os.environ.get(name, "").strip().lower()
    if not v:
        return default
    return v in ("1", "true", "yes", "on")


def slow_path_gate_enabled() -> bool:
    """If True, Tool Router LLM only runs when ``classify_*`` says slow."""
    return _env_bool("COOKING_SLOW_PATH_GATE", True)


def slow_router_use_llm() -> bool:
    """Second stage: small model when keywords did not fire."""
    return _env_bool("COOKING_SLOW_ROUTER_USE_LLM", False)


def keyword_needs_slow_track(text: str) -> bool:
    """
    Fast path: recipe-switch-shaped utterances that benefit from Tool Router
    (catalog / LLM disambiguation). Graph ``resolve_recipe_intent`` may still
    handle many; router is for overlap / LLM tool calls.
    """
    raw = (text or "").strip()
    if len(raw) < 2:
        return False
    if match_recipe_title_from_text(raw):
        return True
    if _PARTIAL_SWITCH_RE.search(raw):
        return True
    return False


def keyword_needs_slow_track_partial(text: str) -> bool:
    """Earlier / shorter utterance probe for debounced partial transcription."""
    raw = (text or "").strip()
    if len(raw) < 4:
        return False
    if match_recipe_title_from_text(raw):
        return True
    if _PARTIAL_SWITCH_RE.search(raw):
        return True
    return False


def _parse_json_object(raw: str) -> dict[str, Any]:
    raw = (raw or "").strip()
    m = _JSON_FENCE.search(raw)
    if m:
        raw = m.group(1).strip()
    return json.loads(raw)


async def classify_needs_slow_track_async(
    user_text: str,
    state: dict[str, Any],
) -> bool:
    """
    Return True if we should run the LLM Tool Router for this turn.

    1) Keyword hit → True.
    2) If ``COOKING_SLOW_ROUTER_USE_LLM`` → ask small model JSON ``needs_slow``.
    3) Else → False.
    """
    text = (user_text or "").strip()
    if not text:
        return False
    if keyword_needs_slow_track(text):
        return True
    if not slow_router_use_llm():
        return False

    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        logger.debug("Slow router LLM skipped: no API key")
        return False

    model = os.environ.get("COOKING_SLOW_ROUTER_MODEL", "").strip() or os.environ.get(
        "COOKING_TOOL_ROUTER_MODEL", ""
    ).strip() or _DEFAULT_SLOW_ROUTER_MODEL
    cur = (state.get("recipe_title") or "").strip()
    sys = (
        "你是中文烹饪语音路由。判断用户这句话是否需要**后台慢处理**（调用工具解析「换菜 / 改做某道菜」等，"
        "且仅靠简单规则可能拿不准菜名）。\n"
        "若用户只是在问步骤、时间、咸淡、闲聊、确认「下一步」——输出 needs_slow=false。\n"
        "若用户明确或含糊地表达要换菜、新做另一道菜、改菜谱——输出 needs_slow=true。\n"
        "只输出 JSON：{\"needs_slow\": true|false}。"
    )
    payload = f"当前菜：「{cur}」。用户说：{text}"
    try:
        client = genai.Client(api_key=api_key)
        resp = await client.aio.models.generate_content(
            model=model,
            contents=payload,
            config=types.GenerateContentConfig(
                system_instruction=sys,
                response_mime_type="application/json",
                temperature=0.0,
                max_output_tokens=64,
            ),
        )
        data = _parse_json_object((resp.text or "").strip())
        return bool(data.get("needs_slow"))
    except Exception:
        logger.exception("Slow track router LLM failed; default needs_slow=false")
        return False
