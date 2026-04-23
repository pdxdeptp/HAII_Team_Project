"""
Per-WebRTC-session cooking state (keyed by client `webrtc_id`).

Each voice connection gets an isolated mutable dict; released on handler shutdown.
Optional bind: `webrtc_id` → logical `user_id` for progress restore / save.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

from cooking_agent import live_file_logger, persistence, recipe_store

logger = logging.getLogger(__name__)

_lock = threading.Lock()
# webrtc_id -> full CookingState-shaped dict (mutated by LangGraph + handler)
_sessions: dict[str, dict[str, Any]] = {}
# webrtc_id -> client user_id (set via POST /api/cooking/bind before offer)
_user_bindings: dict[str, str] = {}
# user_id -> webrtc_ids ever bound in this process (pruned on release)
_user_to_webrtc: dict[str, set[str]] = {}
# webrtc_id -> LangGraph run log (live debug UI); capped FIFO
_graph_log_by_id: dict[str, list[dict[str, Any]]] = {}
_graph_log_seq: dict[str, int] = {}
_MAX_GRAPH_RUNS = 64

_transcript_partial: dict[str, str] = {}
_transcript_finals: dict[str, list[dict[str, Any]]] = {}
_transcript_final_seq: dict[str, int] = {}
_MAX_TRANSCRIPT_FINALS = 200

_model_tx_partial: dict[str, str] = {}
_model_tx_finals: dict[str, list[dict[str, Any]]] = {}
_model_tx_final_seq: dict[str, int] = {}
_MAX_MODEL_TX_FINALS = 200

_injected: dict[str, list[dict[str, Any]]] = {}
_injected_seq: dict[str, int] = {}
_MAX_INJECTED = 200

# webrtc_id -> "zh" | "en" (web UI language, for Live system prompt hints)
_webrtc_ui_locale: dict[str, str] = {}


def append_graph_run(webrtc_id: str, payload: dict[str, Any]) -> None:
    """Append one graph execution record (payload must be JSON-friendly)."""
    with _lock:
        seq = _graph_log_seq.get(webrtc_id, 0) + 1
        _graph_log_seq[webrtc_id] = seq
        row = {**payload, "seq": seq, "ts": time.time()}
        lst = _graph_log_by_id.setdefault(webrtc_id, [])
        lst.append(row)
        if len(lst) > _MAX_GRAPH_RUNS:
            del lst[:-_MAX_GRAPH_RUNS]
    trace = payload.get("trace") if isinstance(payload.get("trace"), list) else []
    router_keys: list[str] = []
    ltd = payload.get("llm_tool_delta")
    if isinstance(ltd, dict) and ltd:
        router_keys = sorted(str(k) for k in ltd.keys())
    live_file_logger.log_graph_run(
        webrtc_id=webrtc_id,
        user_text=str(payload.get("user_text") or ""),
        trace=trace,
        llm_tool_router_keys=router_keys,
    )


def fetch_graph_runs(webrtc_id: str, after_seq: int) -> dict[str, Any] | None:
    """
    Return new runs with seq > after_seq. None if this webrtc_id has no active session.
    """
    with _lock:
        if webrtc_id not in _sessions:
            return None
        lst = list(_graph_log_by_id.get(webrtc_id, []))
        last_seq = _graph_log_seq.get(webrtc_id, 0)
    runs = [r for r in lst if int(r.get("seq") or 0) > after_seq]
    return {"runs": runs, "after_seq": after_seq, "last_seq": last_seq}


def _drop_graph_log(webrtc_id: str) -> None:
    _graph_log_by_id.pop(webrtc_id, None)
    _graph_log_seq.pop(webrtc_id, None)


def _drop_transcript(webrtc_id: str) -> None:
    _transcript_partial.pop(webrtc_id, None)
    _transcript_finals.pop(webrtc_id, None)
    _transcript_final_seq.pop(webrtc_id, None)
    _model_tx_partial.pop(webrtc_id, None)
    _model_tx_finals.pop(webrtc_id, None)
    _model_tx_final_seq.pop(webrtc_id, None)
    _injected.pop(webrtc_id, None)
    _injected_seq.pop(webrtc_id, None)


def set_transcript_partial(webrtc_id: str, text: str) -> None:
    """Latest non-final input transcription (for live UI)."""
    with _lock:
        if webrtc_id not in _sessions:
            return
        _transcript_partial[webrtc_id] = text


def push_transcript_final(webrtc_id: str, text: str) -> None:
    """One finalized user utterance from Gemini Live."""
    t = (text or "").strip()
    if not t:
        return
    with _lock:
        if webrtc_id not in _sessions:
            return
        seq = _transcript_final_seq.get(webrtc_id, 0) + 1
        _transcript_final_seq[webrtc_id] = seq
        _transcript_partial.pop(webrtc_id, None)
        row = {"seq": seq, "ts": time.time(), "text": t}
        lst = _transcript_finals.setdefault(webrtc_id, [])
        lst.append(row)
        if len(lst) > _MAX_TRANSCRIPT_FINALS:
            del lst[:-_MAX_TRANSCRIPT_FINALS]
    live_file_logger.log_transcript_final(webrtc_id=webrtc_id, text=t)


def set_model_transcript_partial(webrtc_id: str, text: str) -> None:
    """Latest non-final output_transcription (model TTS as text)."""
    with _lock:
        if webrtc_id not in _sessions:
            return
        _model_tx_partial[webrtc_id] = text


def push_model_transcript_final(
    webrtc_id: str, text: str, *, source: str = "output_transcription"
) -> None:
    t = (text or "").strip()
    if not t:
        return
    with _lock:
        if webrtc_id not in _sessions:
            return
        seq = _model_tx_final_seq.get(webrtc_id, 0) + 1
        _model_tx_final_seq[webrtc_id] = seq
        _model_tx_partial.pop(webrtc_id, None)
        row = {"seq": seq, "ts": time.time(), "text": t, "source": source}
        lst = _model_tx_finals.setdefault(webrtc_id, [])
        lst.append(row)
        if len(lst) > _MAX_MODEL_TX_FINALS:
            del lst[:-_MAX_MODEL_TX_FINALS]
    live_file_logger.log_model_transcript_final(
        webrtc_id=webrtc_id, text=t, source=source
    )


def push_injected_text(webrtc_id: str, text: str) -> None:
    """Text we sent with send_realtime_input (hints / recipe sync)."""
    t = (text or "").strip()
    if not t:
        return
    kind = "client_text"
    if t.startswith("[纠错]"):
        kind = "error_hint"
    elif t.startswith("[步骤提示]"):
        kind = "tool_tip"
    elif t.startswith("[菜谱状态]"):
        kind = "recipe_state"
    elif t.startswith("[慢轨]"):
        kind = "slow_track_hold"
    with _lock:
        if webrtc_id not in _sessions:
            return
        seq = _injected_seq.get(webrtc_id, 0) + 1
        _injected_seq[webrtc_id] = seq
        row = {"seq": seq, "ts": time.time(), "kind": kind, "text": t}
        lst = _injected.setdefault(webrtc_id, [])
        lst.append(row)
        if len(lst) > _MAX_INJECTED:
            del lst[:-_MAX_INJECTED]
    live_file_logger.log_injected_text(webrtc_id=webrtc_id, kind=kind, text=t)


def fetch_live_feed(
    webrtc_id: str,
    after_graph_seq: int,
    after_input_tx_seq: int,
    after_model_tx_seq: int,
    after_injected_seq: int,
) -> dict[str, Any] | None:
    """Graph runs + Gemini I/O + injected client text for one poll."""
    g = fetch_graph_runs(webrtc_id, after_graph_seq)
    if g is None:
        return None
    with _lock:
        in_partial = _transcript_partial.get(webrtc_id, "")
        in_finals_all = list(_transcript_finals.get(webrtc_id, []))
        in_tx_last = _transcript_final_seq.get(webrtc_id, 0)
        mo_partial = _model_tx_partial.get(webrtc_id, "")
        mo_finals_all = list(_model_tx_finals.get(webrtc_id, []))
        mo_last = _model_tx_final_seq.get(webrtc_id, 0)
        inj_all = list(_injected.get(webrtc_id, []))
        inj_last = _injected_seq.get(webrtc_id, 0)
    new_in = [f for f in in_finals_all if int(f.get("seq") or 0) > after_input_tx_seq]
    new_mo = [f for f in mo_finals_all if int(f.get("seq") or 0) > after_model_tx_seq]
    new_ij = [f for f in inj_all if int(f.get("seq") or 0) > after_injected_seq]
    return {
        **g,
        "partial_input_transcript": in_partial,
        "input_transcript_finals": new_in,
        "input_transcript_last_seq": in_tx_last,
        "partial_model_transcript": mo_partial,
        "model_transcript_finals": new_mo,
        "model_transcript_last_seq": mo_last,
        "injected_texts": new_ij,
        "injected_last_seq": inj_last,
        "after_graph_seq": after_graph_seq,
        "after_input_tx_seq": after_input_tx_seq,
        "after_model_tx_seq": after_model_tx_seq,
        "after_injected_seq": after_injected_seq,
    }


def set_ui_locale(webrtc_id: str, locale: str | None) -> None:
    w = (webrtc_id or "").strip()
    if not w:
        return
    loc = (locale or "zh").strip().lower()
    if loc not in ("zh", "en"):
        loc = "zh"
    with _lock:
        _webrtc_ui_locale[w] = loc


def get_ui_locale(webrtc_id: str) -> str | None:
    with _lock:
        return _webrtc_ui_locale.get(webrtc_id)


def bind_webrtc_to_user(webrtc_id: str, user_id: str) -> None:
    uid = (user_id or "").strip()
    if not uid:
        return
    with _lock:
        _user_bindings[webrtc_id] = uid
        _user_to_webrtc.setdefault(uid, set()).add(webrtc_id)
        wid = f"{webrtc_id[:20]}…" if len(webrtc_id) > 20 else webrtc_id
        logger.info("Bound webrtc_id=%s to user_id prefix=%s", wid, uid[:12])


def get_bound_user_id(webrtc_id: str) -> str | None:
    with _lock:
        return _user_bindings.get(webrtc_id)


def ensure_session(webrtc_id: str) -> dict[str, Any]:
    """Return (creating if needed) the canonical state dict for this connection."""
    with _lock:
        if webrtc_id not in _sessions:
            base = recipe_store.new_session_state()
            bound = _user_bindings.get(webrtc_id)
            if bound:
                loaded = persistence.load_progress(bound)
                if loaded:
                    persistence.merge_saved_into_session_base(base, loaded)
            _sessions[webrtc_id] = base
            wid = f"{webrtc_id[:20]}…" if len(webrtc_id) > 20 else webrtc_id
            logger.info("Cooking session created webrtc_id=%s", wid)
        return _sessions[webrtc_id]


def release_session(webrtc_id: str) -> None:
    with _lock:
        uid = _user_bindings.get(webrtc_id)
        if uid:
            s = _user_to_webrtc.get(uid)
            if s:
                s.discard(webrtc_id)
                if not s:
                    _user_to_webrtc.pop(uid, None)
        _user_bindings.pop(webrtc_id, None)
        _drop_graph_log(webrtc_id)
        _drop_transcript(webrtc_id)
        if webrtc_id in _sessions:
            del _sessions[webrtc_id]
            wid = f"{webrtc_id[:20]}…" if len(webrtc_id) > 20 else webrtc_id
            logger.info("Cooking session released webrtc_id=%s", wid)
        _webrtc_ui_locale.pop(webrtc_id, None)


def get_snapshot(webrtc_id: str) -> dict[str, Any] | None:
    with _lock:
        s = _sessions.get(webrtc_id)
        return dict(s) if s else None


def list_session_ids() -> list[str]:
    with _lock:
        return list(_sessions.keys())


def list_active_webrtc_for_user(user_id: str) -> list[str]:
    """``webrtc_id`` list that are still in memory and were bound to this user."""
    uid = (user_id or "").strip()
    if not uid:
        return []
    with _lock:
        candidates = list(_user_to_webrtc.get(uid, set()))
        active = [w for w in candidates if w in _sessions]
        return sorted(active)


def clear_all_sessions_for_tests() -> None:
    with _lock:
        _sessions.clear()
        _user_bindings.clear()
        _user_to_webrtc.clear()
        _graph_log_by_id.clear()
        _graph_log_seq.clear()
        _transcript_partial.clear()
        _transcript_finals.clear()
        _transcript_final_seq.clear()
        _model_tx_partial.clear()
        _model_tx_finals.clear()
        _model_tx_final_seq.clear()
        _injected.clear()
        _injected_seq.clear()
        _webrtc_ui_locale.clear()
