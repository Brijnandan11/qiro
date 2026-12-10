# Qiro Phase 9 — Resource Report

## Status

No Phase 9 streaming or five-minute continuous load test has been run. Phase 8 previously observed a 7.5 GiB system with approximately 2.3 GiB available memory at one point in time; that is not a sustained workload profile.

The current preview reuses the existing `pw-record` capture and submits completed WAV windows. It does not start a second microphone process. Its metadata ledger does not store transcript text.

## Not measured

Realtime recognizer CPU and memory; five-minute sustained load; network bandwidth and service cost; reconnect behavior; timeout/rate-limit recovery; stop during an active stream; rapid consecutive sessions; UI frame latency; and background performance impact. Do not infer these values from the batch preview or Phase 8's short local batch-model pilot.
