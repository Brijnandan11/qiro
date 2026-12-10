#!/usr/bin/env python3
"""
Qiro latency audit analyzer.

Reads the JSONL traces written by `QIRO_TRACE=1 qiro toggle` (and the audio
metadata from `QIRO_AUDIT=1`) and prints what actually took the time.

Usage:
    latency_audit.py                  # last run + summary for every run
    latency_audit.py --all            # summary only
    latency_audit.py --json           # machine-readable summary
    latency_audit.py --file PATH      # explicit trace file

Traces live in ${XDG_RUNTIME_DIR:-/tmp}/qiro/trace.jsonl.
No dependencies, no network, never prints the API key (it is never logged).
"""

import argparse
import json
import os
import sys
from pathlib import Path

STATE = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "qiro"
DEFAULT_TRACE = STATE / "trace.jsonl"

# Pipeline phases to summarise, in the order they happen.
PHASES = [
    ("finalize", "stop -> recorder finalized"),
    ("encode", "audio preparation (FLAC)"),
    ("whisper", "upload + Whisper"),
    ("cleanup", "cleanup / translation pass"),
    ("insert", "wtype / ydotool insert"),
    ("total", "stop -> visible text"),
]


def load_events(path: Path):
    if not path.is_file():
        sys.exit(f"no trace at {path}\nRun: QIRO_TRACE=1 QIRO_TIMING=1 qiro toggle")
    events = []
    for line in path.read_text(errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    if not events:
        sys.exit(f"trace at {path} holds no parseable events")
    return events


def split_runs(events):
    """Split the trace into dictation cycles at pipeline start events."""
    runs, current = [], []
    for ev in events:
        if ev.get("phase") == "pipeline" and ev.get("event") == "start":
            if current:
                runs.append(current)
            current = [ev]
        elif current:
            current.append(ev)
    if current:
        runs.append(current)
    return runs


def num(value, default=0):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def last_event(events, phase, event, require=None):
    for ev in reversed(events):
        if ev.get("phase") == phase and ev.get("event") == event:
            if require is None or require in ev:
                return ev
    return None


def breakdown(run):
    """Return the measured per-phase milliseconds for one dictation cycle."""
    end = last_event(run, "pipeline", "end", require="total_ms") or {}
    out = {key: num(end.get(f"{key}_ms")) for key, _ in PHASES}
    out["finalize"] = num(end.get("finalize_ms"))
    # pipeline_ms starts after the recorder is finalized; the total the user
    # feels also includes Stop -> finalize, so keep both.
    out["pipeline"] = num(end.get("total_ms"))
    out["total"] = out["finalize"] + out["pipeline"]

    whisper_curl = [ev for ev in run if ev.get("phase") == "curl" and ev.get("event") == "end"]
    if whisper_curl:
        ev = whisper_curl[-1]
        out["upload"] = num(ev.get("upload_ms"))
        out["server"] = num(ev.get("server_ms"))
        out["tls"] = num(ev.get("tls_ms"))
        out["connect"] = num(ev.get("connect_ms"))
        out["upload_bytes"] = num(ev.get("upload_bytes"))

    clean_curl = [ev for ev in run if ev.get("phase") == "clean_text_curl" and ev.get("event") == "end"]
    if clean_curl:
        ev = clean_curl[-1]
        out["cleanup_upload"] = num(ev.get("upload_ms"))
        # No streaming today: "first token" is the whole completion returning.
        out["cleanup_ttft"] = num(ev.get("ttft_ms")) or num(ev.get("server_ms"))

    for phase in ("ffmpeg", "shrink_audio", "type_text"):
        ev = last_event(run, phase, "end")
        if ev:
            out[phase] = num(ev.get("elapsed_ms"))

    meta = next((ev for ev in run if ev.get("event") == "audio_metadata"), None)
    if meta:
        out["audio_seconds"] = float(meta.get("duration_sec") or 0)
        out["audio_bytes"] = num(meta.get("size_bytes"))
        out["sample_rate"] = num(meta.get("sample_rate"))
        out["channels"] = num(meta.get("channels"))
    return out


def pct(values, p):
    if not values:
        return 0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, round((p / 100) * (len(ordered) - 1))))
    return ordered[idx]


