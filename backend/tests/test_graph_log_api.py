from __future__ import annotations

from fastapi.testclient import TestClient

from cooking_agent import session_store
from main import app


def test_graph_log_404_without_session() -> None:
    c = TestClient(app)
    r = c.get("/api/cooking/session/nonexistent-webrtc/graph-log")
    assert r.status_code == 404


def test_graph_log_returns_runs_after_append() -> None:
    wid = "test-graph-log-webrtc"
    session_store.ensure_session(wid)
    try:
        session_store.append_graph_run(
            wid,
            {
                "user_text": "下一步",
                "trace": [{"node": "track_progress", "delta": {}, "delta_empty": True}],
                "summary": ["test"],
                "final_state": {"current_step_index": 1},
            },
        )
        c = TestClient(app)
        r = c.get(f"/api/cooking/session/{wid}/graph-log?after_seq=0")
        assert r.status_code == 200
        data = r.json()
        assert "runs" in data
        assert data["last_seq"] >= 1
        assert len(data["runs"]) >= 1
        assert data["runs"][-1]["user_text"] == "下一步"
        assert "node_order" in data
        r2 = c.get(f"/api/cooking/session/{wid}/graph-log?after_seq={data['last_seq']}")
        assert r2.status_code == 200
        assert r2.json()["runs"] == []
    finally:
        session_store.release_session(wid)
