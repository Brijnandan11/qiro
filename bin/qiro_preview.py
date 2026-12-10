#!/usr/bin/env python3
"""Opt-in rolling-window English preview for Qiro's existing recording."""
from __future__ import annotations

import argparse
import io
import json
import math
import os
import signal
import socket
import struct
import subprocess
import sys
import time
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any

API_URL = "https://api.groq.com/openai/v1/audio/translations"
MODEL = "whisper-large-v3"
RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp") / "qiro"
METRICS = RUNTIME / "preview-metrics.jsonl"
GUI_SOCKET = RUNTIME / "gui.sock"
STOP_REQUESTED = False
ACTIVE_CURL: subprocess.Popen[bytes] | None = None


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
                "missing_api_key", "ready",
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
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(0.15)
            conn.connect(str(GUI_SOCKET))
            conn.sendall(json.dumps(event, ensure_ascii=False, separators=(",", ":")).encode() + b"\n")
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
    head = os.pread(fd, 12, 0)
    if len(head) < 12 or head[:4] != b"RIFF" or head[8:12] != b"WAVE":
        return None
    offset = 12
    fmt: tuple[int, int, int, int] | None = None
    while offset + 8 <= file_size:
        chunk = os.pread(fd, 8, offset)
        if len(chunk) != 8:
            return None
        chunk_id, chunk_size = struct.unpack("<4sI", chunk)
        data_offset = offset + 8
        if chunk_id == b"fmt ":
            if chunk_size < 16 or data_offset + 16 > file_size:
                return None
            payload = os.pread(fd, 16, data_offset)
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


def _signal_stop(_signum: int, _frame: Any) -> None:
    global STOP_REQUESTED
    STOP_REQUESTED = True
    if ACTIVE_CURL is not None and ACTIVE_CURL.poll() is None:
        try:
            ACTIVE_CURL.terminate()
        except OSError:
            pass


def translate_chunk(audio_wav: bytes, api_key: str, timeout: float) -> tuple[str, int, str, float, float]:
    """Translate one finalized WAV window with the existing Groq curl client."""
    global ACTIVE_CURL
    if not api_key:
        return "", 0, "missing_api_key", 0.0, 0.0
    command = [
        "curl", "-sS", "--connect-timeout", str(min(8, max(2, int(timeout)))),
        "--max-time", str(timeout), "-w", "\n%{http_code}", API_URL,
        "-H", f"Authorization: Bearer {api_key}", "-H", "Expect:",
        "-F", "file=@-;filename=preview.wav;type=audio/wav",
        "-F", f"model={MODEL}", "-F", "response_format=json", "-F", "temperature=0",
    ]
    started = time.monotonic_ns()
    process = None
    try:
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        ACTIVE_CURL = process
        stdout, _stderr = process.communicate(input=audio_wav, timeout=timeout + 2)
    except subprocess.TimeoutExpired:
        if process is not None:
            process.kill()
            try:
                process.communicate()
            except (OSError, subprocess.TimeoutExpired):
                pass
        return "", 0, "timeout", (time.monotonic_ns() - started) / 1e6, 0.0
    except OSError:
        return "", 0, "curl_error", (time.monotonic_ns() - started) / 1e6, 0.0
    finally:
        ACTIVE_CURL = None

    elapsed = (time.monotonic_ns() - started) / 1e6
    if STOP_REQUESTED:
        return "", 0, "cancelled", elapsed, 0.0
    if process is None or process.returncode != 0:
        return "", 0, "curl_error", elapsed, 0.0
    # The process object is cleared above; curl's exit code is captured before
    # parsing, without exposing stderr or provider response text.
    try:
        body, code_text = stdout.rsplit(b"\n", 1)
        status = int(code_text.strip())
    except (ValueError, AttributeError):
        return "", 0, "curl_error", elapsed, 0.0
    if status == 429:
        return "", status, "rate_limited", elapsed, 0.0
    if status >= 500:
        return "", status, "provider_error", elapsed, 0.0
    if not 200 <= status < 300:
        return "", status, "http_error", elapsed, 0.0
    parse_started = time.monotonic_ns()
    try:
        response = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return "", status, "malformed_json", elapsed, (time.monotonic_ns() - parse_started) / 1e6
    text = response.get("text") if isinstance(response, dict) else None
    if not isinstance(text, str):
        return "", status, "malformed_json", elapsed, (time.monotonic_ns() - parse_started) / 1e6
    parse_duration_ms = (time.monotonic_ns() - parse_started) / 1e6
    text = text.strip()
    if not text:
        return "", status, "empty", elapsed, parse_duration_ms
    return text, status, "ready", elapsed, parse_duration_ms


