#!/usr/bin/env python3
"""Export anonymized Qiro timing/audio metadata to CSV; never exports text."""
import argparse
import csv
import json
from pathlib import Path

FIELDS = [
    "sample_id", "language", "source_language_detected", "category", "mode", "audio_duration_sec",
    "audio_size_bytes", "stt_model", "cleanup_reasoning", "cleanup_ran",
    "http_status", "cleanup_http_status", "whisper_dns_ms", "whisper_connect_ms", "whisper_tls_ms",
    "whisper_connection_overhead_ms", "whisper_upload_ms", "whisper_upload_bytes", "whisper_server_ms",
    "whisper_total_ms", "audio_encoding_ms", "cleanup_dns_ms",
    "cleanup_connect_ms", "cleanup_tls_ms", "cleanup_connection_overhead_ms",
    "cleanup_server_ms", "cleanup_total_ms", "insertion_ms",
    "stop_to_audio_finalized_ms", "stop_to_final_visible_text_ms",
]


def read_jsonl(path):
    rows = []
    if not path or not path.is_file():
        return rows
    for line in path.read_text(errors="replace").splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def latest(events, phase, event):
    return next((row for row in reversed(events)
                 if row.get("phase") == phase and row.get("event") == event), {})


def split_runs(events):
    runs, current = [], None
    for row in events:
        if row.get("phase") == "pipeline" and row.get("event") == "start":
            if current is not None:
                runs.append(current)
            current = [row]
        elif current is not None:
            current.append(row)
    if current is not None:
        runs.append(current)
    return runs


def n(row, key):
    try:
        return int(float(row.get(key, 0)))
    except (TypeError, ValueError):
        return 0


def create_rows(trace_rows, audit_rows):
    runs = split_runs(trace_rows)
    audio_rows = [r for r in audit_rows if r.get("event") == "audio_metadata"]
    audio_by_id = {r["benchmark_id"]: r for r in audio_rows if r.get("benchmark_id") not in (None, "unknown")}
    output = []
    for index, run in enumerate(runs):
        start = latest(run, "pipeline", "start")
        end = latest(run, "pipeline", "end")
        decision = latest(run, "pipeline", "cleanup_decision")
        whisper = latest(run, "curl", "end")
        cleanup = latest(run, "clean_text_curl", "end")
        sample_id = start.get("benchmark_id", "unset")
        if sample_id in audio_by_id:
            audio = audio_by_id[sample_id]
        elif len(audio_rows) >= 2 * len(runs):
            # Legacy replay helper emitted one explicit audit event in
            # addition to shrink_audio's event. Both were adjacent per run.
            audio = audio_rows[index * 2] if index * 2 < len(audio_rows) else {}
        else:
            audio = audio_rows[index] if index < len(audio_rows) else {}
        row = {
            "sample_id": start.get("benchmark_id", "unset"),
            "language": start.get("benchmark_language", decision.get("source_lang", "unknown")),
            "source_language_detected": decision.get("source_lang", "unknown"),
            "category": start.get("benchmark_category", "unknown"),
            "mode": start.get("mode", "unknown"),
            "audio_duration_sec": audio.get("duration_sec", ""),
            "audio_size_bytes": audio.get("size_bytes", ""),
            "stt_model": decision.get("stt_model", end.get("stt_model", "unknown")),
            "cleanup_reasoning": decision.get("cleanup_reasoning", end.get("cleanup_reasoning", "unknown")),
            "cleanup_ran": decision.get("run_cleanup", end.get("cleanup_ran", "unknown")),
            "http_status": whisper.get("http_code", "unknown"),
            "cleanup_http_status": cleanup.get("http_code", "not-requested"),
            "whisper_dns_ms": n(whisper, "dns_ms"),
            "whisper_connect_ms": n(whisper, "connect_ms"),
            "whisper_tls_ms": n(whisper, "tls_ms"),
            "whisper_upload_ms": n(whisper, "upload_ms"),
            "whisper_upload_bytes": n(whisper, "upload_bytes"),
            "whisper_server_ms": n(whisper, "server_ms"),
            "whisper_total_ms": n(end, "transcribe_ms") or n(end, "whisper_ms") or n(whisper, "elapsed_ms"),
            "audio_encoding_ms": n(end, "encode_ms"),
            "cleanup_dns_ms": n(cleanup, "dns_ms"),
            "cleanup_connect_ms": n(cleanup, "connect_ms"),
            "cleanup_tls_ms": n(cleanup, "tls_ms"),
            "cleanup_server_ms": n(cleanup, "server_ms"),
            "cleanup_total_ms": n(end, "cleanup_ms") or n(cleanup, "elapsed_ms"),
            "insertion_ms": n(end, "insert_ms"),
            "stop_to_audio_finalized_ms": n(end, "finalize_ms"),
            "file_ready_to_insert_complete_ms": n(end, "file_ready_to_insert_complete_ms") or n(end, "total_ms"),
        }
        row["whisper_connection_overhead_ms"] = (
            row["whisper_dns_ms"] + row["whisper_connect_ms"] + row["whisper_tls_ms"])
        row["cleanup_connection_overhead_ms"] = (
            row["cleanup_dns_ms"] + row["cleanup_connect_ms"] + row["cleanup_tls_ms"])
        # Explicit allowlist: transcript, error, path, and credential fields can
        # never leak from source events into the exported CSV.
        output.append({key: row.get(key, "") for key in FIELDS})
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", required=True, type=Path)
    parser.add_argument("--audit", type=Path)
    parser.add_argument("--sample-prefix", help="export only IDs beginning with this prefix")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    rows = create_rows(read_jsonl(args.trace), read_jsonl(args.audit))
    if args.sample_prefix:
        rows = [row for row in rows if row["sample_id"].startswith(args.sample_prefix)]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {len(rows)} metadata rows to {args.output}")


if __name__ == "__main__":
    main()
