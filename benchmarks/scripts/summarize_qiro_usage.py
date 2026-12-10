#!/usr/bin/env python3
"""Print privacy-safe preview/final API counts from Qiro's JSONL metrics."""
from __future__ import annotations

import argparse
import json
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
    stop, inserted = metric_time(rows, "stop_pressed_at"), metric_time(rows, "final_insert_completed_at")
    stop_ms = (inserted - stop) / 1e6 if inserted and stop else None
    final_detail = ",".join(
        f"{kind}={sum(ok)}/{len(ok)}" for kind, ok in sorted(final_counts.items())
    ) or "none"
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
    ]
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
