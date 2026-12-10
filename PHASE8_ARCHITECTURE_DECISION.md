# Qiro Phase 8 — Architecture Decision

## Status

**Partial implementation; quality and live acceptance remain open.** This phase adds measurements and a narrow retry correction, but does not replace the batch design or change preview settings.

## What changed

- Final-path metadata now measures recorder finalization, audio encoding, transcription, cleanup, local correction, and injector action duration. Final API request events include durations/statuses; retries include a fixed reason code. Existing preview instrumentation now labels recording language/configuration. The summary tool reports per-stage and per-request latencies, and leaves p95 blank until there are at least 20 observations.
- Cleanup no longer retries permanent HTTP client errors (non-429 4xx). It still retries network failures, HTTP 429/5xx, and empty successful responses, bounded to the existing maximum of three attempts. Cleanup remains enabled for non-English speech, final translation fallback is unchanged, and the quality-related prompt/gate/correction logic did not change.
- Added a metadata-only window sweep runner and Phase 8 latency/quality/streaming reports.

## What stayed unchanged

- Groq provider/key, Whisper Large v3 final model, capture process, growing WAV, batch preview windows, final cleanup behavior, local corrections, session/cancel protections, and final insertion mechanism.
- Preview remains opt-in with 10/8/2 defaults. No output behavior or default was changed because the available speech-quality evidence is not enough to approve a latency trade-off.
- No extra provider, account, model download, or API credential was introduced.

## Why the retry change is safe

The old cleanup loop retried all errors up to three times. A permanent 4xx such as 400/401 cannot be fixed by resending the same request; it added up to two waits and two redundant API calls before the existing fallback. The revised decision retries only transient failures or an empty 2xx response. The number of attempts stays bounded, English still falls back to its recognized text, and non-English speech still uses the direct audio-translation fallback if cleanup cannot provide English.

This change passed a stubbed HTTP 401 regression check and existing translation/cleanup/failure tests. No actual permanent 4xx response occurred in the new three-recording final run, so real-world savings from the change are not claimed.

## Measurement outcome

- Phase 7 baseline first preview response: 17.807 s, one real microphone run; visible frame not measured.
- Phase 8 one-shot 5/6/8/10-second API sweep: 12/12 nonempty results. Request duration ranged 1.192–8.024 s. Per-language changes were inconsistent; sample size was one per cell.
- Phase 8 one-shot final output checks: three recordings returned nonempty output. Metadata showed the transcription request dominates variability (one sample per language); local correction was 1–2 ms and captured injector action was 52–65 ms. The literal expected name was absent in all three, and the expected time spelling was found only in Hinglish. Token-similarity scores are exploratory, not WER or human approval. See the Phase 8 reports.
- Phase 7's 9 cleanup attempts over 5 recordings cannot be diagnosed after the fact because the previous ledger did not preserve retry reasons. Phase 8 records reasons going forward.

## Phase 9 recommendation

First complete a human-reference live microphone matrix with at least three runs per language/configuration where practical, and compare actual preview/final text against the references without saving speech in metrics. Confirm target-application buffer updates separately from injector completion. Then run a disposable local `whisper.cpp` multilingual tiny-model pilot for warm/cold latency, real-time factor, CPU/RAM/power, and English/Hindi/Hinglish quality. If that pilot is too slow or inaccurate, evaluate a dedicated streaming provider with documented partial and final speech events. Do not integrate a streaming provider or replace the final path until language quality, API usage, failure recovery, and cancellation are measured.
