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


def load_audio_metadata(trace_path):
    audit_path = trace_path.parent / "audit.jsonl"
    if not audit_path.is_file():
        return []
    rows = []
    for line in audit_path.read_text(errors="replace").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if row.get("event") == "audio_metadata":
            rows.append(row)
    return rows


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


def breakdown(run, audio_metadata=None, run_index=0):
    """Return the measured per-phase milliseconds for one dictation cycle."""
    end = last_event(run, "pipeline", "end", require="total_ms") or {}
    out = {key: num(end.get(f"{key}_ms")) for key, _ in PHASES}
    out["finalize"] = num(end.get("finalize_ms"))
    # pipeline_ms starts after the recorder is finalized; the total the user
    # feels also includes Stop -> finalize, so keep both.
    out["pipeline"] = num(end.get("total_ms"))
    out["total"] = out["finalize"] + out["pipeline"]
    start = last_event(run, "pipeline", "start") or {}
    decision = last_event(run, "pipeline", "cleanup_decision") or {}
    out["mode"] = start.get("mode", "unknown")
    out["benchmark_id"] = start.get("benchmark_id", "unset")
    out["benchmark_language"] = start.get("benchmark_language", "unknown")
    out["benchmark_category"] = start.get("benchmark_category", "unknown")
    out["language"] = decision.get("source_lang", "unknown")
    out["cleanup_ran"] = str(decision.get("run_cleanup", "unknown"))
    out["stt_model"] = decision.get("stt_model", end.get("stt_model", "unknown"))
    out["cleanup_reasoning"] = decision.get("cleanup_reasoning", end.get("cleanup_reasoning", "unknown"))

    whisper_curl = [ev for ev in run if ev.get("phase") == "curl" and ev.get("event") == "end"]
    if whisper_curl:
        ev = whisper_curl[-1]
        out["upload"] = num(ev.get("upload_ms"))
        out["server"] = num(ev.get("server_ms"))
        out["tls"] = num(ev.get("tls_ms"))
        out["connect"] = num(ev.get("connect_ms"))
        out["dns"] = num(ev.get("dns_ms"))
        out["http_code"] = ev.get("http_code", "unknown")
        out["upload_bytes"] = num(ev.get("upload_bytes"))
        out["connection_overhead"] = out["dns"] + out["connect"] + out["tls"]

    clean_curl = [ev for ev in run if ev.get("phase") == "clean_text_curl" and ev.get("event") == "end"]
    if clean_curl:
        ev = clean_curl[-1]
        out["cleanup_upload"] = num(ev.get("upload_ms"))
        # No streaming today, so TTFT is unavailable. Keep total server time
        # distinct instead of labelling it as first-token latency.
        out["cleanup_server"] = num(ev.get("server_ms"))
        out["cleanup_dns"] = num(ev.get("dns_ms"))
        out["cleanup_connect"] = num(ev.get("connect_ms"))
        out["cleanup_tls"] = num(ev.get("tls_ms"))
        out["cleanup_connection_overhead"] = out["cleanup_dns"] + out["cleanup_connect"] + out["cleanup_tls"]
        out["cleanup_http_code"] = ev.get("http_code", "unknown")

    for phase in ("ffmpeg", "shrink_audio", "type_text"):
        ev = last_event(run, phase, "end")
        if ev:
            out[phase] = num(ev.get("elapsed_ms"))

    meta = next((ev for ev in run if ev.get("event") == "audio_metadata"), None)
    if meta is None and audio_metadata:
        if run_index < len(audio_metadata):
            meta = audio_metadata[run_index]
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


def stats(values):
    values = [float(v) for v in values]
    if not values:
        return None
    return {"n": len(values), "min": min(values), "mean": sum(values) / len(values),
            "p50": pct(values, 50), "p95": pct(values, 95), "max": max(values)}


def grouped_summary(runs, key):
    groups = {}
    for run in runs:
        group = str(run.get(key, "unknown"))
        groups.setdefault(group, []).append(run)
    return {name: {
        "n": len(group_runs),
        "file_ready_to_insert_complete_ms": stats([r["total"] for r in group_runs if r.get("total")]),
        "cleanup_runs": sum(r.get("cleanup_ran") == "1" for r in group_runs),
        "cleanup_skips": sum(r.get("cleanup_ran") == "0" for r in group_runs),
    } for name, group_runs in groups.items()}


def duration_bucket(seconds):
    if seconds is None:
        return "unknown"
    try:
        duration = float(seconds)
    except (TypeError, ValueError):
        return "unknown"
    if duration < 5:
        return "short (<5s)"
    if duration < 20:
        return "medium (5-20s)"
    return "long (>=20s)"


