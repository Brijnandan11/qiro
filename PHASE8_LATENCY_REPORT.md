# Qiro Phase 8 — Latency Report

## Status

**Implementation and offline/API investigations complete; product acceptance remains partial.** This phase adds reproducible metadata for final stages, labels live sessions by configuration/language, and prevents cleanup retries for permanent client errors. It does not change preview defaults or speech model behavior. Real Qiro microphone timing across languages/configurations and verified application-buffer timing remain outstanding.

## Baseline and evidence boundaries

Phase 7's one real microphone session measured 17.807 s from recording start to first preview response: 10.938 s until a complete 10-second window was available, 0.001 s worker-pickup-to-request, and 6.868 s for the first API request. It did not measure compositor frame presentation. Phase 7's five prerecorded final runs took 5.38–12.24 s end to end, with 5 transcription and 9 cleanup API attempts. Those runs are a different setup from the new checks below and are not combined into a before/after claim.

Three new user recordings correspond to the prepared English, Hindi, and Hinglish references. Each is about 11–12 s. The production preview request function was exercised on the first 5/6/8/10 seconds of each file, for one attempt per language/configuration (12 requests). These are real speech clips, but they were uploaded recordings, not Qiro microphone sessions. `benchmarks/scripts/phase8_window_sweep.py` reproduces this request sweep and only emits status, character count, and timings; it does not save or print hypotheses.

## Preview window sweep

| Window / interval / overlap (s) | Language | API request (ms) | Nonempty | Window + request estimate (s) |
|---|---|---:|---:|---:|
| 10 / 8 / 2 | English | 2,678 | yes | 12.678 |
| 10 / 8 / 2 | Hindi | 6,247 | yes | 16.247 |
| 10 / 8 / 2 | Hinglish | 6,625 | yes | 16.625 |
| 8 / 6 / 2 | English | 1,428 | yes | 9.428 |
| 8 / 6 / 2 | Hindi | 8,024 | yes | 16.024 |
| 8 / 6 / 2 | Hinglish | 6,374 | yes | 14.374 |
| 6 / 4 / 2 | English | 1,192 | yes | 7.192 |
| 6 / 4 / 2 | Hindi | 3,271 | yes | 9.271 |
| 6 / 4 / 2 | Hinglish | 6,372 | yes | 12.372 |
| 5 / 4 / 1 | English | 5,885 | yes | 10.885 |
| 5 / 4 / 1 | Hindi | 2,016 | yes | 7.016 |
| 5 / 4 / 1 | Hinglish | 5,766 | yes | 10.766 |

The final column is an idealized audio-fill plus request estimate. It excludes capture startup/polling, WAV framing and preparation, socket delivery, GTK handling, and compositor display. Each cell has n=1; p50/p95 are not meaningful. Every call returned nonempty HTTP 200, but that does not establish that the words were correct. Results vary by language and window: the 5-second English request was slower than its 10-second request, while Hindi went the other way. No adaptive strategy or shorter default is justified by this sweep.

## Final path and instrumentation

The path is still `Stop → recorder finalization → optional lossless FLAC encode → transcription → gated cleanup/translation → local correction → insertion action`. Qiro now writes metadata-only `final_stage` rows for recorder finalization, encoding, transcription, cleanup, local correction, and insertion action. Final API completion rows include request duration, status, and request kind; retry scheduling records only a fixed reason code. The summary command reports per-session stage and API latency and suppresses p95 for fewer than 20 samples.

Phase 7's five prerecorded end-to-end times remain the pre-change benchmark. Phase 8's three new final-path checks were collected with the new stage ledger; they use temporary audio copies, isolated history, and a capture sink. An insertion-action duration proves only that Qiro's injector returned. **Stop-to-verified target-buffer update remains NOT VERIFIED.**

The original 9 cleanup attempts across 5 Phase 7 runs cannot be retrospectively attributed: the old metadata stored kind/status but not retry reason, and the temporary traces from those runs are not available. New sessions distinguish network errors, rate limits, provider errors, empty successful responses, and non-retryable HTTP errors.

