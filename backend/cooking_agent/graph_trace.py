"""LangGraph trace helpers: stream_mode=updates merge + metadata for live debug UI."""

from __future__ import annotations

from typing import Any

from langchain_core.runnables import RunnableConfig

GRAPH_NODE_ORDER = (
    "resolve_recipe_intent",
    "track_progress",
    "classify_mishap",
    "quick_tool_hints",
)

NODE_INFO: dict[str, dict[str, str]] = {
    "resolve_recipe_intent": {
        "title": "菜谱意图",
        "role": "从用户话里识别「换菜 / 我要做某道菜」等，命中菜谱目录则替换 State 中的菜谱并重置步骤。",
    },
    "track_progress": {
        "title": "步骤推进",
        "role": "根据「下一步 / 好了」等关键词更新 current_step_index。",
    },
    "classify_mishap": {
        "title": "失误分类",
        "role": "判断是否为调味过重、糊锅等；写入 pending_model_hint + pending_hint_tag=mishap。",
    },
    "quick_tool_hints": {
        "title": "工具提示",
        "role": "无 mishap 提示时：问时长、替代食材等桩逻辑；tag=tip。",
    },
}


def json_safe(obj: Any) -> Any:
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    if isinstance(obj, dict):
        return {str(k): json_safe(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [json_safe(x) for x in obj]
    return str(obj)


def _merge_delta(merged: dict[str, Any], delta: object) -> None:
    if isinstance(delta, dict):
        merged.update(delta)


def build_trace_entries_from_update(update: object) -> list[dict[str, Any]]:
    """Turn one LangGraph `updates` chunk into UI rows."""
    rows: list[dict[str, Any]] = []
    if not isinstance(update, dict):
        rows.append({"node": "_unknown", "delta": json_safe(update), "delta_empty": False})
        return rows
    for node_name, delta in update.items():
        empty = delta is None or delta == {} or delta == []
        rows.append(
            {
                "node": node_name,
                "delta": json_safe(delta) if delta is not None else None,
                "delta_empty": bool(empty),
            }
        )
    return rows


async def astream_merge_state(
    graph: Any,
    initial: dict[str, Any],
    *,
    config: RunnableConfig | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """
    Single graph run: same semantics as ainvoke, plus per-node trace rows.

    Use this in the Live handler instead of ainvoke + a second astream pass.
    Pass ``config`` for LangSmith (tags, metadata, run_name).
    """
    merged: dict[str, Any] = dict(initial)
    trace: list[dict[str, Any]] = []
    run_config: RunnableConfig = dict(config) if config else {}
    async for update in graph.astream(
        initial, stream_mode="updates", config=run_config
    ):
        trace.extend(build_trace_entries_from_update(update))
        if isinstance(update, dict):
            for _n, delta in update.items():
                _merge_delta(merged, delta)
    return merged, trace


def summarize_live_side_effects(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    """What the Gemini Live handler would push besides the graph (conceptual)."""
    lines: list[str] = []
    bt = (before.get("recipe_title") or "").strip()
    at = (after.get("recipe_title") or "").strip()
    if at and at != bt:
        lines.append(
            f"Handler：将推送 [菜谱状态]（换菜 {bt or '（无）'} → {at}，并重置为第 1 步）。"
        )
    bi = int(before.get("current_step_index") or 0)
    ai = int(after.get("current_step_index") or 0)
    if ai != bi and at == bt:
        lines.append(
            f"Handler：将推送 [菜谱状态]（步骤 {bi + 1} → {ai + 1}，面向模型同步）。"
        )
    hint = (after.get("pending_model_hint") or "").strip()
    tag = (after.get("pending_hint_tag") or "").strip()
    if hint:
        if tag == "tip":
            lines.append("Handler：将推送 [步骤提示]（计时 / 替代等）。")
        else:
            lines.append("Handler：将推送 [纠错]（失误补救）。")
    else:
        lines.append("Handler：本轮不推送 [纠错] / [步骤提示]（无 pending_model_hint）。")
    return lines


def package_run_for_client(
    *,
    user_text: str,
    trace: list[dict[str, Any]],
    initial: dict[str, Any],
    merged: dict[str, Any],
    llm_tool_delta: dict[str, Any] | None = None,
    tool_router_checked: bool = False,
) -> dict[str, Any]:
    """One graph execution record for GET /graph-log (JSON-serializable)."""
    summary = list(summarize_live_side_effects(initial, merged))
    delta = llm_tool_delta if isinstance(llm_tool_delta, dict) else {}
    if delta:
        keys = ", ".join(sorted(str(k) for k in delta.keys()))
        summary.append(f"Handler：LLM Tool Router 先于图写回字段：{keys}。")
    elif tool_router_checked:
        summary.append("Handler：LLM Tool Router 已启用，本轮无状态增量。")
    out: dict[str, Any] = {
        "user_text": user_text,
        "trace": trace,
        "summary": summary,
        "final_state": json_safe(merged),
    }
    if delta:
        out["llm_tool_delta"] = json_safe(delta)
    out["tool_router_checked"] = bool(tool_router_checked)
    return out
