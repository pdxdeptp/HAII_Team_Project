"""
Optional **slow path**: Gemini ``generate_content`` with function calling, then ``apply_cooking_tool``.

Runs **before** the deterministic LangGraph on each finalized transcript when
``COOKING_TOOL_ROUTER_LLM=1``. Default tool set is **recipe switch only** (no
``advance_cooking_step``) to avoid double-advancing with keyword ``track_progress``.
"""

from __future__ import annotations

import logging
import os
from typing import Any

from google import genai
from google.genai import types
from langsmith import traceable

from cooking_agent.cooking_tools import TOOL_DEFINITIONS, apply_cooking_tool
from cooking_agent.recipe_catalog import list_recipe_titles

logger = logging.getLogger(__name__)

DEFAULT_ROUTER_MODEL = "gemini-2.5-flash"


def _env_bool(name: str, default: bool) -> bool:
    v = os.environ.get(name, "").strip().lower()
    if not v:
        return default
    return v in ("1", "true", "yes", "on")


def tool_router_enabled(override: bool | None = None) -> bool:
    if override is not None:
        return bool(override)
    return _env_bool("COOKING_TOOL_ROUTER_LLM", False)


def router_allow_advance_tool() -> bool:
    return _env_bool("COOKING_TOOL_ROUTER_ALLOW_ADVANCE", False)


def cooking_function_declarations_for_live(
    *, include_advance: bool | None = None
) -> list[types.FunctionDeclaration]:
    """Schemas for Gemini Live ``connect(tools=...)`` and generate_content routers."""
    if include_advance is None:
        include_advance = router_allow_advance_tool()
    return _tool_declarations(include_advance=include_advance)


def _tool_declarations(*, include_advance: bool) -> list[types.FunctionDeclaration]:
    allow = {
        "switch_recipe_from_utterance",
        "switch_recipe_by_title",
        "set_improvised_recipe",
    }
    if include_advance:
        allow.add("advance_cooking_step")
    out: list[types.FunctionDeclaration] = []
    for t in TOOL_DEFINITIONS:
        if t["name"] not in allow:
            continue
        out.append(
            types.FunctionDeclaration(
                name=t["name"],
                description=t["description"],
                parameters_json_schema=t["parameters"],
            )
        )
    return out


def accumulate_tool_deltas_sequential(
    state: dict[str, Any],
    calls: list[tuple[str, dict[str, Any]]],
) -> dict[str, object]:
    """Apply tool calls in order; each sees state after previous deltas."""
    merged: dict[str, object] = {}
    work = dict(state)
    for name, args in calls:
        delta, _msg = apply_cooking_tool(name, args, work)
        if delta:
            work.update(delta)
            merged.update(delta)
    return merged


def function_calls_from_response(resp: Any) -> list[tuple[str, dict[str, Any]]]:
    out: list[tuple[str, dict[str, Any]]] = []
    for cand in resp.candidates or []:
        content = cand.content
        if content is None:
            continue
        for part in content.parts or []:
            fc = getattr(part, "function_call", None)
            if fc is None:
                continue
            name = (getattr(fc, "name", None) or "").strip()
            if not name:
                continue
            raw = getattr(fc, "args", None)
            args = dict(raw) if isinstance(raw, dict) else {}
            out.append((name, args))
    return out


@traceable(name="cooking_llm_tool_router", run_type="chain")
async def maybe_route_tools_via_llm(
    user_text: str,
    state: dict[str, Any],
    *,
    override_enable: bool | None = None,
) -> dict[str, object]:
    """
    If enabled, ask a small Gemini model for function calls and return a state delta.

    Empty dict when disabled, on failure, or when the model issues no applicable tools.
    """
    if not tool_router_enabled(override_enable):
        return {}

    text = (user_text or "").strip()
    if not text:
        return {}

    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        logger.warning("COOKING_TOOL_ROUTER_LLM on but no API key; skipping router")
        return {}

    model = (
        os.environ.get("COOKING_TOOL_ROUTER_MODEL", "").strip()
        or os.environ.get("COOKING_INTENT_MODEL", "").strip()
        or DEFAULT_ROUTER_MODEL
    )
    include_advance = router_allow_advance_tool()
    tool = types.Tool(
        function_declarations=_tool_declarations(include_advance=include_advance)
    )
    titles = list_recipe_titles()
    catalog_line = "、".join(titles) if titles else "（目录为空）"
    cur = (state.get("recipe_title") or "未知").strip()
    step_n = int(state.get("current_step_index") or 0) + 1
    nsteps = len(state.get("step_labels") or [])
    sys = (
        "你是中文烹饪语音助手的路由模块。根据用户**最新一句话**决定是否调用工具。\n"
        f"当前正在做的菜：「{cur}」；当前是第 {step_n} 步（共 {max(nsteps, 1)} 步）。\n"
        f"菜谱目录中可用的精确菜名：{catalog_line}。\n"
        "规则：\n"
        "- 若用户要换到**目录里有的菜**：调用 `switch_recipe_from_utterance`（utterance=原话）或 "
        "`switch_recipe_by_title`（recipe_title=精确菜名）。\n"
        "- 若用户**改做目录里没有的菜**、用现有食材现场换方案、买错菜要新计划：调用 "
        "`set_improvised_recipe`，填写 recipe_title、step_labels（有序步骤）及可选 ingredients；"
        "不要因「不在目录」而拒绝写状态。\n"
        "- 用户只是在聊当前步骤、问时间火候、报告糊锅/太咸、闲聊时，**不要**调用任何工具。\n"
    )
    if include_advance:
        sys += (
            "- 若用户明确表示**本步已完成、进入下一步**且语义强烈（而非随口问「下一步是什么」），"
            "可调用 `advance_cooking_step`。\n"
        )
    sys += "不要输出自然语言，只通过工具调用表达决策；若无需工具则不要调用。"

    try:
        client = genai.Client(api_key=api_key)
        resp = await client.aio.models.generate_content(
            model=model,
            contents=f"用户说：{text}",
            config=types.GenerateContentConfig(
                system_instruction=sys,
                tools=[tool],
                tool_config=types.ToolConfig(
                    function_calling_config=types.FunctionCallingConfig(
                        mode="AUTO",
                    ),
                ),
                automatic_function_calling=types.AutomaticFunctionCallingConfig(
                    disable=True,
                ),
                temperature=0.1,
                max_output_tokens=256,
            ),
        )
    except Exception:
        logger.exception("Tool router LLM call failed")
        return {}

    calls = function_calls_from_response(resp)
    if not calls:
        return {}

    delta = accumulate_tool_deltas_sequential(state, calls)
    if delta:
        logger.info(
            "Tool router applied %d call(s): %s",
            len(calls),
            [c[0] for c in calls],
        )
    return delta