The same three final-pipeline runs were repeated with the new stage ledger. Each used a temporary capture sink; these are file-ready-to-inject timings, not live Stop-to-output timings.

| Language | File encode | Transcription stage (API request) | Cleanup stage (API request) | Local correction | Injector action | Attempts / retries | Harness wall time |
|---|---:|---:|---:|---:|---:|---|---:|
| English | 56 ms | 5,226 ms (5,111 ms) | 702 ms (671 ms) | 1 ms | 65 ms | 2 / 0 | 6.23 s |
| Hindi | 60 ms | 1,747 ms (1,705 ms) | 641 ms (609 ms) | 2 ms | 52 ms | 2 / 0 | 2.67 s |
| Hinglish | 59 ms | 10,458 ms (10,426 ms) | 922 ms (903 ms) | 1 ms | 54 ms | 2 / 0 | 11.64 s |

One observation per language is not a median/p95 benchmark. Request time dominates local conversion, correction, and injector action in these captures. The harness wall time includes process startup; it is not a direct reproduction of the historical Phase 7 recorder-stop measurement. No repeated trials are used to claim a stable before/after speedup.

The Phase 8 sweep used 12 preview API attempts and submitted 87 seconds of audio windows (29 seconds per language, including overlap). The three final captures made 6 final API attempts (3 transcription, 3 cleanup) over about 35.1 seconds of original audio. No cleanup retry occurred in these three runs. Provider billing was not available.

## Repeated preview timing and local batch feasibility

The same uploaded speech samples were submitted three times for each of the 12 language/window combinations (36 preview calls). Every call returned nonempty HTTP 200. Per-cell medians below use n=3 and are descriptive only; with three samples they are not p95 estimates. Transcript text was discarded by the harness.

| Window / interval / overlap (s) | English median (range) ms | Hindi median (range) ms | Hinglish median (range) ms |
|---|---:|---:|---:|
| 10 / 8 / 2 | 920 (900–7,098) | 6,921 (5,943–7,524) | 5,739 (1,098–5,875) |
| 8 / 6 / 2 | 5,684 (2,243–7,422) | 1,820 (1,803–5,795) | 1,435 (1,052–6,558) |
| 6 / 4 / 2 | 5,795 (1,191–6,464) | 6,274 (762–6,397) | 859 (703–5,783) |
| 5 / 4 / 1 | 5,684 (771–6,279) | 1,396 (972–6,404) | 6,612 (5,742–6,612) |

The high within-cell spread and cross-language reversals reinforce retaining the current 10/8/2 setting until a live, reference-scored trial can assess both response timing and quality. This sweep reports API request time only; the idealized audio-fill estimate remains incomplete as an end-to-end preview measure.

An isolated `whisper.cpp` multilingual tiny-model CPU batch translation pilot was run on the three provided OGG clips. The 75 MiB model was stored under `/tmp` and removed after the measurements. At two threads, runs took 2.81 s (English), 3.11 s (Hindi), and 3.22 s (Hinglish), with peak resident memory about 206 MiB for each. This measures batch translation on these short clips, not warm/cold streaming latency, sustained CPU/power impact, or quality acceptance. The hypotheses were not retained. It does not justify replacing the current final model or wiring local inference into Qiro.

## Current conclusion

No provider, model, cleanup prompt, preview default, or final correction behavior changed. The only execution-path change is to stop cleanup retries immediately for permanent 4xx responses other than 429. Network failures, 429, 5xx, and empty 2xx results retain bounded retries. Qiro still keeps cleanup for non-English speech and retains its direct-translation fallback.

One Qiro microphone take was started, but the session/language could not be confirmed. It was canceled before finalization, and no text was inserted. It is excluded from the timing results.

Unverified: repeated Qiro microphone trials for all four configurations; a labeled live first-preview and visible-frame latency; reference-scored preview text; a robust p95; recorder-finalization-to-buffer latency; target application buffer update; and local inference quality, warm/cold split, sustained CPU/power impact, and streaming behavior.
