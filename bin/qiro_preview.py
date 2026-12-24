#!/usr/bin/env python3
"""Real-time transcription for Qiro using the Gemini Live API.

While recording, streams the growing 16 kHz mono recording to Gemini's live
transcription model (``gemini-3.5-transcribe-live``) in 100 ms PCM chunks and
forwards provisional text (in the spoken language) to the widget. When the
worker is stopped, the remaining audio is flushed and the final transcript is
written to the runtime directory so the final pipeline can use it immediately.

The same module also provides a one-shot ``--transcribe`` mode for the final
pipeline when no live session is available. Audio is only transcribed, never
translated, and only TEXT responses are requested (no speech output).
"""
from __future__ import annotations

import base64
import contextlib
import io
import json
import math
import os
import re
import signal
import socket
import struct
import sys
import time
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any

RUNTIME = Path(
    os.environ.get("QIRO_STATE_DIR")
    or (Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp") / "qiro")
)
METRICS = RUNTIME / "preview-metrics.jsonl"
GUI_SOCKET = RUNTIME / "gui.sock"
GUI_PORT = RUNTIME / "gui.port"
# Windows has no Unix domain socket in the standard library on every build, so
# the widget publishes a 127.0.0.1 port in gui.port instead.
GUI_TRANSPORT = "tcp" if os.name == "nt" else "unix"
STOP_REQUESTED = False


def _pread(fd: int, size: int, offset: int) -> bytes:
    """os.pread does not exist on Windows; fall back to seek + read there."""
    pread = getattr(os, "pread", None)
    if pread is not None:
        return pread(fd, size, offset)
    os.lseek(fd, offset, os.SEEK_SET)
    return os.read(fd, size)

GEMINI_LIVE_WS_URL = (
    "wss://generativelanguage.googleapis.com/ws/"
    "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
)
DEFAULT_GEMINI_MODEL = "models/gemini-3.5-transcribe-live"
GEMINI_MODEL = (
    os.environ.get("QIRO_GEMINI_MODEL")
    or os.environ.get("QIRO_PREVIEW_MODEL")
    or DEFAULT_GEMINI_MODEL
)
CHUNK_FRAMES = 1600  # 100 ms of 16 kHz mono PCM
POLL_SECONDS = 0.01
FINAL_FLUSH_SECONDS = 3.0


@dataclass(frozen=True)
class PreviewConfig:
    chunk_seconds: float = 10.0
    interval_seconds: float = 8.0
    overlap_seconds: float = 2.0
    timeout_seconds: float = 20.0
    max_concurrent_requests: int = 1


def load_config(env: dict[str, str] | None = None) -> PreviewConfig:
    values = os.environ if env is None else env
    cfg = PreviewConfig(
        chunk_seconds=float(values.get("QIRO_PREVIEW_CHUNK_SECONDS", "10")),
        interval_seconds=float(values.get("QIRO_PREVIEW_INTERVAL_SECONDS", "8")),
        overlap_seconds=float(values.get("QIRO_PREVIEW_OVERLAP_SECONDS", "2")),
        timeout_seconds=float(values.get("QIRO_PREVIEW_TIMEOUT_SECONDS", "20")),
        max_concurrent_requests=int(values.get("QIRO_PREVIEW_MAX_CONCURRENT_REQUESTS", "1")),
    )
    if not all(math.isfinite(v) for v in (
        cfg.chunk_seconds, cfg.interval_seconds, cfg.overlap_seconds, cfg.timeout_seconds
    )):
        raise ValueError("non_finite_configuration")
    if not 5 <= cfg.chunk_seconds <= 30:
        raise ValueError("chunk_seconds_out_of_range")
    if not 1 <= cfg.interval_seconds <= cfg.chunk_seconds:
        raise ValueError("interval_seconds_out_of_range")
    if not 0 <= cfg.overlap_seconds < cfg.chunk_seconds:
        raise ValueError("overlap_seconds_out_of_range")
    if abs(cfg.chunk_seconds - cfg.interval_seconds - cfg.overlap_seconds) > 0.01:
        raise ValueError("chunk_interval_overlap_mismatch")
    if not 3 <= cfg.timeout_seconds <= 60:
        raise ValueError("timeout_seconds_out_of_range")
    if cfg.max_concurrent_requests != 1:
        raise ValueError("max_concurrent_requests_must_be_one")
    return cfg


def log_metric(session_id: str, event: str, **fields: Any) -> None:
    """Append metadata-only timing rows; never pass preview text or audio here."""
    if not session_id or not event:
        return
    safe: dict[str, Any] = {
        "ts_ns": time.time_ns(),
        "session_id": session_id,
        "event": event,
    }
    for key, value in fields.items():
        if key not in {
            "ts_ns",
            "sequence", "duration_ms", "status_code", "reason", "window_seconds",
            "request_bytes", "update_count", "revision_count", "request_count",
            "stale_count", "enabled", "delivered", "audio_seconds_total",
            "success_count", "failure_count", "cancelled_count",
            "requests_per_minute", "average_audio_seconds_per_request",
            "preparation_duration_ms", "parse_duration_ms",
            "chunk_ready_to_request_ms",
            "chunk_seconds", "interval_seconds", "overlap_seconds", "language_tag",
        }:
            continue
        if isinstance(value, (bool, int, float)) or (
            key == "reason" and value in {
                "timeout", "curl_error", "rate_limited", "provider_error",
                "http_error", "malformed_json", "empty", "invalid_audio",
                "audio_unavailable", "cancelled", "configuration_invalid",
                "missing_api_key", "ready", "setup_failed", "websocket_closed",
                "exception",
            }
        ) or (key == "language_tag" and value in {"english", "hindi", "hinglish", "unknown"}):
            safe[key] = value
    try:
        RUNTIME.mkdir(parents=True, exist_ok=True)
        with METRICS.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(safe, separators=(",", ":")) + "\n")
    except OSError:
        pass


