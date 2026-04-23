"""
Integration harness: simulate a browser client with aiortc + FastRTC HTTP signaling.

Reads a local WAV, sends it over WebRTC to the backend, records the returned audio to WAV.

Prerequisites:
  - Backend running (see docs in repo root / user message): uvicorn main:app
  - GEMINI_API_KEY in backend/.env (server side)
  - test_input.wav present (see user instructions)

Run from backend/:
  python tests/test_audio_pipeline.py --input tests/test_input.wav --output tests/test_output.wav
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import uuid
from pathlib import Path

import httpx
from aiortc import RTCPeerConnection, RTCSessionDescription
from aiortc.contrib.media import MediaPlayer, MediaRecorder
from dotenv import load_dotenv

logger = logging.getLogger(__name__)

# Populated by on_track; used to explain missing output files.
_remote_audio_seen = False


async def _post_signal(
    client: httpx.AsyncClient,
    base: str,
    body: dict,
) -> dict:
    url = f"{base.rstrip('/')}/webrtc/offer"
    resp = await client.post(url, json=body, timeout=120.0)
    resp.raise_for_status()
    data = resp.json()
    if data.get("status") == "failed":
        raise RuntimeError(f"Signaling failed: {data}")
    return data


async def run_pipeline(
    *,
    server_base: str,
    input_wav: Path,
    output_wav: Path,
    play_seconds: float,
    settle_seconds: float,
) -> None:
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")

    input_wav = input_wav.expanduser().resolve()
    output_wav = output_wav.expanduser().resolve()

    if not input_wav.is_file():
        raise FileNotFoundError(f"Missing input WAV: {input_wav}")

    output_wav.parent.mkdir(parents=True, exist_ok=True)

    global _remote_audio_seen
    _remote_audio_seen = False

    webrtc_id = str(uuid.uuid4())
    pc = RTCPeerConnection()
    pc.createDataChannel("sync")

    player = MediaPlayer(str(input_wav), loop=False)
    if player.audio is None:
        raise RuntimeError("No audio track in input file (need a WAV with audio).")
    pc.addTrack(player.audio)

    recorder = MediaRecorder(str(output_wav), format="wav")

    @pc.on("track")
    def on_track(track):
        global _remote_audio_seen
        if track.kind == "audio":
            _remote_audio_seen = True
            recorder.addTrack(track)
            logger.info("Remote audio track received; recording to %s", output_wav)

    async with httpx.AsyncClient() as client:
        await pc.setLocalDescription(await pc.createOffer())
        while pc.iceGatheringState != "complete":
            await asyncio.sleep(0.02)

        offer_payload = {
            "sdp": pc.localDescription.sdp,
            "type": pc.localDescription.type,
            "webrtc_id": webrtc_id,
        }
        ans = await _post_signal(client, server_base, offer_payload)
        if "sdp" not in ans or "type" not in ans:
            raise RuntimeError(f"Unexpected answer payload: {ans}")

        await pc.setRemoteDescription(
            RTCSessionDescription(sdp=ans["sdp"], type=ans["type"])
        )

        await recorder.start()

        await asyncio.sleep(play_seconds)
        await asyncio.sleep(settle_seconds)

        await recorder.stop()
        await pc.close()

    if not _remote_audio_seen:
        raise RuntimeError(
            "No remote audio track was negotiated — server did not attach playback audio. "
            "Check server logs (Gemini / emit)."
        )
    if not output_wav.is_file() or output_wav.stat().st_size < 64:
        raise RuntimeError(
            f"Expected WAV at {output_wav} but file is missing or nearly empty "
            "(MediaRecorder needs at least one decoded frame)."
        )


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(description="FastRTC + Gemini end-to-end audio test client")
    parser.add_argument(
        "--server",
        default="http://127.0.0.1:8000/voice",
        help="FastRTC mount base URL (default: local Phase 1 server)",
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=Path(__file__).resolve().parent / "test_input.wav",
        help="Input WAV path",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parent / "test_output.wav",
        help="Output WAV path",
    )
    parser.add_argument(
        "--play-seconds",
        type=float,
        default=6.0,
        help="How long to keep the connection open while sending input audio",
    )
    parser.add_argument(
        "--settle-seconds",
        type=float,
        default=12.0,
        help="Extra wait after play for Gemini reply audio to arrive",
    )
    args = parser.parse_args()
    in_path = args.input.expanduser().resolve()
    out_path = args.output.expanduser().resolve()
    asyncio.run(
        run_pipeline(
            server_base=args.server,
            input_wav=in_path,
            output_wav=out_path,
            play_seconds=args.play_seconds,
            settle_seconds=args.settle_seconds,
        )
    )
    print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
