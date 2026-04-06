"""Uplink voice gate for audio_stream_end scheduling (GeminiLivePassthroughHandler)."""

from __future__ import annotations

import time

import numpy as np
import pytest

from gemini_live_handler import GeminiLivePassthroughHandler


def _mono_int16(n: int, amp: int) -> np.ndarray:
    return np.full(n, amp, dtype=np.int16)


@pytest.fixture
def handler(monkeypatch: pytest.MonkeyPatch) -> GeminiLivePassthroughHandler:
    monkeypatch.setenv("GEMINI_LIVE_ACTIVITY_RMS", "500")
    monkeypatch.setenv("GEMINI_LIVE_ACTIVITY_PEAK", "800")
    monkeypatch.setenv("GEMINI_LIVE_VOICE_HANGOVER_MS", "0")
    return GeminiLivePassthroughHandler(cooking_enabled=False)


def test_peak_triggers_when_rms_below_threshold(
    handler: GeminiLivePassthroughHandler,
) -> None:
    """Single-sample spike: low RMS but high peak (word onset)."""
    n = 480
    buf = np.zeros(n, dtype=np.int16)
    buf[n // 2] = 2000
    assert handler._frame_has_voice_activity((48_000, buf)) is True


def test_quiet_frame_not_voice(handler: GeminiLivePassthroughHandler) -> None:
    buf = np.zeros(480, dtype=np.int16)
    buf[:] = 40
    assert handler._frame_has_voice_activity((48_000, buf)) is False


def test_float_audio_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_LIVE_ACTIVITY_RMS_FLOAT", "0.02")
    monkeypatch.setenv("GEMINI_LIVE_ACTIVITY_PEAK_FLOAT", "0.08")
    h = GeminiLivePassthroughHandler(cooking_enabled=False)
    buf = np.full(240, 0.025, dtype=np.float32)
    assert h._frame_has_voice_activity((48_000, buf)) is True


def test_hangover_extends_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mirrors receive(): within hangover, quiet frames still refresh stream_end timer."""
    monkeypatch.setenv("GEMINI_LIVE_ACTIVITY_RMS", "500")
    monkeypatch.setenv("GEMINI_LIVE_ACTIVITY_PEAK", "2000")
    monkeypatch.setenv("GEMINI_LIVE_VOICE_HANGOVER_MS", "500")
    h = GeminiLivePassthroughHandler(cooking_enabled=False)

    quiet = np.zeros(480, dtype=np.int16)
    quiet[:] = 5
    assert h._frame_has_voice_activity((48_000, quiet)) is False

    h._last_voice_gate_mono = time.monotonic()
    now = time.monotonic()
    loud = h._frame_has_voice_activity((48_000, quiet))
    hang = h._voice_hangover_sec
    voice_gate = loud or (hang > 0.0 and (now - h._last_voice_gate_mono) < hang)
    assert voice_gate is True
