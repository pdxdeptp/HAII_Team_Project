"""TDD: pure audio helpers used by the Gemini Live passthrough handler."""

from __future__ import annotations

import numpy as np
import pytest

from audio_utils import int16_pcm_mono_resample, pcm_mime_sample_rate


def test_int16_pcm_mono_resample_identity() -> None:
    x = np.array([0, 1000, -2000], dtype=np.int16)
    y = int16_pcm_mono_resample(x, 16000, 16000)
    assert y.dtype == np.int16
    np.testing.assert_array_equal(y, x)


def test_int16_pcm_mono_resample_halves_length_48k_to_24k() -> None:
    x = np.sin(np.linspace(0, 4 * np.pi, 480)).astype(np.float32) * 8000
    xi = x.astype(np.int16)
    y = int16_pcm_mono_resample(xi, 48000, 24000)
    assert abs(len(y) - 240) <= 2


def test_pcm_mime_sample_rate_parses_rate() -> None:
    assert pcm_mime_sample_rate("audio/pcm;rate=16000") == 16000
    assert pcm_mime_sample_rate(None) == 24000
