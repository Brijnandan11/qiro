#!/usr/bin/env python3
"""Measure Groq preview-window latency on labeled recordings without saving text."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

from qiro_preview import make_wav, translate_chunk

CONFIGS = ((10, 8, 2), (8, 6, 2), (6, 4, 2), (5, 4, 1))
LANGUAGES = {"english", "hindi", "hinglish"}


def decode_pcm(path: Path) -> bytes:
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg is required to decode test recordings")
    with tempfile.TemporaryDirectory(prefix="qiro-phase8-audio-") as directory:
        wav_path = Path(directory) / "audio.wav"
        subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-ac", "1", "-ar", "16000", "-f", "wav", str(wav_path)],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        with wave.open(str(wav_path), "rb") as source:
            if source.getnchannels() != 1 or source.getframerate() != 16000 or source.getsampwidth() != 2:
                raise RuntimeError("decoded audio is not 16 kHz mono PCM16")
            return source.readframes(source.getnframes())


def parse_recording(value: str) -> tuple[str, Path]:
    language, sep, raw_path = value.partition("=")
    language = language.lower()
    if not sep or language not in LANGUAGES or not raw_path:
        raise argparse.ArgumentTypeError("use LANGUAGE=PATH for English, Hindi, or Hinglish")
    path = Path(raw_path).expanduser().resolve()
    if not path.is_file():
        raise argparse.ArgumentTypeError(f"recording not found: {path}")
    return language, path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recording", action="append", type=parse_recording, required=True)
    parser.add_argument("--repeats", type=int, default=1, choices=range(1, 4))
    parser.add_argument("--timeout", type=float, default=20)
    args = parser.parse_args()
    key = os.environ.get("GROQ_API_KEY", "")
    if not key:
        parser.error("GROQ_API_KEY is missing; load it using Qiro's normal environment setup")
    if len({language for language, _ in args.recording}) != len(args.recording):
        parser.error("provide at most one recording for each language")

    samples = [(language, path, decode_pcm(path)) for language, path in args.recording]
    output = []
    for chunk, interval, overlap in CONFIGS:
        for language, path, pcm in samples:
            available_seconds = len(pcm) / (16000 * 2)
            if available_seconds < chunk:
                output.append({"language": language, "config": [chunk, interval, overlap], "status": "too_short"})
                continue
            payload = make_wav(pcm[: chunk * 16000 * 2])
            for repeat in range(1, args.repeats + 1):
                text, status, reason, duration_ms, _parse_ms = translate_chunk(payload, key, args.timeout)
                output.append({
                    "language": language, "config": [chunk, interval, overlap],
                    "repeat": repeat, "status_code": status, "result": reason,
                    "nonempty": bool(text.strip()), "characters": len(text),
                    "request_ms": round(duration_ms, 1), "audio_seconds": float(chunk),
                })
    print(json.dumps(output, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
