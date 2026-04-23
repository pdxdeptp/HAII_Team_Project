"""
Lightweight tool-style hints (no external APIs): timers & substitution stubs.

Invoked from LangGraph after mishap classification when no mishap hint is pending.
"""

from __future__ import annotations

import re
from typing import Any

from cooking_agent.knowledge_retrieval import best_substitute_hint_from_knowledge

# Fallback when ``COOKING_KNOWLEDGE_RAG=0`` or no keyword hit in JSON snippets.
SUBSTITUTE_HINTS: dict[str, str] = {
    "罗勒": "没有新鲜罗勒时可用九层塔或少量干罗勒碎代替，香气略不同但可行。",
    "香菜": "不吃香菜可省略或用芹菜叶、小葱绿点缀提香。",
    "鸡蛋": "鸡蛋过敏可尝试豆腐碎或鹰嘴豆泥增稠，但口感会变，需小火。",
    "番茄": "可用罐头番茄丁代替新鲜番茄；或用小番茄对半切，收汁时少加一点糖平衡酸度。",
    "default": "可以尝试用相近口感的食材替代，少量分次加入并尝味调整。",
}

_TIMING_RE = re.compile(r"多久|多长时间|几分钟|多少时间|要煮多久|要炒多久")


def _extract_ingredient_guess(text: str) -> str | None:
    if not any(k in text for k in ("没有", "买不到", "缺", "代替", "替代", "换成")):
        return None
    # 没有番茄 / 买不到鸡蛋
    m = re.search(
        r"(?:没有|买不到|缺|代替|替代|换成)\s*([^\s，。！？,\.\!\?]{1,12})",
        text,
    )
    if m:
        return m.group(1).strip()
    return None


def quick_tool_hints(state: dict[str, Any]) -> dict[str, object]:
    """Set pending_model_hint + pending_hint_tag='tool' for timer / substitute stubs."""
    if (state.get("pending_model_hint") or "").strip():
        return {}
    text = (state.get("last_user_text") or "").strip()
    if not text:
        return {}

    idx = max(0, int(state.get("current_step_index") or 0))
    details: list[dict[str, Any]] = list(state.get("steps_detail") or [])
    if details and idx < len(details):
        step = details[idx]
        if _TIMING_RE.search(text):
            dm = step.get("duration_min")
            if dm is not None:
                label = step.get("label", "本步")
                return {
                    "pending_model_hint": (
                        f"当前步骤「{label}」参考用时约 {int(dm)} 分钟"
                        "（视火候与份量调整，以食材状态为准）。"
                    ),
                    "pending_hint_tag": "tip",
                }

    ing = _extract_ingredient_guess(text)
    if ing:
        kb = best_substitute_hint_from_knowledge(text)
        if kb:
            return {
                "pending_model_hint": f"（知识库参考）{kb}",
                "pending_hint_tag": "tip",
            }
        hint = SUBSTITUTE_HINTS.get(ing)
        if not hint:
            for k, v in SUBSTITUTE_HINTS.items():
                if k != "default" and k in text:
                    hint = v
                    break
        hint = hint or SUBSTITUTE_HINTS["default"]
        return {
            "pending_model_hint": f"（食材替代参考）{hint}",
            "pending_hint_tag": "tip",
        }

    return {}
