# Qiro Phase 9 — Streaming Architecture Report

## Status

The current production path remains Groq's completed-window preview plus the existing full-recording transcription, cleanup, correction, and final insertion. No realtime speech provider is currently integrated. A provider-specific proof of concept was removed; the remaining project has no realtime recognizer configured.

The live preview visibility issue was caused by `QIRO_LIVE_PREVIEW` defaulting off. It now defaults on, and the user's Qiro config enables it. This makes the existing preview panel visible during recording. The current batch preview still waits for a complete 10-second audio window and a completed request, so this is not a streaming or sub-second solution.

## Architecture comparison

| Approach | Current evidence | Decision |
|---|---|---|
| Local `whisper.cpp` | The installed CLI is batch-oriented. Phase 8's tiny-model translation took 2.81–3.22 seconds on three short clips. No sustained local streaming test exists. | Do not integrate based on batch measurements. |
| Existing cloud batch preview | Groq receives rolling completed WAV windows and returns a complete response. Phase 8 found variable request latency and did not establish preview text quality. | Keep as the visible fallback; retain its opt-out setting. |
| Realtime cloud recognition | Requires separate provider evaluation, authorization, language-quality trials, and failure/resource testing. There is no current project integration. | No provider selected or enabled. |

## Current behavior

`pw-record` remains Qiro's single microphone process. The preview worker reads its growing WAV file and submits completed windows to the existing Groq translation endpoint. Preview text is provisional and never inserted. The authoritative final pass and one insertion remain unchanged.

## Outstanding evidence

- A realtime speech engine that delivers useful English preview for English, Hindi, and Hinglish.
- First partial measured from speech start through visible panel presentation.
- Preview-to-final quality, including names, times, numbers, and spoken corrections.
- Stop-to-final and verified target-buffer timings.
- Provider cost, network failure recovery, and five-minute resource measurements.

Phase 9 acceptance remains open until those measurements exist. See the [latency benchmark](PHASE9_LATENCY_BENCHMARK.md), [speech quality report](PHASE9_SPEECH_QUALITY_REPORT.md), and [architecture decision](PHASE9_ARCHITECTURE_DECISION.md).