def run_worker(audio_path: Path, session_id: str) -> int:
    global STOP_REQUESTED
    signal.signal(signal.SIGTERM, _signal_stop)
    signal.signal(signal.SIGINT, _signal_stop)
    try:
        cfg = load_config()
    except (ValueError, OverflowError):
        log_metric(session_id, "preview_request_failed", reason="configuration_invalid")
        send_gui_event({"event": "preview_status", "session_id": session_id, "status": "error", "reason": "configuration_invalid"})
        return 0

    key = os.environ.get("GROQ_API_KEY", "")
    if not key:
        log_metric(session_id, "preview_request_failed", reason="missing_api_key")
        send_gui_event({"event": "preview_status", "session_id": session_id, "status": "error", "reason": "missing_api_key"})
        return 0

    window_frames = int(round(cfg.chunk_seconds * 16000))
    interval_frames = int(round(cfg.interval_seconds * 16000))
    next_window_end = window_frames
    sequence = 0
    update_count = 0
    revision_count = 0
    request_count = 0
    success_count = 0
    failure_count = 0
    cancelled_count = 0
    audio_seconds_total = 0.0
    stale_count = 0
    last_text: str | None = None
    first_text_recorded = False
    opened_at = time.monotonic()
    fd: int | None = None
    layout: tuple[int, int, int, int] | None = None

    while not STOP_REQUESTED:
        if fd is None:
            try:
                fd = os.open(audio_path, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0))
            except OSError:
                if time.monotonic() - opened_at > 5:
                    log_metric(session_id, "preview_request_failed", reason="audio_unavailable")
                    send_gui_event({"event": "preview_status", "session_id": session_id, "status": "error", "reason": "audio_unavailable"})
                    return 0
                time.sleep(0.1)
                continue
        try:
            stat = os.fstat(fd)
            if layout is None:
                layout = parse_wav_layout(fd, stat.st_size)
            if layout is None:
                if time.monotonic() - opened_at > 5:
                    log_metric(session_id, "preview_request_failed", reason="audio_unavailable")
                    send_gui_event({"event": "preview_status", "session_id": session_id, "status": "error", "reason": "audio_unavailable"})
                    return 0
                time.sleep(0.1)
                continue
            data_offset, frame_bytes, sample_rate, channels = layout
            available = max(0, (stat.st_size - data_offset) // frame_bytes)
            if available < next_window_end:
                time.sleep(0.1)
                continue
            pickup_monotonic_ns = time.monotonic_ns()
            log_metric(session_id, "preview_worker_pickup_at", sequence=sequence + 1)
            # The first preview uses the first full window. Later requests use
            # the newest complete window, skipping backlog after slow requests.
            end_frame = next_window_end if sequence == 0 else available
            start_frame = max(0, end_frame - window_frames)
            byte_offset = data_offset + start_frame * frame_bytes
            byte_count = (end_frame - start_frame) * frame_bytes
            pcm = os.pread(fd, byte_count, byte_offset)
            if len(pcm) != byte_count:
                time.sleep(0.05)
                continue
        except (OSError, ValueError):
            log_metric(session_id, "preview_request_failed", reason="invalid_audio")
            send_gui_event({"event": "preview_status", "session_id": session_id, "status": "error", "reason": "invalid_audio"})
            return 0

        sequence += 1
        window_seconds = byte_count / frame_bytes / sample_rate
        try:
            chunk_wav = make_wav(pcm, sample_rate, channels)
        except ValueError:
            log_metric(session_id, "preview_request_failed", reason="invalid_audio", sequence=sequence)
            send_gui_event({"event": "preview_status", "session_id": session_id, "status": "error", "reason": "invalid_audio"})
            return 0
        chunk_ready_monotonic_ns = time.monotonic_ns()
        log_metric(session_id, "preview_chunk_ready_at", sequence=sequence,
                   window_seconds=window_seconds, request_bytes=byte_count,
                   preparation_duration_ms=(chunk_ready_monotonic_ns - pickup_monotonic_ns) / 1e6)
        if STOP_REQUESTED:
            break

        request_count += 1
        audio_seconds_total += window_seconds
        log_metric(session_id, "preview_request_count", sequence=sequence, request_count=request_count)
        send_gui_event({"event": "preview_status", "session_id": session_id, "sequence": sequence, "status": "processing"})
        request_started_ns = time.time_ns()
        preparation_ms = max(0.0, (time.monotonic_ns() - pickup_monotonic_ns) / 1e6)
        log_metric(session_id, "preview_request_started_at", sequence=sequence, request_count=request_count,
                   preparation_duration_ms=preparation_ms,
                   chunk_ready_to_request_ms=max(0.0, (time.monotonic_ns() - chunk_ready_monotonic_ns) / 1e6))
        text, status_code, reason, duration_ms, parse_duration_ms = translate_chunk(chunk_wav, key, cfg.timeout_seconds)
        log_metric(session_id, "preview_response_received_at", sequence=sequence, duration_ms=duration_ms)
        log_metric(session_id, "preview_request_completed_at", sequence=sequence, duration_ms=duration_ms,
                   parse_duration_ms=parse_duration_ms, status_code=status_code,
                   window_seconds=window_seconds, request_bytes=byte_count)
        if reason == "cancelled":
            cancelled_count += 1
        elif reason == "ready":
            success_count += 1
        else:
            failure_count += 1
        elapsed_minutes = max((time.monotonic() - opened_at) / 60.0, 1e-9)
        log_metric(session_id, "preview_usage", sequence=sequence, request_count=request_count,
                   success_count=success_count, failure_count=failure_count, cancelled_count=cancelled_count,
                   audio_seconds_total=audio_seconds_total,
                   average_audio_seconds_per_request=audio_seconds_total / request_count,
                   requests_per_minute=request_count / elapsed_minutes)
        if STOP_REQUESTED:
            if reason != "cancelled":
                stale_count += 1
                log_metric(session_id, "preview_stale_response_count", sequence=sequence, stale_count=stale_count)
            break
        if reason != "ready":
            log_metric(session_id, "preview_request_failed", sequence=sequence, status_code=status_code, reason=reason)
            send_gui_event({"event": "preview_status", "session_id": session_id, "sequence": sequence, "status": "error", "reason": reason})
        else:
            update_count += 1
            if last_text is not None and text != last_text:
                revision_count += 1
                log_metric(session_id, "preview_revision_count", sequence=sequence, revision_count=revision_count)
            last_text = text
            log_metric(session_id, "preview_update_count", sequence=sequence, update_count=update_count)
            if not first_text_recorded:
                first_text_recorded = True
                log_metric(session_id, "preview_first_text_at", sequence=sequence, duration_ms=(time.time_ns() - request_started_ns) / 1e6)
            send_gui_event({
                "event": "preview_update", "session_id": session_id,
                "sequence": sequence, "text": text,
                "window_seconds": round(window_seconds, 2),
            })
        next_window_end = end_frame + interval_frames

    if fd is not None:
        try:
            os.close(fd)
        except OSError:
            pass
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audio", type=Path)
    parser.add_argument("--session", default="")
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
    if not args.audio or not args.session:
        parser.error("--audio and --session are required")
    return run_worker(args.audio, args.session)


if __name__ == "__main__":
    sys.exit(main())