def grouped_duration_summary(runs):
    mapped = []
    for run in runs:
        copy = dict(run)
        copy["duration_bucket"] = duration_bucket(copy.get("audio_seconds"))
        mapped.append(copy)
    return grouped_summary(mapped, "duration_bucket")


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
        ("  Whisper connection setup", data.get("connection_overhead", 0)),
        ("  upload", data.get("upload", 0)),
        ("  server response", data.get("server", 0)),
        ("cleanup round-trip", data.get("cleanup", 0)),
        ("  cleanup server response", data.get("cleanup_server", 0)),
        ("  cleanup connection setup", data.get("cleanup_connection_overhead", 0)),
        ("wtype/ydotool insert", data.get("insert", 0)),
        ("pipeline (finalize -> text)", data.get("pipeline", 0)),
        ("TOTAL stop -> text", total),
    ]
    for label, ms in rows:
        share = f"{ms / total * 100:5.1f}%" if total and label.startswith(("audio", "whisper", "cleanup", "wtype", "pipeline", "TOTAL")) else "     "
        print(f"  {label:<24} {ms:>6} ms  {share}")
    if data.get("upload_bytes"):
        print(f"  uploaded {data['upload_bytes']} bytes")


def print_summary(all_runs):
    print("\nSummary (n / min / mean / p50 / p95 / max ms)")
    for key, label in PHASES:
        result = stats([r[key] for r in all_runs if r.get(key)])
        if not result:
            continue
        print(f"  {label:<28} {result['n']:>3} / {result['min']:>6.0f} / {result['mean']:>6.1f} / {result['p50']:>6.0f} / {result['p95']:>6.0f} / {result['max']:>6.0f}")
    for key, label in (
        ("dns", "Whisper DNS"), ("connect", "Whisper TCP"),
        ("tls", "Whisper TLS"), ("connection_overhead", "Whisper setup total"),
        ("upload", "Whisper upload"), ("server", "Whisper server"),
        ("cleanup_dns", "Cleanup DNS"), ("cleanup_connect", "Cleanup TCP"),
        ("cleanup_tls", "Cleanup TLS"),
        ("cleanup_connection_overhead", "Cleanup setup total"),
        ("cleanup_upload", "Cleanup upload"), ("cleanup_server", "Cleanup server"),
    ):
        result = stats([r[key] for r in all_runs if r.get(key) is not None])
        if result:
            print(f"  {label:<28} {result['n']:>3} / {result['min']:>6.0f} / {result['mean']:>6.1f} / {result['p50']:>6.0f} / {result['p95']:>6.0f} / {result['max']:>6.0f}")
    audios = [float(r.get("audio_seconds") or 0) for r in all_runs if r.get("audio_seconds")]
    if audios:
        print(f"  {'audio length (s)':<28} {len(audios):>3} / {min(audios):>6.2f} / {sum(audios)/len(audios):>6.2f} / {pct(audios, 50):>6.2f} / {pct(audios, 95):>6.2f} / {max(audios):>6.2f}")
    total = len(all_runs)
    skipped = sum(r.get("cleanup_ran") == "0" for r in all_runs)
    observed = sum(r.get("cleanup_ran") in ("0", "1") for r in all_runs)
    print(f"  cleanup skip rate: {skipped}/{observed} ({(100*skipped/observed if observed else 0):.1f}%)")
    print(f"  grouped by mode: {json.dumps(grouped_summary(all_runs, 'mode'), sort_keys=True)}")
    print(f"  grouped by source language: {json.dumps(grouped_summary(all_runs, 'language'), sort_keys=True)}")
    print(f"  grouped by audio duration: {json.dumps(grouped_duration_summary(all_runs), sort_keys=True)}")


def main():
    parser = argparse.ArgumentParser(description="Analyze Qiro latency traces")
    parser.add_argument("--file", default=str(DEFAULT_TRACE), help="trace.jsonl path")
    parser.add_argument("--all", action="store_true", help="summary only")
    parser.add_argument("--json", action="store_true", help="print JSON summary")
    args = parser.parse_args()

    events = load_events(Path(args.file))
    audio_metadata = load_audio_metadata(Path(args.file))
    run_events = split_runs(events)
    runs = [breakdown(run, audio_metadata, index) for index, run in enumerate(run_events)]
    if not runs:
        sys.exit("trace has no completed pipeline run")

    if args.json:
        print(json.dumps({"runs": runs, "summary": {
            key: stats([r[key] for r in runs if r.get(key)]) for key, _ in PHASES
        }, "groups": {"mode": grouped_summary(runs, "mode"),
                     "language": grouped_summary(runs, "language"),
                     "audio_duration": grouped_duration_summary(runs)}}, indent=2))
        return

    if not args.all:
        print_run(len(runs), runs[-1])
    print_summary(runs)


if __name__ == "__main__":
    main()
