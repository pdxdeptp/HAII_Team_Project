"""
FastRTC AsyncStreamHandler: forwards inbound audio to Gemini Multimodal Live, streams model audio back.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import logging
import os
import re
import time
from typing import Any

import librosa
import numpy as np
from fastrtc import AsyncStreamHandler
from google import genai
from google.genai import types
from langchain_core.runnables import RunnableConfig

from audio_utils import int16_pcm_mono_resample, pcm_mime_sample_rate
from cooking_agent.graph import get_compiled_cooking_graph
from cooking_agent.graph_trace import astream_merge_state, package_run_for_client
from cooking_agent.live_native_tools import (
    apply_tool_calls_sequential,
    live_native_tools_enabled,
    live_tool_google_tools,
)
from cooking_agent.slow_track_router import (
    classify_needs_slow_track_async,
    keyword_needs_slow_track_partial,
    slow_path_gate_enabled,
)
from cooking_agent.tool_call_router import maybe_route_tools_via_llm, tool_router_enabled
from cooking_agent import live_file_logger
from cooking_agent import session_store
from cooking_agent import persistence
from cooking_agent.prompts import (
    build_cooking_system_prompt,
    format_error_hint_message,
    format_recipe_change_sync_message,
    format_slow_track_hold_message,
    format_step_context_message,
    format_tool_tip_message,
)
from cooking_agent.transcription_accumulator import (
    drain_transcription_holder,
    feed_transcription_chunk,
)

logger = logging.getLogger(__name__)


def _live_ui_locale(webrtc_id: str | None) -> str | None:
    if not webrtc_id:
        return None
    return session_store.get_ui_locale(webrtc_id)


# Phase 1 minimal system prompt (no recipe / LangGraph).
DEFAULT_SYSTEM_PROMPT = (
    "You are a test assistant. Reply in the **same language the user uses**. "
    "Echo or greet briefly—no long explanations."
)

# Override with GEMINI_LIVE_MODEL in .env if this preview id changes.
DEFAULT_LIVE_MODEL = "gemini-2.5-flash-native-audio-preview-12-2025"

# Set COOKING_LIVE_AGENT=0 to disable transcription + LangGraph (Phase 1–style passthrough).
def _env_bool(name: str, default: bool) -> bool:
    v = os.environ.get(name, "").strip().lower()
    if not v:
        return default
    return v in ("1", "true", "yes", "on")


GEMINI_INPUT_SAMPLE_RATE = 16_000
# Native audio output is typically 24 kHz PCM from Live API; keep FastRTC happy (multiple of 50).
GEMINI_OUTPUT_SAMPLE_RATE = 24_000


def _live_audio_transcription_config(env_var: str) -> types.AudioTranscriptionConfig:
    """
    Enable Live audio transcription. Language hints:

    - ``auto`` / empty: model-detect (``AudioTranscriptionConfig()``).
    - BCP-47 list: only honored on **Vertex AI**; the Gemini Developer API
      (API key / AI Studio) rejects ``language_codes`` in the current SDK
      (``_AudioTranscriptionConfig_to_mldev``), so we send an empty config there.

    Default env value is still zh-CN for documentation; on API-key clients it
    falls back to auto-detect unless you set ``GOOGLE_GENAI_USE_VERTEXAI=true``.
    """
    raw = os.environ.get(env_var, "zh-CN").strip()
    if not raw or raw.lower() in ("auto", "detect"):
        return types.AudioTranscriptionConfig()

    vertex = (os.environ.get("GOOGLE_GENAI_USE_VERTEXAI") or "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )
    if not vertex:
        return types.AudioTranscriptionConfig()

    parts = [p.strip() for p in re.split(r"[;,]", raw) if p.strip()]
    return types.AudioTranscriptionConfig(language_codes=parts or ["zh-CN"])


def _resolve_webrtc_id() -> str:
    try:
        from fastrtc.utils import current_context

        ctx = current_context.get()
        if ctx is not None and getattr(ctx, "webrtc_id", None):
            return str(ctx.webrtc_id)
    except Exception:
        pass
    import secrets

    return f"offline-{secrets.token_hex(6)}"


def _normalize_inline_bytes(data: object) -> bytes:
    if data is None:
        return b""
    if isinstance(data, (bytes, bytearray, memoryview)):
        return bytes(data)
    if isinstance(data, str):
        try:
            return base64.b64decode(data)
        except Exception:
            return b""
    return b""


class GeminiLivePassthroughHandler(AsyncStreamHandler):
    """Per-WebRTC-connection bridge: uplink PCM → Gemini Live, downlink PCM → FastRTC."""

    def __init__(
        self,
        *,
        system_prompt: str | None = None,
        model: str | None = None,
        cooking_enabled: bool | None = None,
    ) -> None:
        super().__init__(
            expected_layout="mono",
            input_sample_rate=48_000,
            output_sample_rate=GEMINI_OUTPUT_SAMPLE_RATE,
        )
        if cooking_enabled is None:
            cooking_enabled = _env_bool("COOKING_LIVE_AGENT", True)
        self._cooking_enabled = cooking_enabled
        self._initial_system_prompt = system_prompt
        self._system_prompt = (
            system_prompt if system_prompt is not None else DEFAULT_SYSTEM_PROMPT
        )
        self._model = model or os.environ.get(
            "GEMINI_LIVE_MODEL", DEFAULT_LIVE_MODEL
        )
        self._session: Any = None
        self._connect_cm: Any = None
        self._recv_task: asyncio.Task[None] | None = None
        self._closing = asyncio.Event()
        self._send_lock = asyncio.Lock()
        self._out_buf = bytearray()
        self._out_buf_lock = asyncio.Lock()
        self._detected_output_sr: int | None = None
        self._session_ready = asyncio.Event()
        self._idle_end_seconds = float(
            os.environ.get("GEMINI_LIVE_IDLE_END_SEC", "0.45")
        )
        self._idle_end_task: asyncio.Task[None] | None = None
        self._uplink_activity_rms = float(
            os.environ.get("GEMINI_LIVE_ACTIVITY_RMS", "100")
        )
        # int16: any sample above this counts as speech (catches plosives / word onsets)
        self._uplink_activity_peak = float(
            os.environ.get("GEMINI_LIVE_ACTIVITY_PEAK", "280")
        )
        self._voice_hangover_sec = (
            float(os.environ.get("GEMINI_LIVE_VOICE_HANGOVER_MS", "120")) / 1000.0
        )
        self._last_voice_gate_mono = 0.0
        # If uplink is float32 [-1,1] (non-WebRTC paths)
        self._uplink_activity_rms_float = float(
            os.environ.get("GEMINI_LIVE_ACTIVITY_RMS_FLOAT", "0.006")
        )
        self._uplink_activity_peak_float = float(
            os.environ.get("GEMINI_LIVE_ACTIVITY_PEAK_FLOAT", "0.035")
        )
        self._cooking_graph: Any = None
        self._cooking_state: dict[str, Any] = {}
        self._cooking_lock = asyncio.Lock()
        self._input_tx_holder: list[str] = [""]
        self._output_tx_holder: list[str] = [""]
        self._last_tx_text = ""
        self._last_tx_at = 0.0
        self._webrtc_id: str | None = None
        # From FastAPI offer body (CookingWebRtcStream); avoids ContextVar desync in start_up.
        self._client_webrtc_id: str | None = None
        # Slow-path filler: one [慢轨] line per user turn; partial transcript debounce
        self._slow_hold_sent_turn: bool = False
        self._slow_hold_debounce_task: asyncio.Task[None] | None = None

    def bind_client_webrtc_id(self, webrtc_id: str) -> None:
        w = (webrtc_id or "").strip()
        self._client_webrtc_id = w or None

    def copy(self) -> GeminiLivePassthroughHandler:
        return GeminiLivePassthroughHandler(
            system_prompt=self._initial_system_prompt,
            model=self._model,
            cooking_enabled=self._cooking_enabled,
        )

    def _cancel_slow_hold_debounce(self) -> None:
        t = self._slow_hold_debounce_task
        if t is not None and not t.done():
            t.cancel()
        self._slow_hold_debounce_task = None

    def _schedule_partial_slow_hold_probe(self) -> None:
        if (
            not self._cooking_enabled
            or live_native_tools_enabled()
            or not tool_router_enabled(None)
            or not slow_path_gate_enabled()
        ):
            return
        if self._slow_hold_sent_turn:
            return
        self._cancel_slow_hold_debounce()
        self._slow_hold_debounce_task = asyncio.create_task(
            self._run_partial_slow_hold_after_pause()
        )

    async def _run_partial_slow_hold_after_pause(self) -> None:
        try:
            delay = float(os.environ.get("COOKING_SLOW_PARTIAL_DEBOUNCE_SEC", "0.15"))
            await asyncio.sleep(delay)
            if self._closing.is_set() or self._slow_hold_sent_turn:
                return
            if self._session is None:
                return
            async with self._cooking_lock:
                partial = (self._input_tx_holder[0] or "").strip()
            min_chars = int(os.environ.get("COOKING_SLOW_PARTIAL_MIN_CHARS", "8"))
            if len(partial) < min_chars:
                return
            if not keyword_needs_slow_track_partial(partial):
                return
            await self._send_slow_track_hold(partial)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Partial slow-track hold probe failed")

    async def _send_slow_track_hold(self, user_snippet: str) -> None:
        if self._slow_hold_sent_turn or self._session is None or self._closing.is_set():
            return
        msg = format_slow_track_hold_message(user_snippet)
        if not msg:
            return
        try:
            async with self._send_lock:
                await self._session.send_realtime_input(text=msg)
            self._slow_hold_sent_turn = True
            if self._webrtc_id:
                session_store.push_injected_text(self._webrtc_id, msg)
            logger.info("Sent [慢轨] hold before slow path (snippet len=%d)", len(user_snippet))
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("send_realtime_input [慢轨] failed")

    async def _handle_native_live_tool_call(self, tc: Any) -> None:
        """Execute Live API tool_call frames and reply with send_tool_response."""
        fcs = getattr(tc, "function_calls", None) or []
        if not fcs:
            return
        calls: list[tuple[str, dict[str, Any], str | None]] = []
        for fc in fcs:
            name = (getattr(fc, "name", None) or "").strip()
            raw = getattr(fc, "args", None)
            args = dict(raw) if isinstance(raw, dict) else {}
            cid = getattr(fc, "id", None)
            cid_str = cid if isinstance(cid, str) and cid.strip() else None
            if name:
                calls.append((name, args, cid_str))
        if not calls:
            return

        merged_delta: dict[str, Any] = {}
        responses: list[Any] = []
        try:
            async with self._cooking_lock:
                merged_delta, responses = apply_tool_calls_sequential(
                    self._cooking_state, calls
                )
                if merged_delta:
                    self._cooking_state.update(merged_delta)
                self._system_prompt = build_cooking_system_prompt(
                    self._cooking_state,
                    ui_locale=_live_ui_locale(self._webrtc_id),
                )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Live native tool execution failed")
            return

        logger.info(
            "Live native tools executed names=%s delta_keys=%s response_n=%d",
            [c[0] for c in calls],
            sorted(merged_delta.keys()) if merged_delta else [],
            len(responses),
        )

        if responses and self._session is not None:
            try:
                async with self._send_lock:
                    await self._session.send_tool_response(function_responses=responses)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("send_tool_response failed")

        if (
            _env_bool("COOKING_LIVE_TOOL_PUSH_SYNC", False)
            and merged_delta
            and self._session is not None
            and not self._closing.is_set()
        ):
            try:
                async with self._cooking_lock:
                    snap = dict(self._cooking_state)
                msg_out = ""
                if "recipe_title" in merged_delta or "step_labels" in merged_delta:
                    msg_out = format_recipe_change_sync_message(snap)
                elif "current_step_index" in merged_delta:
                    msg_out = format_step_context_message(snap)
                if msg_out:
                    async with self._send_lock:
                        await self._session.send_realtime_input(text=msg_out)
                    if self._webrtc_id:
                        session_store.push_injected_text(self._webrtc_id, msg_out)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("COOKING_LIVE_TOOL_PUSH_SYNC send failed")

        uid = (
            session_store.get_bound_user_id(self._webrtc_id or "")
            if self._webrtc_id
            else None
        )
        if uid and merged_delta:
            try:
                async with self._cooking_lock:
                    persistence.save_progress(uid, self._cooking_state)
            except Exception:
                logger.exception("save_progress after live tool failed")

    async def start_up(self) -> None:
        api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get(
            "GOOGLE_API_KEY"
        )
        if not api_key:
            raise RuntimeError(
                "Missing GEMINI_API_KEY (or GOOGLE_API_KEY) in environment / .env"
            )

        client = genai.Client(api_key=api_key)
        if self._cooking_enabled:
            self._webrtc_id = self._client_webrtc_id or _resolve_webrtc_id()
            if self._client_webrtc_id and self._webrtc_id != self._client_webrtc_id:
                logger.warning(
                    "webrtc_id mismatch: client=%s resolved=%s",
                    self._client_webrtc_id[:24],
                    self._webrtc_id[:24],
                )
            self._cooking_state = session_store.ensure_session(self._webrtc_id)
            logger.info(
                "Cooking session webrtc_id=%s…",
                self._webrtc_id[:18] if self._webrtc_id else "?",
            )
            self._cooking_graph = get_compiled_cooking_graph()
            self._input_tx_holder = [""]
            self._output_tx_holder = [""]
            self._system_prompt = build_cooking_system_prompt(
                self._cooking_state,
                ui_locale=_live_ui_locale(self._webrtc_id),
            )
        else:
            self._cooking_graph = None
            self._cooking_state = {}
            if self._initial_system_prompt is not None:
                self._system_prompt = self._initial_system_prompt

        config_kw: dict[str, Any] = {
            "response_modalities": [types.Modality.AUDIO],
            "system_instruction": types.Content(
                parts=[types.Part(text=self._system_prompt)],
            ),
        }
        if self._cooking_enabled:
            config_kw["input_audio_transcription"] = _live_audio_transcription_config(
                "GEMINI_LIVE_INPUT_TX_LANG"
            )
        if _env_bool("GEMINI_LIVE_OUTPUT_TX", True):
            config_kw["output_audio_transcription"] = _live_audio_transcription_config(
                "GEMINI_LIVE_OUTPUT_TX_LANG"
            )
        if self._cooking_enabled and live_native_tools_enabled():
            config_kw["tools"] = live_tool_google_tools()

        config = types.LiveConnectConfig(**config_kw)
        self._connect_cm = client.aio.live.connect(
            model=self._model,
            config=config,
        )
        self._session = await self._connect_cm.__aenter__()
        if self._webrtc_id:
            live_file_logger.log_session_start(
                webrtc_id=self._webrtc_id, model=self._model
            )
        self._recv_task = asyncio.create_task(self._gemini_receive_loop())
        self._session_ready.set()
        logger.info("Gemini Live session started model=%s", self._model)

    async def shutdown(self) -> None:
        self._closing.set()
        self._cancel_slow_hold_debounce()
        if self._idle_end_task is not None:
            self._idle_end_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._idle_end_task
            self._idle_end_task = None
        if self._recv_task is not None:
            self._recv_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._recv_task
        if self._connect_cm is not None:
            await self._connect_cm.__aexit__(None, None, None)
            self._connect_cm = None
            self._session = None
        self._input_tx_holder = [""]
        self._output_tx_holder = [""]
        if self._cooking_enabled and self._webrtc_id:
            session_store.release_session(self._webrtc_id)
        self._webrtc_id = None
        logger.info("Gemini Live session closed")

    async def _append_output_pcm(self, data: bytes, mime_type: str | None) -> None:
        sr = pcm_mime_sample_rate(mime_type, GEMINI_OUTPUT_SAMPLE_RATE)
        if self._detected_output_sr is None:
            self._detected_output_sr = sr
        elif self._detected_output_sr != sr:
            logger.warning("Output sample rate changed %s -> %s", self._detected_output_sr, sr)
            self._detected_output_sr = sr
        async with self._out_buf_lock:
            self._out_buf.extend(data)
            # Avoid unbounded growth if client stops consuming.
            max_bytes = GEMINI_OUTPUT_SAMPLE_RATE * 2 * 30
            if len(self._out_buf) > max_bytes:
                del self._out_buf[: len(self._out_buf) - max_bytes]

    async def _process_live_server_message(self, msg: Any) -> None:
        got_audio = False
        had_output_tx_final = False
        sc = msg.server_content

        if getattr(msg, "tool_call_cancellation", None) is not None and self._webrtc_id:
            logger.info(
                "Live tool_call_cancellation ids=%s",
                getattr(msg.tool_call_cancellation, "ids", None),
            )

        tc = getattr(msg, "tool_call", None)
        if (
            tc is not None
            and self._cooking_enabled
            and live_native_tools_enabled()
            and self._session is not None
            and not self._closing.is_set()
        ):
            await self._handle_native_live_tool_call(tc)

        if msg.setup_complete is not None and self._webrtc_id:
            live_file_logger.log_turn_activity(
                webrtc_id=self._webrtc_id,
                live_setup_complete=True,
            )

        if sc and self._cooking_enabled and sc.input_transcription:
            tx_obj = sc.input_transcription
            raw_piece = getattr(tx_obj, "text", None)
            if raw_piece is not None and self._webrtc_id:
                session_store.set_transcript_partial(
                    self._webrtc_id,
                    str(raw_piece),
                )
            final_tx = feed_transcription_chunk(
                self._input_tx_holder,
                tx_obj,
            )
            if final_tx:
                self._cancel_slow_hold_debounce()
            elif raw_piece is not None and self._cooking_enabled:
                self._schedule_partial_slow_hold_probe()
            if final_tx and self._webrtc_id:
                session_store.push_transcript_final(
                    self._webrtc_id,
                    final_tx,
                )
            if final_tx:
                asyncio.create_task(
                    self._handle_cooking_transcript(final_tx),
                )
        if sc and self._cooking_enabled and sc.output_transcription:
            otx = sc.output_transcription
            o_piece = getattr(otx, "text", None)
            if o_piece is not None and self._webrtc_id:
                session_store.set_model_transcript_partial(
                    self._webrtc_id,
                    str(o_piece),
                )
            final_out = feed_transcription_chunk(
                self._output_tx_holder,
                otx,
            )
            if final_out and self._webrtc_id:
                had_output_tx_final = True
                session_store.push_model_transcript_final(
                    self._webrtc_id,
                    final_out,
                )
        if sc and sc.model_turn:
            for part in sc.model_turn.parts or []:
                if part.inline_data and part.inline_data.data:
                    mime = getattr(part.inline_data, "mime_type", None)
                    raw = _normalize_inline_bytes(part.inline_data.data)
                    if raw:
                        await self._append_output_pcm(raw, mime)
                        got_audio = True
        if not got_audio and msg.data:
            raw = _normalize_inline_bytes(msg.data)
            if raw:
                await self._append_output_pcm(raw, None)

        if (
            sc
            and sc.turn_complete
            and self._webrtc_id
            and self._cooking_enabled
        ):
            drained_in = drain_transcription_holder(self._input_tx_holder)
            if drained_in:
                session_store.push_transcript_final(self._webrtc_id, drained_in)
                asyncio.create_task(
                    self._handle_cooking_transcript(drained_in),
                )

            drained_out = drain_transcription_holder(self._output_tx_holder)
            if drained_out and not had_output_tx_final:
                had_output_tx_final = True
                session_store.push_model_transcript_final(
                    self._webrtc_id,
                    drained_out,
                )

            mt = (msg.text or "").strip()
            if mt and not had_output_tx_final:
                had_output_tx_final = True
                session_store.push_model_transcript_final(
                    self._webrtc_id,
                    mt,
                    source="model_turn",
                )

            live_file_logger.log_turn_activity(
                webrtc_id=self._webrtc_id,
                turn_complete=True,
                had_input_tx_chunk=bool(sc.input_transcription),
                had_output_tx_final=had_output_tx_final,
                model_turn_text_len=len(mt),
                had_model_audio=got_audio,
                drained_input_on_turn=bool(drained_in),
                drained_output_on_turn=bool(drained_out),
                interrupted=bool(sc.interrupted)
                if sc.interrupted is not None
                else None,
            )

    async def _gemini_receive_loop(self) -> None:
        assert self._session is not None
        try:
            while not self._closing.is_set():
                msg = await self._session._receive()  # noqa: SLF001
                await self._process_live_server_message(msg)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Gemini receive loop failed")

    async def _handle_cooking_transcript(self, text: str) -> None:
        if (
            not self._cooking_enabled
            or self._cooking_graph is None
            or self._closing.is_set()
        ):
            return
        text = text.strip()
        if not text:
            return
        now = time.monotonic()
        if text == self._last_tx_text and (now - self._last_tx_at) < 3.0:
            return
        self._last_tx_text = text
        self._last_tx_at = now

        try:
            hint = ""
            tag = ""
            snapshot_for_log: dict[str, Any] | None = None
            initial_for_trace: dict[str, Any] = {}
            trace: list[dict[str, Any]] = []
            async with self._cooking_lock:
                prev_idx = int(self._cooking_state.get("current_step_index") or 0)
                prev_title = (self._cooking_state.get("recipe_title") or "").strip()
                snapshot = dict(self._cooking_state)

            live_native = live_native_tools_enabled()
            needs_slow = False
            if not live_native and tool_router_enabled(None):
                if slow_path_gate_enabled():
                    needs_slow = await classify_needs_slow_track_async(text, snapshot)
                else:
                    needs_slow = True

            # Legacy: no gate → old filler before router (deprecated by [慢轨] when gate on)
            filler = (os.environ.get("COOKING_TOOL_ROUTER_FILLER_TEXT") or "").strip()
            if (
                not live_native
                and filler
                and tool_router_enabled(None)
                and not slow_path_gate_enabled()
                and self._session is not None
                and not self._closing.is_set()
            ):
                tip = format_tool_tip_message(filler)
                if tip:
                    try:
                        async with self._send_lock:
                            await self._session.send_realtime_input(text=tip)
                        if self._webrtc_id:
                            session_store.push_injected_text(self._webrtc_id, tip)
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        logger.exception("Tool router filler text send failed")

            if (
                not live_native
                and needs_slow
                and tool_router_enabled(None)
            ):
                if not self._slow_hold_sent_turn:
                    await self._send_slow_track_hold(text)
                llm_tool_delta = await maybe_route_tools_via_llm(text, snapshot)
            else:
                llm_tool_delta = {}

            router_checked = bool(
                not live_native
                and tool_router_enabled(None)
                and (not slow_path_gate_enabled() or needs_slow)
            )

            async with self._cooking_lock:
                if llm_tool_delta:
                    self._cooking_state.update(llm_tool_delta)
                initial_for_trace = {**self._cooking_state, "last_user_text": text}
                wid = (self._webrtc_id or "")[:128]
                lg_config: RunnableConfig = {
                    "tags": ["cooking-graph", "gemini-live"],
                    "metadata": {
                        "webrtc_id": wid,
                        "source": "gemini_live",
                        "llm_tool_router_checked": router_checked,
                        "llm_tool_router_hit": bool(llm_tool_delta),
                        "llm_tool_router_keys": sorted(llm_tool_delta.keys())
                        if llm_tool_delta
                        else [],
                        "slow_path_gate": slow_path_gate_enabled(),
                        "needs_slow_track": needs_slow,
                        "live_native_tools": live_native,
                    },
                    "run_name": "cooking-graph-gemini-live",
                }
                merged, trace = await astream_merge_state(
                    self._cooking_graph,
                    initial_for_trace,
                    config=lg_config,
                )
                self._cooking_state.update(merged)
                new_idx = int(self._cooking_state.get("current_step_index") or 0)
                new_title = (self._cooking_state.get("recipe_title") or "").strip()
                hint = (self._cooking_state.get("pending_model_hint") or "").strip()
                tag = (self._cooking_state.get("pending_hint_tag") or "").strip()
                snapshot_for_log = dict(self._cooking_state)

            if self._webrtc_id and snapshot_for_log is not None:
                session_store.append_graph_run(
                    self._webrtc_id,
                    package_run_for_client(
                        user_text=text,
                        trace=trace,
                        initial=initial_for_trace,
                        merged=snapshot_for_log,
                        llm_tool_delta=dict(llm_tool_delta) if llm_tool_delta else None,
                        tool_router_checked=router_checked,
                    ),
                )

            if self._session is None:
                return
            recipe_changed = bool(new_title) and new_title != prev_title
            if recipe_changed:
                self._system_prompt = build_cooking_system_prompt(
                    self._cooking_state,
                    ui_locale=_live_ui_locale(self._webrtc_id),
                )
            ctx = ""
            if recipe_changed:
                ctx = format_recipe_change_sync_message(self._cooking_state)
            elif new_idx != prev_idx:
                ctx = format_step_context_message(self._cooking_state)
            if hint or ctx:
                async with self._send_lock:
                    if hint:
                        msg = (
                            format_tool_tip_message(hint)
                            if tag == "tip"
                            else format_error_hint_message(hint)
                        )
                        if msg:
                            logger.info(
                                "Pushing %s hint to Live",
                                "tool/tip" if tag == "tip" else "mishap",
                            )
                            await self._session.send_realtime_input(text=msg)
                            if self._webrtc_id:
                                session_store.push_injected_text(self._webrtc_id, msg)
                    if ctx:
                        if recipe_changed:
                            logger.info(
                                "Recipe switched %r -> %r; pushing recipe sync to Live",
                                prev_title,
                                new_title,
                            )
                        else:
                            logger.info(
                                "Cooking step advanced %s -> %s; pushing context to Live",
                                prev_idx,
                                new_idx,
                            )
                        await self._session.send_realtime_input(text=ctx)
                        if self._webrtc_id:
                            session_store.push_injected_text(self._webrtc_id, ctx)
                async with self._cooking_lock:
                    self._cooking_state["pending_model_hint"] = ""
                    self._cooking_state["pending_hint_tag"] = ""
            uid = (
                session_store.get_bound_user_id(self._webrtc_id or "")
                if self._webrtc_id
                else None
            )
            if uid:
                async with self._cooking_lock:
                    persistence.save_progress(uid, self._cooking_state)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Cooking transcript / graph / context push failed")
        finally:
            self._slow_hold_sent_turn = False

    def _frame_has_voice_activity(self, frame: tuple[int, np.ndarray]) -> bool:
        _, audio = frame
        if audio.size == 0:
            return False
        if np.issubdtype(audio.dtype, np.floating):
            a = np.clip(audio.astype(np.float64, copy=False), -1.0, 1.0)
            if a.ndim > 1:
                a = a.mean(axis=0)
            rms = float(np.sqrt(np.mean(a * a)))
            peak = float(np.max(np.abs(a)))
            if self._uplink_activity_peak_float <= 0:
                return rms >= self._uplink_activity_rms_float
            return rms >= self._uplink_activity_rms_float or peak >= (
                self._uplink_activity_peak_float
            )

        a = audio.astype(np.float64, copy=False)
        if a.ndim > 1:
            a = a.mean(axis=0)
        rms = float(np.sqrt(np.mean(a * a)))
        peak = float(np.max(np.abs(a)))
        if self._uplink_activity_peak <= 0:
            return rms >= self._uplink_activity_rms
        return rms >= self._uplink_activity_rms or peak >= self._uplink_activity_peak

    def _to_gemini_pcm_bytes(self, frame: tuple[int, np.ndarray]) -> bytes:
        sample_rate, audio = frame
        if audio.ndim > 1:
            audio = audio.mean(axis=0)
        audio_i16 = audio.astype(np.int16, copy=False)
        if sample_rate != GEMINI_INPUT_SAMPLE_RATE:
            audio_i16 = int16_pcm_mono_resample(
                audio_i16, sample_rate, GEMINI_INPUT_SAMPLE_RATE
            )
        return audio_i16.tobytes()

    def _schedule_uplink_idle_stream_end(self) -> None:
        """After the last uplink frame, Gemini often waits for `audio_stream_end` to respond."""
        if self._idle_end_task is not None:
            self._idle_end_task.cancel()
        self._idle_end_task = asyncio.create_task(self._idle_then_send_stream_end())

    async def _idle_then_send_stream_end(self) -> None:
        try:
            await asyncio.sleep(self._idle_end_seconds)
            if self._session is None or self._closing.is_set():
                return
            async with self._send_lock:
                await self._session.send_realtime_input(audio_stream_end=True)
            logger.info(
                "Sent audio_stream_end after %.0fms uplink idle",
                self._idle_end_seconds * 1000,
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("send_realtime_input(audio_stream_end=True) failed")

    async def receive(self, frame: tuple[int, np.ndarray]) -> None:
        await self._session_ready.wait()
        if self._session is None:
            return
        pcm = self._to_gemini_pcm_bytes(frame)
        blob = types.Blob(
            data=pcm,
            mime_type=f"audio/pcm;rate={GEMINI_INPUT_SAMPLE_RATE}",
        )
        async with self._send_lock:
            try:
                await self._session.send_realtime_input(audio=blob)
            except Exception:
                logger.exception("send_realtime_input failed")
        # Arm / refresh uplink idle → `audio_stream_end` after sustained silence.
        # RMS+peak catches soft onsets; hangover avoids cutting on brief dips between
        # syllables (reduces missing the first phone of an utterance).
        now = time.monotonic()
        loud = self._frame_has_voice_activity(frame)
        if loud:
            self._last_voice_gate_mono = now
        hang = self._voice_hangover_sec
        voice_gate = loud or (
            hang > 0.0 and (now - self._last_voice_gate_mono) < hang
        )
        if voice_gate:
            self._schedule_uplink_idle_stream_end()

    async def emit(self) -> tuple[int, np.ndarray]:
        """Always return one output frame: real audio from Gemini or silence (keeps WebRTC clock alive)."""
        out_sr = self._detected_output_sr or GEMINI_OUTPUT_SAMPLE_RATE
        frame_samples = self.output_frame_size
        need = frame_samples * 2
        target_sr = self.output_sample_rate

        chunk: bytes | None = None
        for _ in range(30):
            if self._closing.is_set():
                break
            async with self._out_buf_lock:
                if len(self._out_buf) >= need:
                    chunk = bytes(self._out_buf[:need])
                    del self._out_buf[:need]
                    break
            await asyncio.sleep(0.01)

        if chunk is not None:
            arr = np.frombuffer(chunk, dtype=np.int16).copy()
            if out_sr != target_sr:
                fl = arr.astype(np.float32) / 32768.0
                fl = librosa.resample(
                    fl, orig_sr=out_sr, target_sr=target_sr
                )
                arr = (np.clip(fl, -1.0, 1.0) * 32767.0).astype(np.int16)
            return (target_sr, arr)

        return (
            target_sr,
            np.zeros(frame_samples, dtype=np.int16),
        )

