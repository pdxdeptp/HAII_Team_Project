"""System prompts and context-injection text for cooking + Gemini Live."""

from __future__ import annotations

import os

from cooking_agent.graph import CookingState
from cooking_agent.live_native_tools import live_native_tools_enabled
from cooking_agent.recipe_catalog import list_recipe_titles


def _env_bool(name: str, default: bool) -> bool:
    v = os.environ.get(name, "").strip().lower()
    if not v:
        return default
    return v in ("1", "true", "yes", "on")


def _text_prefers_english(text: str) -> bool:
    """Heuristic: Latin letters without CJK → treat as English-preferring."""
    t = (text or "").strip()
    if not t:
        return False
    latin = sum(1 for c in t if c.isalpha() and ord(c) < 128)
    cjk = sum(1 for c in t if "\u4e00" <= c <= "\u9fff")
    return latin >= 3 and cjk == 0


def _ui_locale_block(ui_locale: str | None) -> str:
    loc = (ui_locale or "").strip().lower()
    if loc == "en":
        return (
            "## Web UI language\n"
            "The user selected **English** in the web app. When listing or explaining available "
            "catalog dishes, prefer **English dish titles** from the list when both languages exist. "
            "Still mirror the user's spoken language in your replies.\n"
        )
    if loc == "zh":
        return (
            "## Web UI language\n"
            "The user selected **Chinese** in the web app. When listing or explaining available "
            "catalog dishes, prefer **Chinese dish titles** from the list when both languages exist. "
            "Still mirror the user's spoken language in your replies.\n"
        )
    return ""


def _recipe_catalog_block() -> str:
    """Preset catalog + permission to improvise off-catalog via tools."""
    titles = list_recipe_titles()
    if not titles:
        return ""
    joined = "、".join(titles)
    return (
        "## Recipe catalog (server)\n"
        f"**Preset** dishes loaded from disk (exact titles for quick switch): {joined}.\n"
        "To jump to one of these: `switch_recipe_from_utterance` or `switch_recipe_by_title`.\n"
        "**Improvisation:** If the user pivots mid-cook, runs out of something, or wants a dish **not** "
        "in the list above, call `set_improvised_recipe` with `recipe_title`, ordered `step_labels` "
        "(and optional `ingredients`) reflecting what they have—then coach that plan. "
        "Do **not** refuse or say you can only cook listed names when a custom plan fits the user.\n"
        "Do **not** claim 'no cookbook' **before** trying tools. If a catalog switch returns `ok=false`, "
        "you may still use `set_improvised_recipe` when appropriate, or ask them to pick from "
        "`available_recipes`.\n"
    )


def _language_mirror_rules() -> str:
    return (
        "## Response language\n"
        "Speak **only** in the same language the user is using in this turn—match their "
        "spoken audio and transcription (e.g. English in → English out; Chinese in → Chinese out).\n"
        "Recipe titles, step names, or ingredients from the database may be in any language; "
        "when you talk, paraphrase naturally into the user's language.\n"
    )


def _step_line_for_prompt(state: CookingState, idx: int) -> str:
    details = state.get("steps_detail") or []
    if details and idx < len(details):
        d = details[idx]
        lab = str(d.get("label") or "").strip() or (state.get("step_labels") or [""])[idx]
        parts = [lab]
        dm = d.get("duration_min")
        if dm is not None:
            parts.append(f"~{int(dm)} min / 约 {int(dm)} 分钟")
        note = (d.get("notes") or "").strip() if isinstance(d.get("notes"), str) else ""
        if note:
            parts.append(f"note / 要点：{note}")
        return " — ".join(parts)
    steps = state.get("step_labels") or []
    return steps[idx] if idx < len(steps) else ""


def build_cooking_system_prompt(
    state: CookingState,
    *,
    ui_locale: str | None = None,
) -> str:
    title = (state.get("recipe_title") or "this dish").strip()
    steps = state.get("step_labels") or []
    idx = max(0, int(state.get("current_step_index") or 0))
    if not steps:
        return _fallback_prompt()
    idx = min(idx, len(steps) - 1)
    current = _step_line_for_prompt(state, idx)
    ings = state.get("ingredients") or []
    ing_line = ""
    if ings:
        ing_line = "Main ingredients / 主要食材：" + "、".join(str(x) for x in ings) + "。\n"
    tail = (
        _language_mirror_rules()
        + "Use short, spoken coaching for this step; do not lecture on food science.\n"
        "You may receive system lines starting with `[菜谱状态]` / `[Cooking state]` meaning the step "
        "or recipe was updated—acknowledge naturally and continue in **the user's language**; "
        "do not read bracket tags aloud.\n"
        "Lines starting with `[纠错]` / `[mishap]` mean the user reported a mistake—prioritize "
        "fixing guidance briefly, still in **the user's language**.\n"
        "Lines starting with `[步骤提示]` / `[tip]` are short references (timers, substitutes); "
        "blend them into speech in **the user's language** without reading the tag.\n"
        "Lines starting with `[慢轨]` mean the backend is confirming a change—this turn, say only "
        "one very short filler in **the user's language**, then wait for a `[菜谱状态]` update before "
        "full coaching.\n"
        "The user speaks via voice; their words are transcribed for you.\n"
    )
    if _env_bool("COOKING_PROMPT_BREVITY", False):
        tail = (
            "Use **very** short utterances (roughly ≤15 characters per sentence when in Chinese; "
            "one brief clause when in English); direct instructions only.\n" + tail
        )
    native = ""
    if live_native_tools_enabled():
        native = (
            "\n## Native tools\n"
            "This Live session has function tools registered. When the user wants to **switch recipe**, "
            "**switch by exact catalog title**, **replace the working plan with an improvised dish** "
            "(not in the catalog), or **advance one step**, you must **call the right tool first** "
            "(switch_recipe_from_utterance / switch_recipe_by_title / set_improvised_recipe / "
            "advance_cooking_step)—do not give full cooking guidance or assume the recipe changed before "
            "tool results arrive.\n"
            "After you receive tool results (JSON), reply with **one coherent spoken turn in the user's language**, "
            "incorporating the current step. If ok=false, you may try `set_improvised_recipe` for a custom pivot, "
            "or explain briefly and guide them.\n"
        )
    catalog = _recipe_catalog_block()
    ui = _ui_locale_block(ui_locale)
    return (
        f"You are a hands-on cooking voice coach helping with「{title}」.\n"
        f"{ing_line}"
        f"Current step (step {idx + 1} of {len(steps)} / 第 {idx + 1}/{len(steps)} 步): {current}\n"
        + (ui + "\n" if ui else "")
        + (catalog + "\n" if catalog else "")
        + native
        + tail
    )


