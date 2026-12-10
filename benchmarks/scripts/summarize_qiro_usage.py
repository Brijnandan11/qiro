#!/usr/bin/env python3
"""Print privacy-safe preview/final API counts from Qiro's JSONL metrics."""
from __future__ import annotations

import argparse
import json
import math
import os
from collections import defaultdict
from pathlib import Path
from statistics import median
from typing import Any


def read_sessions(path: Path) -> dict[str, list[dict[str, Any]]]:
    sessions: dict[str, list[dict[str, Any]]] = defaultdict(list)
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise SystemExit(f"cannot read metadata file: {exc}")
    for line_number, line in enumerate(lines, 1):
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue  # concurrent append or a truncated final row
        session = row.get("session_id")
        if isinstance(session, str) and session:
            sessions[session].append(row)
    return sessions


def metric_time(rows: list[dict[str, Any]], event: str) -> int | None:
    return next((r["ts_ns"] for r in rows if r.get("event") == event and isinstance(r.get("ts_ns"), int)), None)


def first_row(rows: list[dict[str, Any]], event: str, sequence: int | None = None) -> dict[str, Any] | None:
    return next((r for r in rows if r.get("event") == event and (sequence is None or r.get("sequence") == sequence)), None)


def latency_fields(name: str, values: list[float]) -> list[str]:
    if not values:
        return [f"{name}_n=0", f"{name}_p50_ms=NA", f"{name}_p95_ms=NA"]
    ordered = sorted(values)
    p95 = ordered[min(len(ordered) - 1, math.ceil(0.95 * len(ordered)) - 1)] if len(ordered) >= 20 else None
    return [
        f"{name}_n={len(ordered)}",
        f"{name}_p50_ms={median(ordered):.0f}",
        f"{name}_p95_ms={p95:.0f}" if p95 is not None else f"{name}_p95_ms=NA",
    ]