def print_run(index, data):
    print(f"\nRun {index} — last measured cycle")
    print(f"  audio: {data.get('audio_seconds', 0):.2f}s "
          f"{data.get('sample_rate') or '?'} Hz "
          f"{data.get('channels') or '?'} ch "
          f"{data.get('audio_bytes', 0)} bytes")
    total = data.get("total") or 0
    rows = [
        ("stop -> finalized", data.get("finalize", 0)),
        ("audio prep (FLAC)", data.get("encode", 0)),
        # encode/whisper/cleanup/insert sum to pipeline_ms, below.
        ("  ffmpeg", data.get("ffmpeg", 0)),
        ("whisper round-trip", data.get("whisper", 0)),
        ("  dns+connect+tls", data.get("connect", 0)),
        ("  upload", data.get("upload", 0)),
        ("  server response", data.get("server", 0)),
        ("cleanup round-trip", data.get("cleanup", 0)),
        ("  cleanup first token*", data.get("cleanup_ttft", 0)),
        ("wtype/ydotool insert", data.get("insert", 0)),
        ("pipeline (finalize -> text)", data.get("pipeline", 0)),
        ("TOTAL stop -> text", total),
    ]
    for label, ms in rows:
        share = f"{ms / total * 100:5.1f}%" if total and label.startswith(("audio", "whisper", "cleanup", "wtype", "pipeline", "TOTAL")) else "     "
        print(f"  {label:<24} {ms:>6} ms  {share}")
    print("  * no streaming today: this is the full completion, not a first token")
    if data.get("upload_bytes"):
        print(f"  uploaded {data['upload_bytes']} bytes")


def print_summary(all_runs):
    print("\nSummary (p50 / p95 / max ms)")
    for key, label in PHASES:
        values = [num(r.get(key)) for r in all_runs if num(r.get(key))]
        if not values:
            continue
        print(f"  {label:<28} {pct(values, 50):>6} / {pct(values, 95):>6} / {max(values):>6}  (n={len(values)})")
    uploads = [num(r.get("upload")) for r in all_runs if num(r.get("upload"))]
    servers = [num(r.get("server")) for r in all_runs if num(r.get("server"))]
    if uploads:
        print(f"  {'whisper upload':<28} {pct(uploads, 50):>6} / {pct(uploads, 95):>6} / {max(uploads):>6}  (n={len(uploads)})")
    if servers:
        print(f"  {'whisper server':<28} {pct(servers, 50):>6} / {pct(servers, 95):>6} / {max(servers):>6}  (n={len(servers)})")
    audios = [float(r.get("audio_seconds") or 0) for r in all_runs if r.get("audio_seconds")]
    if audios:
        print(f"  {'audio length (s)':<28} {pct(audios, 50):>6.2f} / {pct(audios, 95):>6.2f} / {max(audios):>6.2f}")


def main():
    parser = argparse.ArgumentParser(description="Analyze Qiro latency traces")
    parser.add_argument("--file", default=str(DEFAULT_TRACE), help="trace.jsonl path")
    parser.add_argument("--all", action="store_true", help="summary only")
    parser.add_argument("--json", action="store_true", help="print JSON summary")
    args = parser.parse_args()

    events = load_events(Path(args.file))
    runs = [breakdown(run) for run in split_runs(events)]
    if not runs:
        sys.exit("trace has no completed pipeline run")

    if args.json:
        print(json.dumps({"runs": runs, "summary": {
            key: [num(r.get(key)) for r in runs if num(r.get(key))] for key, _ in PHASES
        }}, indent=2))
        return

    if not args.all:
        print_run(len(runs), runs[-1])
    print_summary(runs)


if __name__ == "__main__":
    main()
