from __future__ import annotations

import pytest

from cooking_agent import persistence, recipe_store, session_store


def test_ensure_release_roundtrip() -> None:
    sid = "test-session-uuid-001"
    a = session_store.ensure_session(sid)
    b = session_store.ensure_session(sid)
    assert a is b
    assert a["recipe_title"]
    session_store.release_session(sid)
    assert session_store.get_snapshot(sid) is None


def test_list_ids() -> None:
    session_store.ensure_session("a")
    session_store.ensure_session("b")
    ids = set(session_store.list_session_ids())
    assert "a" in ids and "b" in ids
    session_store.release_session("a")
    session_store.release_session("b")


def test_bind_restores_saved_step(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setenv("COOKING_PERSIST_DIR", str(tmp_path))
    recipe_store.reset_to_builtin_demo()
    title = recipe_store.get_recipe_template()["recipe_title"]
    uid = "test-user-restore"
    persistence.save_progress(
        uid,
        {
            "recipe_title": title,
            "current_step_index": 2,
            "step_labels": recipe_store.get_recipe_template()["step_labels"],
        },
    )
    wid = "webrtc-restore-1"
    session_store.bind_webrtc_to_user(wid, uid)
    s = session_store.ensure_session(wid)
    assert s["current_step_index"] == 2
    session_store.release_session(wid)
