"""Small audio helpers for the FastRTC ↔ Gemini Live PCM bridge (testable, no I/O)."""

from __future__ import annotations

import numpy as np


def int16_pcm_mono_resample(
    samples_int16: np.ndarray,
    orig_sr: int,
    target_sr: int,
) -> np.ndarray:
    """Resample mono int16 PCM using linear interpolation (lightweight, no librosa in tests)."""
    if orig_sr == target_sr:
        return samples_int16.astype(np.int16, copy=False)
    x = np.arange(len(samples_int16), dtype=np.float64)
    new_len = max(1, int(round(len(samples_int16) * target_sr / orig_sr)))
    x_new = np.linspace(0, len(samples_int16) - 1, num=new_len)
    y = np.interp(x_new, x, samples_int16.astype(np.float64))
    return np.clip(np.round(y), -32768, 32767).astype(np.int16)


def pcm_mime_sample_rate(mime_type: str | None, default: int = 24000) -> int:
    if not mime_type:
        return default
    for part in mime_type.split(";"):
        part = part.strip().lower()
        if part.startswith("rate="):
            try:
                return int(part.split("=", 1)[1].strip())
            except ValueError:
                return default
    return default
