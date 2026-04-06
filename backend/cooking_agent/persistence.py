"""
Optional on-disk progress per logical user (`user_id` from client).

Disabled when COOKING_PERSIST_DIR=0 or off. Default directory: backend/data/user_progress/
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any

PERSIST_VERSION = 2

logger = logging.getLogger(__name__)


def _persist_root() -> Path | None:
    raw = os.environ.get("COOKING_PERSIST_DIR", "").strip()
    if raw.lower() in ("0", "off", "false", "no"):
        return None
    if not raw:
        return Path(__file__).resolve().parent.parent / "data" / "user_progress"
    return Path(raw).expanduser()


def _safe_user_file(user_id: str) -> Path | None:
    root = _persist_root()
    if root is None:
        return None
    safe = re.sub(r"[^a-zA-Z0-9._-]", "_", user_id)[:120]
    if not safe:
        return None
    root.mkdir(parents=True, exist_ok=True)
    return root / f"{safe}.json"


def merge_saved_into_session_base(base: dict[str, Any], loaded: dict[str, Any]) -> None:
    """
    Apply ``load_progress`` payload onto ``base`` from ``new_session_state()``.

    v2: full recipe snapshot (supports resumed session after in-call ``switch_recipe``).
    v1 (no ``persist_version``): only restore step index when title matches global template.
    """
    if not loaded or not isinstance(loaded, dict):
        return
    pv = loaded.get("persist_version")
    if pv == PERSIST_VERSION:
        saved_title = str(loaded.get("recipe_title") or "").strip()
        template_title = str(base.get("recipe_title") or "").strip()
        if not saved_title or saved_title != template_title:
            # Server template (e.g. user applied a new dish in the web UI) must win.
            # Do not resurrect an older recipe from disk when titles differ.
            if saved_title and template_title and saved_title != template_title:
                logger.info(
                    "Skip v2 progress merge: saved recipe %r != current template %r",
                    saved_title,
                    template_title,
                )
            return
        title = saved_title
        labels_raw = loaded.get("step_labels")
        if not isinstance(labels_raw, list) or not labels_raw:
            return
        labels = [str(x).strip() for x in labels_raw if str(x).strip()]
        if not labels:
            return
        base["recipe_title"] = title
        base["step_labels"] = labels
        ings = loaded.get("ingredients")
        base["ingredients"] = (
            [str(x) for x in ings if str(x).strip()]
            if isinstance(ings, list)
            else []
        )
        sd = loaded.get("steps_detail")
        base["steps_detail"] = (
            copy.deepcopy(sd) if isinstance(sd, list) and sd else []
        )
        idx = int(loaded.get("current_step_index") or 0)
        n = len(labels)
        base["current_step_index"] = max(0, min(idx, n - 1))
        return
    # Legacy file: recipe_title + current_step_index + step_count only
    saved_title = str(loaded.get("recipe_title") or "").strip()
    template_title = str(base.get("recipe_title") or "").strip()
    if saved_title and saved_title == template_title:
        n = len(base.get("step_labels") or [])
        want = int(loaded.get("current_step_index") or 0)
        if n > 0:
            base["current_step_index"] = max(0, min(want, n - 1))


def load_progress(user_id: str) -> dict[str, Any] | None:
    path = _safe_user_file(user_id)
    if path is None or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return None
        return data
    except Exception:
        logger.warning("Failed to load progress for user_id=%s", user_id[:16])
        return None


def save_progress(user_id: str, state: dict[str, Any]) -> None:
    path = _safe_user_file(user_id)
    if path is None:
        return
    try:
        labels = list(state.get("step_labels") or [])
        detail = state.get("steps_detail") or []
        if not isinstance(detail, list):
            detail = []
        payload = {
            "persist_version": PERSIST_VERSION,
            "recipe_title": state.get("recipe_title"),
            "current_step_index": int(state.get("current_step_index") or 0),
            "step_labels": labels,
            "ingredients": list(state.get("ingredients") or []),
            "steps_detail": copy.deepcopy(detail),
            "step_count": len(labels),
            "updated_at": time.time(),
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        logger.exception("save_progress failed user_id=%s", user_id[:16])