def summarize(session: str, rows: list[dict[str, Any]]) -> str:
    preview_requests = [r for r in rows if r.get("event") == "preview_request_completed_at"]
    durations = [r["duration_ms"] for r in preview_requests if isinstance(r.get("duration_ms"), (int, float))]
    usage = next((r for r in reversed(rows) if r.get("event") == "preview_usage"), None)
    if usage is None:
        successes = sum(200 <= int(r.get("status_code", 0)) < 300 for r in preview_requests)
        cancellations = sum(r.get("reason") == "cancelled" for r in rows if r.get("event") == "preview_request_failed")
        audio_total = sum(
            float(r.get("window_seconds", 0)) for r in rows
            if r.get("event") == "preview_chunk_ready_at" and isinstance(r.get("window_seconds"), (int, float))
        )
        start, stop = metric_time(rows, "recording_started_at"), metric_time(rows, "stop_pressed_at")
        elapsed_minutes = max((stop - start) / 60e9, 1e-9) if start and stop else 0
        usage = {
            "request_count": len(preview_requests),
            "success_count": successes,
            "failure_count": max(0, len(preview_requests) - successes - cancellations),
            "cancelled_count": cancellations,
            "audio_seconds_total": audio_total,
            "average_audio_seconds_per_request": audio_total / len(preview_requests) if preview_requests else 0,
            "requests_per_minute": len(preview_requests) / elapsed_minutes if elapsed_minutes else 0,
        }
    final = [r for r in rows if r.get("event") == "final_api_request_completed"]
    final_counts: dict[str, list[bool]] = defaultdict(list)
    for row in final:
        kind = row.get("request_kind")
        if kind in {"transcription", "cleanup", "translation"}:
            final_counts[kind].append(bool(row.get("success")))

    first_preview = metric_time(rows, "preview_first_text_at")
    recording_start = metric_time(rows, "recording_started_at")
    first_ms = (first_preview - recording_start) / 1e6 if first_preview and recording_start else None
    config = first_row(rows, "recording_started_at") or {}
    first_window = first_row(rows, "preview_chunk_ready_at", 1)
    first_request = first_row(rows, "preview_request_completed_at", 1)
    first_gtk = metric_time(rows, "preview_ui_present_call_completed_at")
    first_socket = metric_time(rows, "preview_socket_delivery_at")
    def since_start(ts: int | None) -> str:
        return f"{(ts - recording_start) / 1e6:.0f}ms" if ts and recording_start else "NA"
    stop, inserted = metric_time(rows, "stop_pressed_at"), metric_time(rows, "final_insert_completed_at")
    stop_ms = (inserted - stop) / 1e6 if inserted and stop else None
    final_detail = ",".join(
        f"{kind}={sum(ok)}/{len(ok)}" for kind, ok in sorted(final_counts.items())
    ) or "none"
    stage_rows = [r for r in rows if r.get("event") == "final_stage"]
    stage_detail = ",".join(
        f"{stage}={row.get('duration_ms', 0):.0f}ms/{row.get('outcome', 'unknown')}"
        for stage in ("stop_finalize", "wav_ready", "audio_encode", "transcription", "cleanup", "local_correction", "insertion_action")
        for row in stage_rows if row.get("stage") == stage and isinstance(row.get("duration_ms"), (int, float))
    ) or "none"
    retry_counts: dict[str, int] = defaultdict(int)
    for row in rows:
        if row.get("event") == "final_api_retry_scheduled":
            retry_counts[str(row.get("retry_reason", "unknown"))] += 1
    api_latency = {
        kind: [float(r["duration_ms"]) for r in final if r.get("request_kind") == kind and isinstance(r.get("duration_ms"), (int, float))]
        for kind in ("transcription", "cleanup", "translation")
    }
    fields = [
        f"session={session}",
        f"preview={usage.get('success_count', 0)} success/{usage.get('failure_count', 0)} failed/{usage.get('cancelled_count', 0)} cancelled",
        f"requests={usage.get('request_count', len(preview_requests))}",
        f"audio_seconds_requested={usage.get('audio_seconds_total', 0):.1f}",
        f"avg_window_seconds={usage.get('average_audio_seconds_per_request', 0):.2f}",
        f"requests_per_minute={usage.get('requests_per_minute', 0):.2f}",
        f"request_median_ms={median(durations):.0f}" if durations else "request_median_ms=NA",
        f"first_preview_ms={first_ms:.0f}" if first_ms is not None else "first_preview_ms=NA",
        f"stop_to_insert_action_ms={stop_ms:.0f}" if stop_ms is not None else "stop_to_insert_action_ms=NA",
        f"final_api={final_detail}",
        f"preview_config={config.get('chunk_seconds', 'NA')}/{config.get('interval_seconds', 'NA')}/{config.get('overlap_seconds', 'NA')}s",
        f"language_tag={config.get('language_tag', 'unknown')}",
        f"worker_pickup={since_start(metric_time(rows, 'preview_worker_pickup_at'))}",
        f"first_window_ready={since_start(metric_time(rows, 'preview_chunk_ready_at'))}",
        f"first_window_prep_ms={first_window.get('preparation_duration_ms', 'NA') if first_window else 'NA'}",
        f"first_request_ms={first_request.get('duration_ms', 'NA') if first_request else 'NA'}",
        f"first_socket_delivery={since_start(first_socket)}",
        f"first_gtk_present_call={since_start(first_gtk)}",
        f"final_stages={stage_detail}",
        "retry_reasons=" + (",".join(f"{k}:{v}" for k, v in sorted(retry_counts.items())) or "none"),
    ]
    for kind, values in api_latency.items():
        fields.extend(latency_fields(f"{kind}_request", values))
    return " ".join(fields)


def main() -> int:
    default = Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp") / "qiro" / "preview-metrics.jsonl"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--metrics", type=Path, default=default)
    args = parser.parse_args()
    sessions = read_sessions(args.metrics)
    for session, rows in sorted(sessions.items()):
        print(summarize(session, rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
