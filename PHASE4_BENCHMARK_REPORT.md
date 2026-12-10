# Qiro Phase 4 — Real Speech Benchmark Report

Date: 2026-12-10

## Status and evidence

**Real API pilot completed; the full Phase 4 benchmark is not complete.** Five
user-provided audio files were processed through Qiro's existing Groq pipeline.
The pilot is exploratory: it has five distinct recordings, no short clips, no
independently supplied expected transcripts/meanings, and no confirmed human
language/category labels. It cannot establish broad quality or p50/p95 behavior
for Qiro users.

The `.env` key was used by the existing Qiro client and was never printed or
written to report/results. Original attached audio was not modified. Temporary
16 kHz mono WAV copies were used for replay. Trace data contain timings and
metadata, not transcript text.

## 1. Sample inventory

All source files were mono audio. Three MP4s contained AAC and two OGGs
contained Opus. Disposable copies were decoded to 16 kHz, mono, signed 16-bit
PCM WAV, then passed through Qiro's normal FLAC encoding and Groq requests.

| Pilot ID | Source duration | Original size | Size band |
|---|---:|---:|---|
| WA-1 | 44.715 s | 761,393 B | long (>=20 s) |
| WA-2 | 23.040 s | 407,792 B | long (>=20 s) |
| WA-3 | 15.040 s | 277,290 B | medium (5–20 s) |
| WA-4 | 11.174 s | 26,754 B | medium (5–20 s) |
| WA-5 | 17.254 s | 33,975 B | medium (5–20 s) |

No short (<5 s) recording was supplied. Whisper's detected source-language
metadata across the five paired samples was English for WA-1 and Hindi for the
other four. These are API detections, not verified language labels; no sample
was independently confirmed as Hinglish.

The balanced reasoning comparison used five completed runs per arm, one per
same WAV. One low run for WA-2 returned an empty transcript despite HTTP 200;
a repeat of that same audio completed. The first failed attempt is retained as
a reliability observation, not counted as a completed latency sample.

## 2. Method

- Used translation mode and the five original audio files, with identical
  converted WAV bytes for medium/low pairs.
- Forced cleanup in both arms (`CLEANUP_ALWAYS=1`); only reasoning effort
  changed. Order alternated across recordings, with WA-2's low arm repeated
  after its empty result.
- Measured full `transcribe_and_insert` pipeline time from when the finalized
  WAV was ready through text insertion. The recordings were already finalized,
  so **Stop-to-audio-finalized time was not measured**. Values below are
  post-file-ready processing latency, not a complete live push-to-talk
  Stop-to-visible measurement.
- Initial end-to-final and stage totals were recorded before finding the curl
  component split bug described below. Overall elapsed totals remain valid;
  the initial DNS/connect/TLS/upload/server subcomponents do not.
- Corrected request-component timings were collected for five additional
  low-reasoning runs. Four reached insertion; WA-2 again had an empty
  transcript. These five request traces provide corrected network analysis,
  not a balanced A/B set.
- p50/p95 use nearest-rank percentiles. With n=4–5, p95 is effectively the
  largest observation and is exploratory.

## 3. Real API: end-to-final pipeline latency

**Real API measurement, n=5 distinct recordings per arm.** Starts with the
finalized WAV already available; excludes recorder finalization.

| Stage | Medium reasoning | Low reasoning |
|---|---:|---:|
| Whisper total, p50 / p95 | 2,818 / 10,617 ms | 6,254 / 10,994 ms |
| Cleanup total, p50 / p95 | 1,034 / 1,755 ms | 1,046 / 5,055 ms |
| Text insertion, p50 / p95 | 2,253 / 8,852 ms | 2,341 / 6,632 ms |
| File-ready to insertion complete, p50 / p95 | 9,622 / 13,691 ms | 13,791 / 14,390 ms |
| File-ready to insertion complete, mean | 8,949 ms | 10,523 ms |

Low was not faster in this small sample. Whisper varied greatly between
requests even on identical audio, and one low attempt returned no transcript.
Cleanup p50s were similar; low had a large p95 outlier. **This is not evidence
that medium is faster or higher quality**, and it is not a basis for changing
the default. Actual live Stop-to-visible p50/p95 remain unavailable.

## 4. Real API: corrected request/network breakdown

**Real API measurement, low-reasoning replay batch.** Whisper n=5; cleanup n=4
because WA-2's empty result did not call cleanup. Values are min / mean / p50 /
p95 / max milliseconds.

| Component | Whisper, n=5 | Cleanup, n=4 |
|---|---:|---:|
| DNS | 0 / 70 / 102 / 138 / 138 | 108 / 912 / 111 / 3,310 / 3,310 |
| TCP connect | 42 / 187 / 185 / 446 / 446 | 41 / 75 / 52 / 150 / 150 |
| TLS | 60 / 79 / 66 / 140 / 140 | 72 / 122 / 130 / 155 / 155 |
| DNS + TCP + TLS | 220 / 336 / 267 / 609 / 609 | 235 / 1,109 / 291 / 3,615 / 3,615 |
| Request upload | 167 / 296 / 202 / 642 / 642 | 0 / 0 / 0 / 0 / 0 |
| Server wait after upload | 467 / 1,474 / 701 / 4,946 / 4,946 | 447 / 602 / 452 / 923 / 923 |
| Full curl request | 958 / 2,151 / 1,204 / 5,473 / 5,473 | request timing is included in cleanup stage below |