def send_gui_event(event: dict[str, Any]) -> bool:
    """Best-effort, short-timeout IPC. The GUI never logs the preview payload."""
    started = time.monotonic_ns()
    delivered = False
    payload = json.dumps(event, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
    if GUI_TRANSPORT == "tcp":
        try:
            port = int(GUI_PORT.read_text(encoding="ascii").strip())
            with socket.create_connection(("127.0.0.1", port), timeout=0.15) as conn:
                conn.sendall(payload)
            delivered = True
        except (OSError, ValueError):
            pass
    else:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
                conn.settimeout(0.15)
                conn.connect(str(GUI_SOCKET))
                conn.sendall(payload)
            delivered = True
        except OSError:
            pass
    if event.get("event") == "preview_update":
        session_id = event.get("session_id")
        if isinstance(session_id, str):
            log_metric(
                session_id, "preview_socket_delivery_at",
                sequence=event.get("sequence"),
                duration_ms=(time.monotonic_ns() - started) / 1e6,
                delivered=delivered,
            )
    return delivered


def parse_wav_layout(fd: int, file_size: int) -> tuple[int, int, int, int] | None:
    """Return (data offset, frame bytes, sample rate, channels) for PCM RIFF WAV."""
    if file_size < 12:
        return None
    head = _pread(fd, 12, 0)
    if len(head) < 12 or head[:4] != b"RIFF" or head[8:12] != b"WAVE":
        return None
    offset = 12
    fmt: tuple[int, int, int, int, int] | None = None
    while offset + 8 <= file_size:
        chunk = _pread(fd, 8, offset)
        if len(chunk) != 8:
            return None
        chunk_id, chunk_size = struct.unpack("<4sI", chunk)
        data_offset = offset + 8
        if chunk_id == b"fmt ":
            if chunk_size < 16 or data_offset + 16 > file_size:
                return None
            payload = _pread(fd, 16, data_offset)
            if len(payload) != 16:
                return None
            audio_format, channels, rate, _byte_rate, frame_bytes, bits = struct.unpack("<HHIIHH", payload)
            fmt = (audio_format, channels, rate, frame_bytes, bits)
        elif chunk_id == b"data":
            if fmt is None:
                return None
            audio_format, channels, rate, frame_bytes, bits = fmt
            if audio_format != 1 or channels != 1 or rate != 16000 or bits != 16 or frame_bytes != 2:
                raise ValueError("invalid_audio")
            return data_offset, frame_bytes, rate, channels
        next_offset = data_offset + chunk_size + (chunk_size & 1)
        if next_offset > file_size:
            return None
        offset = next_offset
    return None


def make_wav(pcm: bytes, sample_rate: int = 16000, channels: int = 1, sample_width: int = 2) -> bytes:
    if not pcm or len(pcm) % (channels * sample_width):
        raise ValueError("invalid_audio")
    target = io.BytesIO()
    with wave.open(target, "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(sample_width)
        out.setframerate(sample_rate)
        out.writeframes(pcm)
    return target.getvalue()


def read_wav_pcm(path: Path) -> tuple[bytes, int]:
    """Read a complete 16 kHz mono 16-bit WAV file into (PCM bytes, rate)."""
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0))
    try:
        size = os.fstat(fd).st_size
        layout = parse_wav_layout(fd, size)
        if layout is None:
            raise ValueError("invalid_audio")
        data_offset, frame_bytes, rate, _channels = layout
        usable = max(0, (size - data_offset) // frame_bytes) * frame_bytes
        pcm = _pread(fd, usable, data_offset) if usable else b""
        if not pcm:
            raise ValueError("empty_audio")
        return pcm, rate
    finally:
        os.close(fd)


def accept_preview_event(
    active_session: str, last_sequence: int, event: dict[str, Any]
) -> tuple[bool, int]:
    """Reject events from other sessions and out-of-order/equal sequences."""
    session = event.get("session_id")
    sequence = event.get("sequence")
    if not isinstance(session, str) or session != active_session:
        return False, last_sequence
    if not isinstance(sequence, int) or sequence <= last_sequence:
        return False, last_sequence
    if not isinstance(event.get("text"), str):
        return False, last_sequence
    return True, sequence


def join_text(first: str, second: str) -> str:
    """Join committed and interim text without gluing words together."""
    if not first:
        return second
    if not second:
        return first
    if first[-1].isspace() or second[0].isspace():
        return first + second
    if second[0] in ",.!?;:，。！？；：、":
        return first + second
    return first + " " + second


_DEV_VOWELS = {
    "\u0904": "a", "\u0905": "a", "\u0906": "aa", "\u0907": "i",
    "\u0908": "ee", "\u0909": "u", "\u090a": "oo", "\u090b": "ri",
    "\u0960": "ree", "\u090c": "li", "\u0961": "lee", "\u090d": "e",
    "\u090e": "e", "\u090f": "e", "\u0910": "ai", "\u0911": "o",
    "\u0912": "o", "\u0913": "o", "\u0914": "au",
}
_DEV_CONSONANTS = {
    "\u0915": "k", "\u0916": "kh", "\u0917": "g", "\u0918": "gh", "\u0919": "ng",
    "\u091a": "ch", "\u091b": "chh", "\u091c": "j", "\u091d": "jh", "\u091e": "ny",
    "\u091f": "t", "\u0920": "th", "\u0921": "d", "\u0922": "dh", "\u0923": "n",
    "\u0924": "t", "\u0925": "th", "\u0926": "d", "\u0927": "dh", "\u0928": "n",
    "\u092a": "p", "\u092b": "ph", "\u092c": "b", "\u092d": "bh", "\u092e": "m",
    "\u092f": "y", "\u0930": "r", "\u0932": "l", "\u0935": "v",
    "\u0936": "sh", "\u0937": "sh", "\u0938": "s", "\u0939": "h",
    "\u0933": "l",
    "\u0958": "q", "\u0959": "kh", "\u095a": "gh", "\u095b": "z",
    "\u095c": "d", "\u095d": "dh", "\u095e": "f", "\u095f": "y",
}
_DEV_NUKTA_BASE = {
    "\u0915": "q", "\u0916": "kh", "\u0917": "gh", "\u091c": "z",
    "\u0921": "d", "\u0922": "dh", "\u092b": "f", "\u092f": "y",
    "\u0933": "l", "\u0930": "r",
}
_DEV_MATRAS = {
    "\u093e": "a", "\u093f": "i", "\u0940": "i", "\u0941": "u",
    "\u0942": "u", "\u0943": "ri", "\u0944": "ri", "\u0945": "e",
    "\u0946": "e", "\u0947": "e", "\u0948": "ai", "\u0949": "o",
    "\u094a": "o", "\u094b": "o", "\u094c": "au",
}
_DEV_SIGNS = {"\u0900": "n", "\u0901": "n", "\u0902": "n", "\u0903": "h"}
_DEV_DIGITS = {chr(0x0966 + d): str(d) for d in range(10)}
_DEV_VIRAMA = "\u094d"
_DEV_NUKTA = "\u093c"
_DEV_IGNORED = {"\u200c", "\u200d", "\u093c", "\u0951", "\u0952", "\u0953", "\u0954", "\u093a", "\u093b"}
_DEV_BOUNDARY = set(" \t\n\r.,!?;:\"'()[]{}<>/\\|-\u2013\u2014\u0964\u0965")


def devanagari_to_hinglish(text: str) -> str:
    """Transliterate Devanagari (Hindi) speech to Roman Hinglish.

    Other scripts, punctuation and whitespace stay unchanged. A word-final
    inherent 'a' is dropped, so '\u0915\u0932' becomes 'kal' and
    '\u0928\u093e\u092e' becomes 'nam'.
    """
    if not any("\u0900" <= ch <= "\u097f" for ch in text):
        return text
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in ("\u200c", "\u200d"):
            i += 1
            continue
        if ch in _DEV_VOWELS:
            out.append(_DEV_VOWELS[ch])
            i += 1
            continue
        if ch in _DEV_CONSONANTS:
            base = _DEV_CONSONANTS[ch]
            i += 1
            if i < n and text[i] == _DEV_NUKTA and ch in _DEV_NUKTA_BASE:
                base = _DEV_NUKTA_BASE[ch]
                i += 1
            while i < n and text[i] in ("\u200c", "\u200d"):
                i += 1
            if i < n and text[i] == _DEV_VIRAMA:
                out.append(base)
                i += 1
                continue
            if i < n and text[i] in _DEV_MATRAS:
                out.append(base + _DEV_MATRAS[text[i]])
                i += 1
                continue
            # Keep the inherent 'a' before a nasal or visarga, but drop it at
            # the end of a word ('\u0915\u0932' -> 'kal').
            if i >= n or text[i] in _DEV_BOUNDARY:
                out.append(base)
            else:
                out.append(base + "a")
            continue
        if ch in _DEV_MATRAS:
            out.append(_DEV_MATRAS[ch])
            i += 1
            continue
        if ch == _DEV_VIRAMA or ch in _DEV_IGNORED:
            i += 1
            continue
        if ch in _DEV_SIGNS:
            out.append(_DEV_SIGNS[ch])
            i += 1
            continue
        if ch in _DEV_DIGITS:
            out.append(_DEV_DIGITS[ch])
            i += 1
            continue
        if ch in ("\u0964", "\u0965"):
            out.append(".")
            i += 1
            continue
        if ch == "\u0950":
            out.append("om")
            i += 1
            continue
        if ch == "\u093d":
            i += 1
            continue
        out.append(ch)
        i += 1
    result = "".join(out)
    # Common Hindi words have a fixed Hinglish spelling that differs from the
    # literal letter-by-letter form. Keep them consistent with the cleanup
    # filler list and normal Hinglish typing.
    words = {"matalab": "matlab", "yani": "yaani", "kuchh": "kuch"}
    return re.sub(
        r"\b(" + "|".join(words) + r")\b",
        lambda match: words[match.group(1)],
        result,
    )


def _signal_stop(_signum: int, _frame: Any) -> None:
    global STOP_REQUESTED
    STOP_REQUESTED = True


def _message_text(raw: str | bytes) -> str:
    if isinstance(raw, bytes):
        return raw.decode("utf-8", "replace")
    return raw


def _setup_message(model: str | None = None) -> dict[str, Any]:
    """Setup that asks for text transcription only (never audio output)."""
    return {
        "setup": {
            "model": model or GEMINI_MODEL,
            "generationConfig": {"responseModalities": ["TEXT"]},
            "inputAudioTranscription": {"languageCodes": []},
        }
    }


def _audio_message(pcm: bytes, sample_rate: int) -> dict[str, Any]:
    return {
        "realtimeInput": {
            "audio": {
                "mimeType": f"audio/pcm;rate={sample_rate}",
                "data": base64.b64encode(pcm).decode("ascii"),
            }
        }
    }


def _parse_audio_offset(value: Any) -> float:
    if not isinstance(value, str) or not value.endswith("s"):
        return 0.0
    try:
        return float(value[:-1])
    except ValueError:
        return 0.0


def _final_text_path(session_id: str) -> Path:
    return RUNTIME / f"preview-final-{session_id}.txt"


def _latest_text_path(session_id: str) -> Path:
    return RUNTIME / f"preview-latest-{session_id}.txt"


def write_latest_text(session_id: str, text: str) -> None:
    """Persist the newest live transcript so Stop never needs to replay audio."""
    text = text.strip()
    if not session_id or not text:
        return
    try:
        RUNTIME.mkdir(parents=True, exist_ok=True)
        target = _latest_text_path(session_id)
        tmp = target.with_suffix(f".tmp.{os.getpid()}")
        tmp.write_text(text + "\n", encoding="utf-8")
        os.replace(tmp, target)
    except OSError:
        pass


def write_final_text(session_id: str, text: str) -> None:
    """Atomically store the transcript assembled from Gemini final events."""
    text = text.strip()
    if not session_id or not text:
        return
    try:
        RUNTIME.mkdir(parents=True, exist_ok=True)
        target = _final_text_path(session_id)
        tmp = target.with_suffix(f".tmp.{os.getpid()}")
        tmp.write_text(text + "\n", encoding="utf-8")
        os.replace(tmp, target)
    except OSError:
        pass


async def _connect_live(ws_url: str, timeout: float) -> Any | None:
    """Connect while remaining responsive to STOP_REQUESTED."""
    import asyncio
    import websockets

    async def _open() -> Any:
        return await websockets.connect(
            ws_url,
            open_timeout=timeout,
            close_timeout=0.25,
            ping_interval=20,
            ping_timeout=timeout,
        )

    task = asyncio.create_task(_open())
    deadline = time.monotonic() + timeout
    try:
        while True:
            if STOP_REQUESTED:
                task.cancel()
                with contextlib.suppress(BaseException):
                    await task
                return None
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                task.cancel()
                with contextlib.suppress(BaseException):
                    await task
                raise asyncio.TimeoutError()
            done, _ = await asyncio.wait({task}, timeout=min(0.05, remaining))
            if done:
                return task.result()
    except asyncio.CancelledError:
        task.cancel()
        raise


async def gemini_live_worker(audio_path: Path, session_id: str, api_key: str, cfg: PreviewConfig) -> int:
    """Stream the growing recording to Gemini Live and emit preview text."""
    import asyncio
    import websockets
    ws_url = f"{GEMINI_LIVE_WS_URL}?key={api_key}"
    opened_at = time.monotonic()
    fd: int | None = None
    layout: tuple[int, int, int, int] | None = None
    chunks_sent = 0
    sent_frames = 0
    sent_seconds = 0.0
    had_error = False
    connected = False
    sequence = 0
    update_count = 0
    revision_count = 0
    last_emitted = ""
    committed = ""
    interim = ""
    stream_ended = False
    got_generation = False
    vad_active = False
    max_audio_offset = 0.0
    saw_server_event = False
    last_server_event_at = 0.0
    flushed_frames = 0
    first_update_logged = False
    flush_event = asyncio.Event()

    try:
        _final_text_path(session_id).unlink(missing_ok=True)
        _latest_text_path(session_id).unlink(missing_ok=True)
    except OSError:
        pass

    def report_error(reason: str) -> None:
        nonlocal had_error
        had_error = True
        log_metric(session_id, "preview_request_failed", reason=reason)
        send_gui_event({
            "event": "preview_status", "session_id": session_id,
            "status": "error", "reason": reason,
        })
        flush_event.set()

    def emit(interim_flag: bool) -> None:
        nonlocal sequence, update_count, revision_count, last_emitted, first_update_logged
        text = join_text(committed, interim)
        if not text.strip() or text == last_emitted:
            return
        if last_emitted and text != last_emitted:
            revision_count += 1
            log_metric(session_id, "preview_revision_count", sequence=sequence, revision_count=revision_count)
        last_emitted = text
        write_latest_text(session_id, text)
        sequence += 1
        update_count += 1
        log_metric(session_id, "preview_update_count", sequence=sequence, update_count=update_count)
        if not first_update_logged:
            first_update_logged = True
            now = time.monotonic()
            log_metric(session_id, "preview_first_text_at", sequence=sequence)
            log_metric(
                session_id, "preview_request_completed_at",
                sequence=sequence, duration_ms=(now - opened_at) * 1000,
            )
        if not STOP_REQUESTED:
            send_gui_event({
                "event": "preview_update",
                "session_id": session_id,
                "sequence": sequence,
                "text": text,
                "window_seconds": round(sent_seconds, 2),
                "interim": interim_flag,
            })

    async def listen(ws: Any) -> None:
        nonlocal committed, interim, vad_active, max_audio_offset, saw_server_event
        nonlocal got_generation, last_server_event_at
        try:
            async for raw in ws:
                try:
                    msg = json.loads(_message_text(raw))
                except (json.JSONDecodeError, TypeError):
                    continue
                if not isinstance(msg, dict):
                    continue
                saw_server_event = True
                last_server_event_at = time.monotonic()
                if "error" in msg:
                    report_error("provider_error")
                    continue
                voice = msg.get("voiceActivity")
                if isinstance(voice, dict):
                    if voice.get("type") == "ACTIVITY_START":
                        vad_active = True
                    elif voice.get("type") == "ACTIVITY_END":
                        vad_active = False
                    max_audio_offset = max(max_audio_offset, _parse_audio_offset(voice.get("audioOffset")))
                content = msg.get("serverContent")
                if not isinstance(content, dict):
                    continue
                tr = content.get("interimInputTranscription")
                if isinstance(tr, dict) and isinstance(tr.get("text"), str):
                    interim = tr["text"]
                    if not stream_ended:
                        emit(True)
                tr = content.get("inputTranscription")
                if isinstance(tr, dict) and isinstance(tr.get("text"), str):
                    text = tr["text"].strip()
                    if text:
                        committed = join_text(committed, text)
                        interim = ""
                        emit(False)
                if content.get("generationComplete") or content.get("turnComplete"):
                    got_generation = True
                    flush_event.set()
        except websockets.exceptions.ConnectionClosed:
            pass
        except asyncio.CancelledError:
            raise
        except Exception:
            report_error("exception")
        finally:
            flush_event.set()

    try:
        ws = await _connect_live(ws_url, cfg.timeout_seconds)
        if ws is None:
            return 0
        async with ws:
            connected = True
            log_metric(session_id, "gemini_websocket_connected")
            send_gui_event({"event": "preview_status", "session_id": session_id, "status": "connected"})

            await ws.send(json.dumps(_setup_message()))

            deadline = time.monotonic() + cfg.timeout_seconds
            stop_deadline = 0.0
            setup_complete = False
            while True:
                # A stop during setup must not discard the connection: finish
                # setup within a short grace so the complete take can go out
                # on this socket instead of paying for a fresh one-shot.
                if STOP_REQUESTED:
                    if not stop_deadline:
                        stop_deadline = time.monotonic() + 3.0
                    deadline = min(deadline, stop_deadline)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise asyncio.TimeoutError()
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=min(0.1, remaining))
                except asyncio.TimeoutError:
                    continue
                try:
                    msg = json.loads(_message_text(raw))
                except (json.JSONDecodeError, TypeError):
                    continue
                if isinstance(msg, dict) and "error" in msg:
                    report_error("setup_failed")
                    return 0
                if isinstance(msg, dict) and "setupComplete" in msg:
                    setup_complete = True
                    break
            if not setup_complete:
                return 0
            log_metric(session_id, "gemini_setup_complete")
            send_gui_event({"event": "preview_status", "session_id": session_id, "status": "ready"})

            listen_task = asyncio.create_task(listen(ws))

            while not STOP_REQUESTED:
                if fd is None:
                    try:
                        fd = os.open(audio_path, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0))
                    except OSError:
                        if time.monotonic() - opened_at > 5:
                            report_error("audio_unavailable")
                            break
                        await asyncio.sleep(POLL_SECONDS)
                        continue
                try:
                    stat = os.fstat(fd)
                    if layout is None:
                        layout = parse_wav_layout(fd, stat.st_size)
                    if layout is None:
                        if time.monotonic() - opened_at > 5:
                            report_error("audio_unavailable")
                            break
                        await asyncio.sleep(POLL_SECONDS)
                        continue
                    data_offset, frame_bytes, sample_rate, _channels = layout
                    available = max(0, (stat.st_size - data_offset) // frame_bytes)
                    if available <= sent_frames:
                        await asyncio.sleep(POLL_SECONDS)
                        continue
                    frames_to_send = min(CHUNK_FRAMES, available - sent_frames)
                except ValueError:
                    report_error("invalid_audio")
                    break
                except OSError:
                    report_error("audio_unavailable")
                    break

                byte_offset = data_offset + sent_frames * frame_bytes
                byte_count = frames_to_send * frame_bytes
                pcm = _pread(fd, byte_count, byte_offset)
                if len(pcm) != byte_count:
                    await asyncio.sleep(POLL_SECONDS)
                    continue
                if chunks_sent == 0:
                    log_metric(session_id, "preview_chunk_ready_at", sequence=1)
                    log_metric(session_id, "preview_request_started_at", sequence=1)
                    send_gui_event({
                        "event": "preview_status", "session_id": session_id,
                        "sequence": 1, "status": "processing",
                    })
                await ws.send(json.dumps(_audio_message(pcm, sample_rate)))
                chunks_sent += 1
                sent_frames += frames_to_send
                sent_seconds = sent_frames / sample_rate
                if frames_to_send < CHUNK_FRAMES:
                    await asyncio.sleep(POLL_SECONDS)

            # Flush any audio written between the last poll and the stop, then
            # close the audio stream and wait briefly for Gemini's final text.
            if fd is not None and layout is not None:
                try:
                    stat = os.fstat(fd)
                    data_offset, frame_bytes, sample_rate, _channels = layout
                    available = max(0, (stat.st_size - data_offset) // frame_bytes)
                    while sent_frames < available:
                        frames_to_send = min(CHUNK_FRAMES, available - sent_frames)
                        byte_offset = data_offset + sent_frames * frame_bytes
                        byte_count = frames_to_send * frame_bytes
                        pcm = _pread(fd, byte_count, byte_offset)
                        if len(pcm) != byte_count:
                            break
                        await ws.send(json.dumps(_audio_message(pcm, sample_rate)))
                        chunks_sent += 1
                        sent_frames += frames_to_send
                        flushed_frames += frames_to_send
                        sent_seconds = sent_frames / sample_rate
                        await asyncio.sleep(0)
                except (OSError, ValueError):
                    pass

            if chunks_sent:
                flush_event.clear()
                stream_ended = True
                with contextlib.suppress(Exception):
                    await ws.send(json.dumps({"realtimeInput": {"audioStreamEnd": True}}))
                # Gemini sends final text per utterance. If it already finished
                # while we were speaking, nothing new comes after streamEnd;
                # otherwise wait until its audio offset is near the end, or
                # until the stream has been quiet long enough.
                settle_deadline = time.monotonic() + FINAL_FLUSH_SECONDS
                while time.monotonic() < settle_deadline:
                    quiet = time.monotonic() - last_server_event_at
                    if max_audio_offset > 0:
                        caught_up = (
                            max_audio_offset >= sent_seconds - 0.75
                            and not vad_active
                        )
                        if caught_up and quiet >= 0.08:
                            break
                        if (
                            got_generation and quiet >= 0.45
                            and not vad_active and not interim.strip()
                        ):
                            break
                    elif got_generation and quiet >= 0.10:
                        break
                    await asyncio.sleep(0.02)
                await asyncio.sleep(0)

            quiet = time.monotonic() - last_server_event_at
            ready = False
            if max_audio_offset > 0:
                caught_up = max_audio_offset >= sent_seconds - 0.75 and not vad_active
                ready = (caught_up and quiet >= 0.08) or (
                    got_generation and quiet >= 0.45
                    and not vad_active and not interim.strip()
                )
            elif got_generation and quiet >= 0.10:
                ready = True
            if ready:
                final_text = join_text(committed, interim.strip()).strip()
                write_final_text(session_id, final_text)

            with contextlib.suppress(BaseException):
                listen_task.cancel()
            try:
                await listen_task
            except (asyncio.CancelledError, Exception):
                pass
    except asyncio.TimeoutError:
        report_error("timeout")
    except websockets.exceptions.ConnectionClosed:
        report_error("websocket_closed")
    except Exception:
        report_error("exception")
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        elapsed_minutes = max((time.monotonic() - opened_at) / 60.0, 1e-9)
        request_count = 1 if (connected and chunks_sent) else 0
        log_metric(
            session_id, "preview_usage",
            sequence=sequence,
            request_count=request_count,
            success_count=1 if sequence else 0,
            failure_count=1 if had_error else 0,
            cancelled_count=0,
            audio_seconds_total=round(sent_seconds, 3),
            average_audio_seconds_per_request=(sent_seconds / request_count) if request_count else 0.0,
            requests_per_minute=(request_count / elapsed_minutes) if request_count else 0.0,
            update_count=update_count,
            revision_count=revision_count,
        )
    return 0


async def gemini_transcribe_once(
    audio_path: Path,
    api_key: str,
    timeout: float = 20.0,
    model: str | None = None,
) -> str:
    """Transcribe a complete WAV file with Gemini Live; keep the spoken language."""
    import asyncio
    import websockets

    pcm, rate = read_wav_pcm(audio_path)
    duration = len(pcm) / float(rate * 2)
    ws_url = f"{GEMINI_LIVE_WS_URL}?key={api_key}"
    finals: list[str] = []
    interim = ""
    max_offset = 0.0
    saw_voice_activity = False
    last_vad_type = ""
    got_final = False
    last_event = time.monotonic()

    async with websockets.connect(
        ws_url,
        open_timeout=timeout,
        close_timeout=0.05,
        ping_interval=20,
        ping_timeout=timeout,
    ) as ws:
        await ws.send(json.dumps(_setup_message(model)))

        setup_deadline = time.monotonic() + timeout
        while True:
            remaining = setup_deadline - time.monotonic()
            if remaining <= 0:
                raise asyncio.TimeoutError("setup timed out")
            raw = await asyncio.wait_for(ws.recv(), timeout=remaining)
            msg = json.loads(_message_text(raw))
            if isinstance(msg, dict) and "error" in msg:
                error = msg["error"]
                raise RuntimeError(error.get("message", "provider error") if isinstance(error, dict) else str(error))
            if isinstance(msg, dict) and "setupComplete" in msg:
                break

        chunk_bytes = 6400  # 200 ms of 16 kHz mono PCM
        for offset in range(0, len(pcm), chunk_bytes):
            await ws.send(json.dumps(_audio_message(pcm[offset:offset + chunk_bytes], rate)))
        await ws.send(json.dumps({"realtimeInput": {"audioStreamEnd": True}}))

        started_end = time.monotonic()
        max_wait = max(6.0, min(timeout * 2.0, 4.0 + duration * 0.9))
        deadline = started_end + max_wait
        while time.monotonic() < deadline:
            remaining = deadline - time.monotonic()
            try:
                wait = 0.05 if got_final else 0.25
                raw = await asyncio.wait_for(ws.recv(), timeout=min(wait, remaining))
            except asyncio.TimeoutError:
                quiet = time.monotonic() - last_event
                if got_final and max_offset >= duration - 0.75:
                    break
                if got_final and last_vad_type == "ACTIVITY_END" and quiet >= 1.2:
                    break
                if got_final and not saw_voice_activity and quiet >= 0.4:
                    break
                continue
            except websockets.exceptions.ConnectionClosed:
                break
            msg = json.loads(_message_text(raw))
            if not isinstance(msg, dict):
                continue
            if "error" in msg:
                error = msg["error"]
                raise RuntimeError(error.get("message", "provider error") if isinstance(error, dict) else str(error))
            last_event = time.monotonic()
            voice = msg.get("voiceActivity")
            if isinstance(voice, dict):
                saw_voice_activity = True
                last_vad_type = str(voice.get("type", ""))
                max_offset = max(max_offset, _parse_audio_offset(voice.get("audioOffset")))
            content = msg.get("serverContent")
            if not isinstance(content, dict):
                continue
            tr = content.get("interimInputTranscription")
            if isinstance(tr, dict) and isinstance(tr.get("text"), str):
                interim = tr["text"]
            tr = content.get("inputTranscription")
            if isinstance(tr, dict) and isinstance(tr.get("text"), str):
                text = tr["text"].strip()
                if text:
                    finals.append(text)
                interim = ""
                got_final = True
            if got_final and max_offset >= duration - 0.75:
                break

    parts = [part for part in finals if part]
    if not parts and interim.strip():
        parts = [interim.strip()]
    return " ".join(parts).strip()


def run_worker(audio_path: Path, session_id: str) -> int:
    global STOP_REQUESTED
    signal.signal(signal.SIGTERM, _signal_stop)
    signal.signal(signal.SIGINT, _signal_stop)

    try:
        cfg = load_config()
    except (ValueError, OverflowError):
        log_metric(session_id, "preview_request_failed", reason="configuration_invalid")
        send_gui_event({
            "event": "preview_status", "session_id": session_id,
            "status": "error", "reason": "configuration_invalid",
        })
        return 0

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        log_metric(session_id, "preview_request_failed", reason="missing_api_key")
        send_gui_event({
            "event": "preview_status", "session_id": session_id,
            "status": "error", "reason": "missing_api_key",
        })
        return 0

    import asyncio

    return asyncio.run(gemini_live_worker(audio_path, session_id, api_key, cfg))


def run_transcribe(audio_path: Path, timeout: float = 20.0) -> int:
    import asyncio

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        print("missing Gemini API key — set GEMINI_API_KEY (run: qiro setup)", file=sys.stderr)
        return 1
    try:
        text = asyncio.run(gemini_transcribe_once(audio_path, api_key, timeout=timeout))
    except (ValueError, OSError) as error:
        print(f"invalid audio: {error}", file=sys.stderr)
        return 1
    except Exception as error:
        print(f"Gemini Live transcription failed: {error}", file=sys.stderr)
        return 1
    sys.stdout.write(text)
    return 0


def main() -> int:
    # Transliteration runs on every Devanagari dictation; skip loading argparse,
    # asyncio and websockets for this short stdin/stdout path.
    if sys.argv[1:] == ["--to-hinglish"]:
        data = sys.stdin.buffer.read().decode("utf-8", "replace")
        sys.stdout.buffer.write(devanagari_to_hinglish(data).encode("utf-8"))
        return 0
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audio", type=Path)
    parser.add_argument("--session", default="")
    parser.add_argument("--transcribe", type=Path)
    parser.add_argument("--to-hinglish", action="store_true")
    parser.add_argument("--timeout", type=float, default=20.0)
    parser.add_argument("--metric", action="store_true")
    parser.add_argument("--event", default="")
    parser.add_argument("--field", action="append", default=[])
    args = parser.parse_args()
    if args.metric:
        fields: dict[str, Any] = {}
        for item in args.field:
            key, sep, value = item.partition("=")
            if not sep:
                continue
            if key == "language_tag" and value in {"english", "hindi", "hinglish", "unknown"}:
                fields[key] = value
                continue
            try:
                fields[key] = int(value)
            except ValueError:
                try:
                    fields[key] = float(value)
                except ValueError:
                    continue
        log_metric(args.session, args.event, **fields)
        return 0
    if args.to_hinglish:
        data = sys.stdin.buffer.read().decode("utf-8", "replace")
        sys.stdout.buffer.write(devanagari_to_hinglish(data).encode("utf-8"))
        return 0
    if args.transcribe:
        return run_transcribe(args.transcribe, timeout=args.timeout)
    if not args.audio or not args.session:
        parser.error("--audio and --session are required")
    return run_worker(args.audio, args.session)


if __name__ == "__main__":
    sys.exit(main())
