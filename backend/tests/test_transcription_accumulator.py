from types import SimpleNamespace

from cooking_agent.transcription_accumulator import (
    drain_transcription_holder,
    feed_input_transcription,
)


def test_accumulator_emits_on_finished() -> None:
    buf = [""]
    assert feed_input_transcription(buf, SimpleNamespace(text="你好", finished=False)) is None
    assert feed_input_transcription(buf, SimpleNamespace(text="你好世界", finished=True)) == "你好世界"


def test_accumulator_clears_after_finished() -> None:
    buf = [""]
    feed_input_transcription(buf, SimpleNamespace(text="a", finished=True))
    assert buf[0] == ""
    assert feed_input_transcription(buf, SimpleNamespace(text="b", finished=False)) is None


def test_drain_flushes_without_finished() -> None:
    buf = [""]
    feed_input_transcription(buf, SimpleNamespace(text="未收尾", finished=False))
    assert drain_transcription_holder(buf) == "未收尾"
    assert buf[0] == ""
    assert drain_transcription_holder(buf) is None


def test_drain_empty_after_proper_finished() -> None:
    buf = [""]
    feed_input_transcription(buf, SimpleNamespace(text="完", finished=True))
    assert drain_transcription_holder(buf) is None
