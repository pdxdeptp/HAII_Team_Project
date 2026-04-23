"""GET /api/cooking/user/{user_id}/sessions"""

from __future__ import annotations

from fastapi.testclient import TestClient

from cooking_agent import session_store
from main import app


def test_user_sessions_lists_bound_active() -> None:
    session_store.clear_all_sessions_for_tests()
    try:
        session_store.bind_webrtc_to_user("webrtc-user-sess-1", "user-alice")
        session_store.ensure_session("webrtc-user-sess-1")
        c = TestClient(app)
        r = c.get("/api/cooking/user/user-alice/sessions")
        assert r.status_code == 200
        assert r.json()["webrtc_ids"] == ["webrtc-user-sess-1"]
    finally:
        session_store.release_session("webrtc-user-sess-1")
        session_store.clear_all_sessions_for_tests()


def test_user_sessions_empty_after_release() -> None:
    session_store.clear_all_sessions_for_tests()
    session_store.bind_webrtc_to_user("webrtc-tmp", "user-bob")
    session_store.ensure_session("webrtc-tmp")
    session_store.release_session("webrtc-tmp")
    c = TestClient(app)
    r = c.get("/api/cooking/user/user-bob/sessions")
    assert r.status_code == 200
    assert r.json()["webrtc_ids"] == []
