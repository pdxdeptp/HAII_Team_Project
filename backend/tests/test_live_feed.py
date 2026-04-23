from __future__ import annotations

from fastapi.testclient import TestClient

from cooking_agent import session_store
from main import app


def test_live_feed_ok_after_bind() -> None:
    c = TestClient(app)
    wid = "live-feed-test-wid"
    r = c.post(
        "/api/cooking/bind",
        json={"webrtc_id": wid, "user_id": "u1"},
    )
    assert r.status_code == 200
    r2 = c.get(f"/api/cooking/session/{wid}/live-feed")
    assert r2.status_code == 200
    data = r2.json()
    assert data.get("partial_input_transcript") == ""
    assert data.get("input_transcript_finals") == []
    assert data.get("partial_model_transcript") == ""
    assert data.get("model_transcript_finals") == []
    assert data.get("injected_texts") == []
    assert data.get("runs") == []
    assert "node_order" in data
    session_store.release_session(wid)


def test_live_feed_transcript_and_graph() -> None:
    wid = "live-feed-tx-graph"
    session_store.ensure_session(wid)
    try:
        session_store.set_transcript_partial(wid, "正在说")
        session_store.push_transcript_final(wid, "你好")
        session_store.set_model_transcript_partial(wid, "您好")
        session_store.push_model_transcript_final(wid, "您好，我在")
        session_store.push_injected_text(wid, "[菜谱状态] 测试")
        session_store.append_graph_run(
            wid,
            {
                "user_text": "你好",
                "trace": [{"node": "track_progress", "delta": {}, "delta_empty": True}],
                "summary": ["x"],
                "final_state": {},
            },
        )
        c = TestClient(app)
        r = c.get(
            f"/api/cooking/session/{wid}/live-feed"
            "?after_graph_seq=0&after_input_tx_seq=0&after_model_tx_seq=0&after_injected_seq=0"
        )
        assert r.status_code == 200
        d = r.json()
        assert d["partial_input_transcript"] == ""
        assert len(d["input_transcript_finals"]) == 1
        assert d["input_transcript_finals"][0]["text"] == "你好"
        assert len(d["model_transcript_finals"]) == 1
        assert d["model_transcript_finals"][0]["text"] == "您好，我在"
        assert d["model_transcript_finals"][0].get("source") == "output_transcription"
        assert len(d["injected_texts"]) == 1
        assert "[菜谱状态]" in d["injected_texts"][0]["text"]
        assert len(d["runs"]) == 1
        r2 = c.get(
            f"/api/cooking/session/{wid}/live-feed"
            f"?after_graph_seq={d['last_seq']}"
            f"&after_input_tx_seq={d['input_transcript_last_seq']}"
            f"&after_model_tx_seq={d['model_transcript_last_seq']}"
            f"&after_injected_seq={d['injected_last_seq']}"
        )
        d2 = r2.json()
        assert d2["runs"] == []
        assert d2["input_transcript_finals"] == []
        assert d2["model_transcript_finals"] == []
        assert d2["injected_texts"] == []
    finally:
        session_store.release_session(wid)
