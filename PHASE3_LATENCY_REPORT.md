# Qiro Phase 3 — Real-World Benchmarking & Network Optimization

Date: 2026-12-10

## Status

**Phase 3 is not complete. Real API benchmark: not measured.** The project
`.env` is present and contains a configured Groq key (the key value was not
printed or included in traces). PipeWire, `pw-record`, and a default capture
source are available. However, there are no prerecorded audio samples in the
workspace and no real dictation trace/audit files in the runtime directory.
No live speech samples have been collected, so this report does not claim a
real before/after latency improvement, cleanup skip percentage, model quality
result, or network overhead result.

The work completed here improves trace privacy and analysis, and the regression
suite uses canned responses. Those results are **local/synthetic tests**, not
real speech benchmarks.

## 1. Instrumentation and analysis changes

- Cleanup decision traces now record mode, source language (or `unknown`),
  cleanup run/skip, selected STT model, and cleanup reasoning effort.
- Trace events no longer include transcript text or raw provider error bodies.
  HTTP status and non-sensitive error flags remain available. API keys remain
  excluded.
- `latency_audit.py` now reports n, min, mean, p50, p95, and max; cleanup skip
  counts/rate; and group summaries by mode, source language, and short/medium/
  long audio duration.
- It reports Whisper and cleanup DNS, TCP, TLS, upload, server and HTTP status
  independently, calculates connection setup overhead for each request, and
  reads the paired `audit.jsonl` audio metadata.
- Cleanup server response is explicitly not called TTFT: the current request is
  non-streaming, so true time-to-first-token is unavailable.

The analyzer's audio grouping uses `<5s`, `5–20s`, and `>=20s` buckets. These
are useful report buckets, not the brief's phrase labels; benchmark phrases
should also be tagged by their planned short/medium/long language category when
reviewing results.

## 2. Benchmark results

| Result | Status |
|---|---|
| Stop-to-final-visible-text p50/p95/mean/min/max | **Not measured** — no real traces |
| Whisper upload/server/network timings | **Not measured** — no real requests |
| Cleanup request latency and skip percentage | **Not measured** — no real dictations |
| Results by English/Hindi/Hinglish or phrase length | **Not measured** |
| `reasoning_effort=low` vs `medium` A/B | **Not measured** — identical audio samples unavailable |
| Speech/translation quality differences | **Not measured** |
| WAV/FLAC sizes and encoding on actual dictations | **Not measured** in this phase |
| Connection reuse benefit | **Not measured** |

The Phase 1 report's example API timings are illustrative only and were not
used as observations here. No A/B comparison or synthetic result is presented
as a real API result.

## 3. Cleanup gate and language coverage

Local regression cases exercise clean English, fillers, repeated words, number
and time corrections, empty input, Hindi, and a romanized Hinglish example.
The existing pipeline tests verify forced cleanup, Hindi translation, and
failure fallback. The detector uses a small set of distinctive romanized Hindi
markers to conservatively keep cleanup for likely Hinglish. It cannot recognize
every mixed-language utterance. Unknown and detected non-English language
states retain cleanup; real false-skip rate is unknown without reviewed speech
samples.

Cleanup skip percentage is **not measured**. The local tests are not a
representative distribution of user dictations and must not be used to estimate
that rate.

## 4. A/B, connection, audio, and reliability decisions

- **Reasoning effort:** retain the configurable low default and medium option
  for now. No same-recording alternating A/B measurement or quality review was
  possible; therefore no latency or quality claim is made.
- **HTTP connection reuse:** not implemented. No per-request DNS/TCP/TLS
  samples exist to apply the brief's thresholds. Continue with curl until
  measurements justify the maintenance and reliability cost of a persistent
  client.
- **Audio upload:** no actual WAV/FLAC/upload measurements were available.
  Keep the existing lossless recording/encoding path.
- **Retries:** no retry behavior was changed. Existing finite retry behavior
  and cleanup fallback are covered by the local suite; real provider 429/500
  responses were not exercised here.
- **Streaming:** not implemented; final validated text continues to be inserted
  only after cleanup and local correction.

## 5. Local verification

`bash test_features.sh` → **170 passed, 0 failed**. The suite exercises stubbed
API responses, trace metadata/privacy checks, translation and cleanup routing,
model/reasoning configuration, history, insertion, and local corrections. It is
not a speech recognition or live reliability benchmark.

A one-run synthetic JSONL fixture was used to check analyzer field parsing,
connection overhead arithmetic, audio metadata joining, summary statistics,
and duration bucketing. It is not included in benchmark results and says
nothing about Groq performance.

## 6. Files changed

- `bin/qiro` — structured cleanup metadata and safer trace content.
- `latency_audit.py` — real-trace grouping/statistics and request breakdowns.
- `test_features.sh` — trace metadata and transcript privacy assertions.
- `PHASE3_LATENCY_REPORT.md` — this report.

## 7. Collecting the required real samples

The Groq credential and microphone path are available, but benchmark audio is
not. Collect the scripted speech samples on the Qiro machine:

1. Enable trace and audio metadata collection for the user's chosen test
   phrases:

   ```bash
   export QIRO_TRACE=1 QIRO_AUDIT=1 QIRO_TIMING=1
   ```

2. Use non-sensitive scripted phrases. Collect the brief's English, Hindi,
   Hinglish, filler/repetition, number/time, and self-correction cases. Keep
   separate labels/counts for short, medium, and long phrases. Review that
   transcribed output is correct before using each sample in an A/B set.
3. Inspect the reports:

   ```bash
   python3 latency_audit.py --all
   python3 latency_audit.py --json
   ```

4. For reasoning A/B, reuse the exact same recordings, alternate medium/low
   order, force cleanup, and compare both output text and cleanup latency. Keep
   separate runs/files for each configuration so results do not get mixed.
5. Consider a persistent client only after DNS+TCP+TLS overhead is repeatedly
   above 100 ms per request. Values below 50 ms favor staying with curl; values
   in between warrant more samples. Compare request and end-to-end timings
   before deciding.

The current trace and audit files contain timing and audio metadata, not full
transcripts. For speech-quality comparison, record the reviewed expected text
and Qiro output separately in a user-controlled benchmark sheet; do not put
speech text into trace logs.

## 8. Remaining bottleneck and Phase 4

The dominant real-world bottleneck cannot be identified from this environment.
Phase 4 should begin only after collecting enough real traces and reviewing
outputs. Use those results to decide whether cleanup latency, Whisper inference,
network connection setup, upload size, or audio finalization warrants focused
work. Do not change models, formats, or transport before those measurements.