def format_error_hint_message(hint: str) -> str:
    h = (hint or "").strip()
    if not h:
        return ""
    return f"[纠错][mishap] {h}"


def format_slow_track_hold_message(user_snippet: str) -> str:
    """
    Instruct Live to say a short filler only while Tool Router / slow path runs.

    Optional env: ``COOKING_SLOW_HOLD_EXAMPLE_PHRASE``, ``COOKING_TOOL_ROUTER_FILLER_TEXT`` (hint text).
    """
    s = (user_snippet or "").strip()[:120]
    if _text_prefers_english(user_snippet):
        ex = (
            (os.environ.get("COOKING_SLOW_HOLD_EXAMPLE_PHRASE_EN") or "").strip()
            or "One moment, let me check."
        )
        filler = (os.environ.get("COOKING_TOOL_ROUTER_FILLER_TEXT_EN") or "").strip()
        if not filler:
            filler = (os.environ.get("COOKING_TOOL_ROUTER_FILLER_TEXT") or "").strip()
        hint = f'"{filler}"' if filler else f'"{ex}"'
        return (
            f"[慢轨][hold] The user may need backend confirmation (snippet: «{s}»). "
            f"This turn say **only one** short filler like {hint} in English; do not coach steps or "
            "finalize the dish name until `[Cooking state]` / `[菜谱状态]` arrives. Do not read tags aloud."
        )
    ex = (os.environ.get("COOKING_SLOW_HOLD_EXAMPLE_PHRASE") or "").strip() or "好的我想一下，马上帮你确认"
    filler = (os.environ.get("COOKING_TOOL_ROUTER_FILLER_TEXT") or "").strip()
    hint = f"「{filler}」" if filler else f"「{ex}」"
    return (
        f"[慢轨] 用户话语可能需要后台确认（摘要：「{s}」）。请本轮**只说一句**类似 {hint} 的极短口语，"
        "不要展开做菜步骤、不要替用户敲定菜名；待系统随后发来「[菜谱状态]」等同步后再正式指导。"
        "不要朗读方括号里的字。"
    )


def format_tool_tip_message(hint: str) -> str:
    h = (hint or "").strip()
    if not h:
        return ""
    return f"[步骤提示][tip] {h}"


def format_step_context_message(state: CookingState) -> str:
    steps = state.get("step_labels") or []
    idx = max(0, int(state.get("current_step_index") or 0))
    if not steps:
        return ""
    idx = min(idx, len(steps) - 1)
    return (
        f"[菜谱状态][Cooking state] Step {idx + 1}/{len(steps)}（第 {idx + 1}/{len(steps)} 步）：{steps[idx]}。"
        "Briefly confirm and keep coaching vocally **in the user's language**; do not read tags aloud."
    )


def format_recipe_change_sync_message(state: CookingState) -> str:
    """One-shot Live text after catalog recipe switch: dish, ingredients, first step."""
    title = (state.get("recipe_title") or "").strip()
    steps = state.get("step_labels") or []
    if not title or not steps:
        return ""
    ings = state.get("ingredients") or []
    ing_seg = ""
    if ings:
        ing_seg = "Main ingredients / 主要食材：" + "、".join(str(x) for x in ings) + "。"
    first = _step_line_for_prompt(state, 0)
    return (
        f"[菜谱状态][Cooking state] Recipe updated; now guiding「{title}」. {ing_seg}"
        f"Starting step 1/{len(steps)}（第 1/{len(steps)} 步）：{first}。"
        "Confirm the change briefly and coach this step vocally **in the user's language**; "
        "do not read tags aloud."
    )


def _fallback_prompt() -> str:
    cat = _recipe_catalog_block()
    return (
        _language_mirror_rules()
        + (cat + "\n" if cat else "")
        + "You are a cooking voice assistant. No step-by-step recipe is loaded yet in this session; "
        "if the user names a catalog dish, call a switch tool; if they want a custom plan, call "
        "`set_improvised_recipe`; otherwise answer briefly in **the user's language**."
    )
