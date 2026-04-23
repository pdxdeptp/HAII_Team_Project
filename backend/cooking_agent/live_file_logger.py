"""
Append JSON lines for live transcripts + LangGraph runs (optional on-disk audit).

Set COOKING_LIVE_LOG_DIR to a directory path, or leave default backend/data/live_logs/.
Disable with COOKING_LIVE_LOG_DIR=0 or off.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def _root_dir() -> Path | None:
    raw = os.environ.get("COOKING_LIVE_LOG_DIR", "").strip()
    if raw.lower() in ("0", "off", "false", "no"):
        return None
    if not raw:
        return Path(__file__).resolve().parent.parent / "data" / "live_logs"
    return Path(raw).expanduser()


def log_destination_hint() -> str:
    """Human-readable JSONL path for startup logs / debugging."""
    root = _root_dir()
    if root is None:
        return "disabled (set COOKING_LIVE_LOG_DIR to enable)"
    day = time.strftime("%Y-%m-%d")
    return str((root / f"cooking_live_{day}.jsonl").resolve())


def _safe_wid(webrtc_id: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]", "_", webrtc_id)[:80] or "unknown"


def _append_line(payload: dict[str, Any]) -> None:
    root = _root_dir()
    if root is None:
        return
    try:
        root.mkdir(parents=True, exist_ok=True)
        day = time.strftime("%Y-%m-%d")
        path = root / f"cooking_live_{day}.jsonl"
        line = json.dumps(payload, ensure_ascii=False)
        with path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
            f.flush()
    except Exception:
        logger.exception("live_file_logger append failed")


def log_session_start(*, webrtc_id: str, model: str) -> None:
    _append_line(
        {
            "ts": time.time(),
            "type": "session_start",
            "webrtc_id_safe": _safe_wid(webrtc_id),
            "model": model,
        }
    )


def log_turn_activity(*, webrtc_id: str, **fields: Any) -> None:
    """One JSONL line per model turn_complete (proves receive loop + API shape)."""
    _append_line(
        {
            "ts": time.time(),
            "type": "turn_activity",
            "webrtc_id_safe": _safe_wid(webrtc_id),
            **fields,
        }
    )


def log_transcript_final(*, webrtc_id: str, text: str) -> None:
    _append_line(
        {
            "ts": time.time(),
            "type": "transcript_final",
            "webrtc_id_safe": _safe_wid(webrtc_id),
            "text": (text or "").strip(),
        }
    )


def log_model_transcript_final(
    *, webrtc_id: str, text: str, source: str = "output_transcription"
) -> None:
    _append_line(
        {
            "ts": time.time(),
            "type": "model_transcript_final",
            "source": source,
            "webrtc_id_safe": _safe_wid(webrtc_id),
            "text": (text or "").strip(),
        }
    )


def log_injected_text(*, webrtc_id: str, kind: str, text: str) -> None:
    _append_line(
        {
            "ts": time.time(),
            "type": "client_injected_text",
            "webrtc_id_safe": _safe_wid(webrtc_id),
            "kind": kind,
            "text": (text or "").strip(),
        }
    )


def log_graph_run(
    *,
    webrtc_id: str,
    user_text: str,
    trace: list[dict[str, Any]] | None,
    llm_tool_router_keys: list[str] | None = None,
) -> None:
    nodes = [r.get("node") for r in (trace or []) if isinstance(r, dict)]
    row: dict[str, Any] = {
        "ts": time.time(),
        "type": "graph_run",
        "webrtc_id_safe": _safe_wid(webrtc_id),
        "user_text": (user_text or "").strip(),
        "nodes": nodes,
    }
    if llm_tool_router_keys:
        row["llm_tool_router_keys"] = list(llm_tool_router_keys)
    _append_line(row)
