"""Sample Gemini TTS script based on Google's speech-generation tutorial.

Usage:
  pip install google-genai
  export GEMINI_API_KEY="your_key"
  python playground/tts/gemini_tts.py --text "Say cheerfully: Have a wonderful day!"
  python playground/tts/gemini_tts.py --multi-speaker
"""

from __future__ import annotations

import argparse
import os
import time
import wave

from google import genai
from google.genai import types


DEFAULT_MODEL = "gemini-2.5-flash-preview-tts"
DEFAULT_RATE = 24000


def write_wave_file(filename: str, pcm: bytes, channels: int = 1, rate: int = DEFAULT_RATE, sample_width: int = 2) -> None:
    """Write raw PCM bytes (16-bit, mono, 24kHz by default) to a .wav file."""
    with wave.open(filename, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(sample_width)
        wf.setframerate(rate)
        wf.writeframes(pcm)


def generate_single_speaker_tts(
    client: genai.Client,
    text: str,
    voice_name: str,
    model: str,
) -> bytes:
    response = client.models.generate_content(
        model=model,
        contents=text,
        config=types.GenerateContentConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice_name)
                )
            ),
        ),
    )
    return response.candidates[0].content.parts[0].inline_data.data


def generate_multi_speaker_tts(
    client: genai.Client,
    prompt: str,
    speaker_a: str,
    speaker_a_voice: str,
    speaker_b: str,
    speaker_b_voice: str,
    model: str,
) -> bytes:
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(
                multi_speaker_voice_config=types.MultiSpeakerVoiceConfig(
                    speaker_voice_configs=[
                        types.SpeakerVoiceConfig(
                            speaker=speaker_a,
                            voice_config=types.VoiceConfig(
                                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=speaker_a_voice)
                            ),
                        ),
                        types.SpeakerVoiceConfig(
                            speaker=speaker_b,
                            voice_config=types.VoiceConfig(
                                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=speaker_b_voice)
                            ),
                        ),
                    ]
                )
            ),
        ),
    )
    return response.candidates[0].content.parts[0].inline_data.data


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Gemini text-to-speech sample script")
    parser.add_argument("--output", default="out.wav", help="Output .wav path")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="TTS model name")
    parser.add_argument("--voice", default="Kore", help="Single-speaker prebuilt voice")
    parser.add_argument(
        "--text",
        default="Say cheerfully: Have a wonderful day!",
        help="Text prompt for single-speaker mode",
    )

    parser.add_argument("--multi-speaker", action="store_true", help="Run multi-speaker example")
    parser.add_argument("--speaker-a", default="Joe", help="First speaker name")
    parser.add_argument("--speaker-a-voice", default="Kore", help="First speaker voice")
    parser.add_argument("--speaker-b", default="Jane", help="Second speaker name")
    parser.add_argument("--speaker-b-voice", default="Puck", help="Second speaker voice")
    parser.add_argument(
        "--conversation",
        default="Joe: How's it going today Jane?\nJane: Not too bad, how about you?",
        help="Conversation text used in multi-speaker mode",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise SystemExit("Set GEMINI_API_KEY (or GOOGLE_API_KEY) before running this script.")

    client = genai.Client(api_key=api_key)

    if args.multi_speaker:
        start_time = time.perf_counter()
        prompt = (
            f"TTS the following conversation between {args.speaker_a} and {args.speaker_b}:\n"
            f"{args.conversation}"
        )
        pcm_data = generate_multi_speaker_tts(
            client=client,
            prompt=prompt,
            speaker_a=args.speaker_a,
            speaker_a_voice=args.speaker_a_voice,
            speaker_b=args.speaker_b,
            speaker_b_voice=args.speaker_b_voice,
            model=args.model,
        )
    else:
        start_time = time.perf_counter()
        pcm_data = generate_single_speaker_tts(
            client=client,
            text=args.text,
            voice_name=args.voice,
            model=args.model,
        )
    tts_forward_seconds = time.perf_counter() - start_time
    print(f"TTS model forward time: {tts_forward_seconds:.3f} seconds")

    write_wave_file(args.output, pcm_data)
    print(f"Saved: {args.output}")


if __name__ == "__main__":
    main()
