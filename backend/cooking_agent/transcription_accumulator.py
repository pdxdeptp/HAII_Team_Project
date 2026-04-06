"""Accumulate Gemini Live `input_transcription` chunks until `finished`."""

from __future__ import annotations

from typing import Any


def drain_transcription_holder(latest_text_holder: list[str]) -> str | None:
    """
    Take any pending text the API left without ``finished=True``.

    Some Live models stream ``input_transcription`` / ``output_transcription`` with
    incremental ``text`` but never set ``finished``; we flush on ``turn_complete``.
    """
    t = (latest_text_holder[0] or "").strip()
    latest_text_holder[0] = ""
    return t or None


def feed_transcription_chunk(
    latest_text_holder: list[str],
    transcription: Any,
) -> str | None:
    """
    Live API may send `text` repeatedly; `finished=True` ends the segment.

    Returns finalized transcript to process, or None.
    """
    text = getattr(transcription, "text", None)
    if text is not None:
        latest_text_holder[0] = text
    finished = bool(getattr(transcription, "finished", False))
    if not finished:
        return None
    out = (latest_text_holder[0] or "").strip()
    latest_text_holder[0] = ""
    return out or None


def feed_input_transcription(
    latest_text_holder: list[str],
    transcription: Any,
) -> str | None:
    """Alias for Gemini Live input_transcription / output_transcription chunks."""
    return feed_transcription_chunk(latest_text_holder, transcription)
