from __future__ import annotations

from pathlib import Path

import pytest

from cooking_agent import live_file_logger


def test_live_file_logger_writes_jsonl(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("COOKING_LIVE_LOG_DIR", str(tmp_path))
    live_file_logger.log_transcript_final(webrtc_id="w1", text="你好")
    live_file_logger.log_graph_run(
        webrtc_id="w1",
        user_text="你好",
        trace=[{"node": "n1", "delta": {}, "delta_empty": True}],
    )
    files = list(tmp_path.glob("cooking_live_*.jsonl"))
    assert len(files) == 1
    lines = files[0].read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    assert "transcript_final" in lines[0]
    assert "graph_run" in lines[1]


def test_log_destination_hint_respects_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("COOKING_LIVE_LOG_DIR", str(tmp_path))
    hint = live_file_logger.log_destination_hint()
    assert str(tmp_path.resolve()) in hint
    assert "cooking_live_" in hint and ".jsonl" in hint


def test_log_session_start_and_model_source(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("COOKING_LIVE_LOG_DIR", str(tmp_path))
    live_file_logger.log_session_start(webrtc_id="w1", model="m1")
    live_file_logger.log_model_transcript_final(
        webrtc_id="w1", text="hi", source="model_turn"
    )
    files = list(tmp_path.glob("cooking_live_*.jsonl"))
    lines = files[0].read_text(encoding="utf-8").strip().splitlines()
    assert "session_start" in lines[0] and "m1" in lines[0]
    assert "model_transcript_final" in lines[1] and "model_turn" in lines[1]