Cleanup uses a small JSON request; upload rounded to 0 ms at this timer
precision. One cleanup DNS measurement was 3.31 s; the other three were
108–118 ms. Cleanup stage totals, including retries/backoff, were 790, 859,
779, and 9,839 ms. Do not equate a cleanup stage total with a single HTTP
response.

### Instrumentation correction

The earlier trace labeled `time_pretransfer` as upload time and included
upload duration in server time. Qiro now uses curl's `time_posttransfer` to
calculate DNS, TCP, TLS, upload, server wait, and download as separate
intervals. The component table uses corrected measurements. Earlier pipeline
wall-clock totals are unaffected.

## 5. Audio upload

**Real API measurement:** FLAC upload sizes for the five corrected Whisper
requests were 763,335; 360,172; 261,098; 181,111; and 233,931 bytes. Upload
times were 642, 294, 173, 167, and 202 ms. Measured throughput was about
1.08–1.51 MB/s. Lossless FLAC encoding took 113–201 ms in the paired pipeline
runs (p50 123 ms). No alternative compression was tested; the existing lossless
path remains unchanged.

## 6. Cleanup gate and quality review

Cleanup was forced in the balanced reasoning experiment. Its skip rate is
0/10 completed runs (0%), **by design**, and does not measure normal gate
effectiveness. Normal-gate skip rate is not measured.

No expected transcript, intended meaning, or user language labels accompanied
the audio. There is no human-reviewed translation, number/time,
self-correction, filler, or readability score. HTTP 200 and non-empty output
are not quality results. A quality benchmark still needs the speaker's intended
meaning for each sample and human review of final inserted text.

Reliability observation: WA-2 got HTTP 200 but Qiro filtered its transcript as
empty in two low-arm attempts; one low retry and the medium run completed. This
sample is too small to attribute the behavior to reasoning effort (that setting
only affects cleanup), but the transcription variability warrants a larger
test.

## 7. Connection reuse and bottleneck decision

Corrected setup time (DNS+TCP+TLS) exceeded 100 ms in all five Whisper requests
and all four cleanup requests that ran. Median setup was 267 ms for Whisper
and 291 ms for cleanup, with DNS outliers up to 3.31 s. This crosses the
brief's threshold to investigate reuse, but does not measure the savings a
persistent client would deliver. Curl remains in place; a persistent client
was not implemented in this benchmarking phase.

In this pilot, Whisper was the largest p50 processing stage (2.8–6.3 s by
arm); insertion was also substantial (about 2.3 s p50), and cleanup was about
1.0 s p50. The sample is too small and variable to claim a universal dominant
bottleneck. Connection setup outliers and Whisper server wait are the most
useful Phase 5 investigations; measure insertion on a controlled target before
optimizing it.

## 8. Live-transcription feasibility

Live transcription was not implemented.

| Approach | Preview latency | Final latency and quality considerations |
|---|---|---|
| Current full-recording request | Text appears after Stop and final requests | Full utterance context supports translation and correction; current final-only behavior. |
| Independent incremental chunks | Could show text while speaking | More requests; chunk boundaries can split words/context and create repeats; reconciliation may still be needed. |
| Overlapping chunks | Earlier partials with boundary overlap | Better boundary recovery but duplicate alignment is required; more uploads and API requests. |
| Dedicated streaming STT | Potentially earliest partial hypothesis | Partials may revise; translation, Hindi/Hinglish, corrections, cost, and provider compatibility require validation. No new API/provider was added. |
| Parallel preview plus current final pass | Early preview while preserving final pass | Helps preview, not necessarily Stop-to-final time; costs extra requests and must not type unvalidated partials. |

Preview time and final corrected output time are separate goals. Keep
final-only insertion unless a later design can reconcile revisions and prevent
duplicate/corrupt text.

## 9. Implementation and verification

- Added the 35-phrase scripted set, sample tags, replay helper, CSV exporter,
  and human-review template under `benchmarks/`.
- Trace data excludes transcript and provider response text. Audio audit rows
  now include sample IDs without storing audio paths.
- Corrected curl phase timing using `time_posttransfer`.
- `bash test_features.sh`: **175 passed, 0 failed** after the timing correction.
- Python compilation, shell syntax, and `git diff --check` passed.
- Local fixtures are synthetic checks, not speech results.
- `benchmarks/results/corrected-pilot.csv` contains anonymized request metadata
  for the corrected pilot and is locally ignored by Git.

### Phase 5 measurement clarification

The historical report initially labeled this as `file-ready to final visible
text`, based on the pipeline returning from its Wayland injector call. Phase 4 did not independently
observe the target application's text buffer, so those figures are properly
described as **file-ready-to-insertion-complete**, not verified visible-text
latency. The Phase 5 report keeps this distinction and records visible-text
timing only if a focused target can be observed directly.

## 10. Phase 5 recommendation and remaining data

Run a larger labeled set, including short recordings and confirmed English,
Hindi, Hinglish, filler, repetition, number/time, and self-correction cases.
Provide expected meaning for each sample and manually review final text.
Measure normal-gate samples separately from forced-cleanup A/B.

First Phase 5 experiment: compare curl with a connection-reuse prototype on
the same WAVs, focusing on the measured DNS outliers and >100 ms setup medians.
Also investigate why identical WA-2 audio was sometimes filtered as empty. Do
not change model defaults or claim quality improvement until reviewed outputs
support it.
