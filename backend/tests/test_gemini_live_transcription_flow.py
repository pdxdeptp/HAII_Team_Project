"""
Gemini Live transcription path: mock API shapes + optional real-audio integration.

Integration test reads ``tests/test_output.wav`` (48 kHz), feeds the handler like WebRTC,
and asserts transcripts or JSONL audit lines appear. Skips without API key.
"""

from __future__ import annotations

import asyncio
import os
import secrets
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from dotenv import load_dotenv
from google.genai import types

from cooking_agent import session_store
from gemini_live_handler import GeminiLivePassthroughHandler

BACKEND_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture
def _load_dotenv() -> None:
    load_dotenv(BACKEND_DIR / ".env")


@pytest.mark.asyncio
async def test_turn_complete_drains_pending_without_finished_flag() -> None:
    """Mimics Live models that stream transcription.text but omit finished=True."""
    wid = "mock-live-turn-" + secrets.token_hex(4)
    session_store.ensure_session(wid)
    h = GeminiLivePassthroughHandler()
    h._webrtc_id = wid
    h._cooking_enabled = True
    h._cooking_graph = None

    msg = types.LiveServerMessage(
        server_content=types.LiveServerContent(
            input_transcription=types.Transcription(
                text="用户测试句子", finished=False
            ),
            output_transcription=types.Transcription(
                text="模型回复文字", finished=False
            ),
            turn_complete=True,
        ),
    )
    await h._process_live_server_message(msg)

    feed = session_store.fetch_live_feed(wid, 0, 0, 0, 0)
    assert feed is not None
    assert len(feed["input_transcript_finals"]) == 1
    assert feed["input_transcript_finals"][0]["text"] == "用户测试句子"
    assert len(feed["model_transcript_finals"]) == 1
    assert feed["model_transcript_finals"][0]["text"] == "模型回复文字"
    session_store.release_session(wid)


@pytest.mark.asyncio
async def test_finished_true_still_works_no_double_drain() -> None:
    wid = "mock-live-finish-" + secrets.token_hex(4)
    session_store.ensure_session(wid)
    h = GeminiLivePassthroughHandler()
    h._webrtc_id = wid
    h._cooking_enabled = True
    h._cooking_graph = None

    msg = types.LiveServerMessage(
        server_content=types.LiveServerContent(
            input_transcription=types.Transcription(text="一次性", finished=True),
            turn_complete=True,
        ),
    )
    await h._process_live_server_message(msg)

    feed = session_store.fetch_live_feed(wid, 0, 0, 0, 0)
    assert feed is not None
    finals = feed["input_transcript_finals"]
    texts = [r["text"] for r in finals]
    assert texts.count("一次性") == 1
    session_store.release_session(wid)


@pytest.mark.asyncio
async def test_real_gemini_from_wav_yields_transcripts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    _load_dotenv: None,
) -> None:
    if not (
        os.environ.get("GEMINI_API_KEY", "").strip()
        or os.environ.get("GOOGLE_API_KEY", "").strip()
    ):
        pytest.skip("GEMINI_API_KEY / GOOGLE_API_KEY not set")

    monkeypatch.setenv("COOKING_LIVE_LOG_DIR", str(tmp_path))

    wav_path = Path(__file__).resolve().parent / "test_output.wav"
    if not wav_path.is_file():
        pytest.skip(f"missing audio fixture {wav_path}")

    wid = "pytest-wav-" + secrets.token_hex(4)
    h = GeminiLivePassthroughHandler()
    h.bind_client_webrtc_id(wid)

    async with asyncio.timeout(120):
        await h.start_up()
        try:
            data, sr = sf.read(str(wav_path), dtype="int16")
            if data.ndim > 1:
                data = data.mean(axis=1).astype(np.int16)

            frame_samples = 1920
            for i in range(0, len(data), frame_samples):
                chunk = data[i : i + frame_samples]
                if len(chunk) < frame_samples:
                    chunk = np.pad(chunk, (0, frame_samples - len(chunk)))
                await h.receive((int(sr), chunk))

            for _ in range(300):
                await h.emit()

            await asyncio.sleep(12)

            snap = session_store.fetch_live_feed(wid, 0, 0, 0, 0)
            assert snap is not None
            any_in = len(snap["input_transcript_finals"]) > 0
            any_model = len(snap["model_transcript_finals"]) > 0
            jsonl = list(tmp_path.glob("cooking_live_*.jsonl"))
            jsonl_ok = bool(jsonl) and jsonl[0].stat().st_size > 20

            assert any_in or any_model or jsonl_ok, (
                "After WAV uplink + wait: expected input/model transcript rows, "
                f"or non-empty JSONL. in={snap['input_transcript_finals']!r} "
                f"model={snap['model_transcript_finals']!r} "
                f"partial_in={snap['partial_input_transcript']!r} "
                f"partial_model={snap['partial_model_transcript']!r} jsonl={jsonl!r}"
            )
        finally:
            await h.shutdown()
            session_store.release_session(wid)
