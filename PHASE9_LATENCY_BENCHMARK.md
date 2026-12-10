# Qiro Phase 9 — Latency Benchmark

## Status

No Phase 9 realtime latency benchmark has been run. The remaining preview path is batch-based; mock or API completion times are not evidence of visible first-text latency.

| Metric | Target | Measurement |
|---|---:|---|
| First visible text after speech starts | ~1 s | Not measured for realtime recognition. |
| Subsequent visible updates | ~1 s | Not measured. |
| Finalization after Stop | ~1 s | Not measured for a streaming recognizer. |
| Stop to verified target-buffer update | ~1 s | Not measured; no buffer readback is available. |

## Prior baseline (not comparable to future streaming trials)

Phase 7's one live batch-preview session returned its first response 17.807 seconds after recording began: 10.938 seconds to collect a complete 10-second window, followed by 6.868 seconds for the request. Phase 8's prerecorded window sweeps had highly variable request times and did not measure visible-frame presentation. See [Phase 8 latency results](PHASE8_LATENCY_REPORT.md).

Run future microphone trials with labeled language/reference information. Record capture start, first frame sent, first partial received, first visible panel update, Stop, final recognition, final insertion, and target-buffer readback separately. Publish medians and ranges; only report p95 with at least 20 observations. Do not save transcript text in metrics.
