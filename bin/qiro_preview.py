#!/usr/bin/env python3
"""Opt-in rolling-window English preview for Qiro's existing recording using Gemini Live API."""
from __future__ import annotations

import argparse
import asyncio
import io
import json
import math
import os
import signal
import socket
import struct
import sys
import time
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import websockets

RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp") / "qiro"
METRICS = RUNTIME / "preview-metrics.jsonl"
GUI_SOCKET = RUNTIME / "gui.sock"
STOP_REQUESTED = False

GEMINI_LIVE_WS_URL = "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
GEMINI_MODEL = "models/gemini-3.5-transcribe-live"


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


async def gemini_live_worker(audio_path: Path, session_id: str, api_key: str, cfg: PreviewConfig) -> int:
    """Stream audio to Gemini Live API and emit interim/final transcriptions."""
    ws_url = f"{GEMINI_LIVE_WS_URL}?key={api_key}"
    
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
    
    # Track the current window's transcriptions
    current_interim_text = ""
    current_final_text = ""
    window_started = False
    
    try:
        async with websockets.connect(ws_url) as ws:
            log_metric(session_id, "gemini_websocket_connected")
            send_gui_event({"event": "preview_status", "session_id": session_id, "status": "connected"})
            
            # Send setup message
            setup_msg = {
                "setup": {
                    "model": GEMINI_MODEL,
                    "generationConfig": {
                        "responseModalities": ["TEXT"]
                    },
                    "inputAudioTranscription": {},
                    "systemInstruction": {
                        "parts": [{"text": "You are a real-time transcription assistant. Transcribe the user's speech accurately."}]
                    }
                }
            }
            
            await ws.send(json.dumps(setup_msg))
            
            # Wait for setup complete
            response = await ws.recv()
            msg = json.loads(response)
            if "setupComplete" not in msg:
                log_metric(session_id, "preview_request_failed", reason="setup_failed")
                send_gui_event({"event": "preview_status", "session_id": session_id, "status": "error", "reason": "setup_failed"})
                return 0
            
            log_metric(session_id, "gemini_setup_complete")
            send_gui_event({"event": "preview_status", "session_id": session_id, "status": "ready"})
            
            # Send activityStart to begin VAD
            await ws.send(json.dumps({"realtimeInput": {"activityStart": {}}}))
            
            # Create a task to listen for responses
            async def listen_responses():
                nonlocal current_interim_text, current_final_text, update_count, revision_count, success_count, last_text, first_text_recorded, sequence, window_started
                async for message in ws:
                    if STOP_REQUESTED:
                        break
                    try:
                        msg = json.loads(message)
                        if "serverContent" in msg:
                            server_content = msg["serverContent"]
                            
                            # Interim transcription (partial, low-latency)
                            if "interimInputTranscription" in server_content:
                                transcription = server_content["interimInputTranscription"]
                                text = transcription.get("text", "")
                                if text:
                                    current_interim_text = text
                                    send_gui_event({
                                        "event": "preview_update",
                                        "session_id": session_id,
                                        "sequence": sequence,
                                        "text": text,
                                        "window_seconds": round(cfg.chunk_seconds, 2),
                                        "interim": True
                                    })
                            
                            # Final transcription (authoritative)
                            if "inputTranscription" in server_content:
                                transcription = server_content["inputTranscription"]
                                text = transcription.get("text", "")
                                if text:
                                    current_final_text = text
                                    success_count += 1
                                    
                                    # Only emit if different from last final text
                                    if last_text is not None and text != last_text:
                                        revision_count += 1
                                        log_metric(session_id, "preview_revision_count", sequence=sequence, revision_count=revision_count)
                                    
                                    last_text = text
                                    update_count += 1
                                    log_metric(session_id, "preview_update_count", sequence=sequence, update_count=update_count)
                                    
                                    if not first_text_recorded:
                                        first_text_recorded = True
                                    
                                    send_gui_event({
                                        "event": "preview_update",
                                        "session_id": session_id,
                                        "sequence": sequence,
                                        "text": text,
                                        "window_seconds": round(cfg.chunk_seconds, 2),
                                        "interim": False
                                    })
                            
                            # Model turn (if any response from model)
                            if "modelTurn" in server_content:
                                pass  # We only care about transcriptions
                    except json.JSONDecodeError:
                        pass
                    except Exception:
                        pass
            
            listen_task = asyncio.create_task(listen_responses())
            
            # Main loop: read audio from file and send in chunks
            while not STOP_REQUESTED:
                if fd is None:
                    try:
                        fd = os.open(audio_path, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0))
                    except OSError:
                        if time.monotonic() - opened_at > 5:
                            log_metric(session_id, "preview_request_failed", reason="audio_unavailable")
                            send_gui_event({"event": "preview_status", "session_id": session_id, "status": "error", "reason": "audio_unavailable"})
                            listen_task.cancel()
                            return 0
                        await asyncio.sleep(0.1)
                        continue
                
                try:
                    stat = os.fstat(fd)
                    if layout is None:
                        layout = parse_wav_layout(fd, stat.st_size)
                    if layout is None:
                        if time.monotonic() - opened_at > 5:
                            log_metric(session_id, "preview_request_failed", reason="audio_unavailable")
                            send_gui_event({"event": "preview_status", "session_id": session_id, "status": "error", "reason": "audio_unavailable"})
                            listen_task.cancel()
                            return 0
                        await asyncio.sleep(0.1)
                        continue
                    
                    data_offset, frame_bytes, sample_rate, channels = layout
                    available = max(0, (stat.st_size - data_offset) // frame_bytes)
                    
                    if available < next_window_end:
                        await asyncio.sleep(0.1)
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
                        await asyncio.sleep(0.05)
                        continue
                    
                except (OSError, ValueError):
                    log_metric(session_id, "preview_request_failed", reason="invalid_audio")
                    send_gui_event({"event": "preview_status", "session_id": session_id, "status": "error", "reason": "invalid_audio"})
                    listen_task.cancel()
                    return 0
                
                sequence += 1
                window_seconds = byte_count / frame_bytes / sample_rate
                request_count += 1
                audio_seconds_total += window_seconds
                log_metric(session_id, "preview_request_count", sequence=sequence, request_count=request_count)
                send_gui_event({"event": "preview_status", "session_id": session_id, "sequence": sequence, "status": "processing"})
                
                request_started_ns = time.time_ns()
                preparation_ms = max(0.0, (time.monotonic_ns() - pickup_monotonic_ns) / 1e6)
                log_metric(session_id, "preview_request_started_at", sequence=sequence, request_count=request_count,
                           preparation_duration_ms=preparation_ms)
                
                # Send audio chunk to Gemini
                audio_msg = {
                    "realtimeInput": {
                        "mediaChunks": [{
                            "mimeType": "audio/pcm;rate=16000",
                            "data": pcm.hex()
                        }]
                    }
                }
                
                await ws.send(json.dumps(audio_msg))
                window_started = True
                current_interim_text = ""
                current_final_text = ""
                
                # Wait a bit for transcription to come back
                await asyncio.sleep(0.5)
                
                log_metric(session_id, "preview_response_received_at", sequence=sequence)
                
                if STOP_REQUESTED:
                    if current_final_text or current_interim_text:
                        stale_count += 1
                        log_metric(session_id, "preview_stale_response_count", sequence=sequence, stale_count=stale_count)
                    break
                
                # If we got a final transcription, count as success
                if current_final_text:
                    success_count += 1
                else:
                    failure_count += 1
                
                elapsed_minutes = max((time.monotonic() - opened_at) / 60.0, 1e-9)
                log_metric(session_id, "preview_usage", sequence=sequence, request_count=request_count,
                           success_count=success_count, failure_count=failure_count, cancelled_count=cancelled_count,
                           audio_seconds_total=audio_seconds_total,
                           average_audio_seconds_per_request=audio_seconds_total / request_count,
                           requests_per_minute=request_count / elapsed_minutes)
                
                next_window_end = end_frame + interval_frames
            
            # Send activityEnd
            await ws.send(json.dumps({"realtimeInput": {"activityEnd": {}}}))
            
            # Wait a bit for final transcriptions
            await asyncio.sleep(1.0)
            
            listen_task.cancel()
            try:
                await listen_task
            except asyncio.CancelledError:
                pass
                
    except websockets.exceptions.ConnectionClosedError as e:
        log_metric(session_id, "preview_request_failed", reason="websocket_closed")
        send_gui_event({"event": "preview_status", "session_id": session_id, "status": "error", "reason": "websocket_closed"})
        return 0
    except Exception as e:
        log_metric(session_id, "preview_request_failed", reason="exception")
        send_gui_event({"event": "preview_status", "session_id": session_id, "status": "error", "reason": "exception"})
        return 0
    
    if fd is not None:
        try:
            os.close(fd)
        except OSError:
            pass
    return 0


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

    api_key = os.environ.get("GEMINI_API_KEY", "")
    if not api_key:
        log_metric(session_id, "preview_request_failed", reason="missing_api_key")
        send_gui_event({"event": "preview_status", "session_id": session_id, "status": "error", "reason": "missing_api_key"})
        return 0

    return asyncio.run(gemini_live_worker(audio_path, session_id, api_key, cfg))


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