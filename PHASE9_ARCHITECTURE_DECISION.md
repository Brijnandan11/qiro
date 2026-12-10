# Qiro Phase 9 — Architecture Decision

## Decision

Keep the existing Groq final pipeline and cleanup behavior. Keep the batch preview enabled by default to fix the missing visible preview, with `QIRO_LIVE_PREVIEW=0` as an opt-out. Do not switch production transcription to local or cloud streaming without latency, quality, resource, and failure evidence.

## Findings

1. The missing preview was caused by `QIRO_LIVE_PREVIEW` defaulting to `0`; it now defaults to `1`, and the user's Qiro config is set to `1`.
2. The batch preview still waits for a complete 10-second audio window and an API response. This does not meet the one-second target.
3. Local tiny-model evidence from Phase 8 was batch-only and does not establish incremental recognition performance.
4. Phase 8's final audio checks did not reliably preserve the expected name/time. No faster path has passed speech-quality acceptance.
5. Target-application buffer readback and sustained resource measurements remain unavailable.

## Remaining Phase 9 work

- Evaluate a realtime recognizer with documented partial/final events and language support.
- Obtain authorization and credentials before any new paid service or upload is used.
- Score English, Hindi, and Hinglish against references covering names, times, corrections, pauses, and code-switching.
- Measure first audio frame, first partial receipt, first visible update, stop-to-final, and verified buffer update.
- Run sustained resource, disconnection, timeout, immediate-stop, and rapid-session checks.

Phase 9 is not accepted until those tests establish a latency improvement without unacceptable quality loss.
