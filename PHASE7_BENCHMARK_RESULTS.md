# Qiro Phase 7 — Benchmark Results

## Evidence legend

- **Real microphone/API:** captured by Qiro and sent to the configured Groq API.
- **Real API, prerecorded audio:** uploaded audio processed through the production preview request function; this is not live-microphone latency.
- **Synthetic:** generated or mocked tests; not evidence of speech quality.
- **Estimate:** arithmetic derived from configuration or stage measurements.
- **Not verified:** required hardware, reference speech, visual confirmation, or application-buffer inspection was unavailable.

## Phase 6 real-microphone baseline (one run)

**Evidence:** Real microphone/API, one 97.7-second Qiro session; overall detected language Hindi. It had 11 preview attempts, 11 HTTP 200 responses, 11 updates, zero failures, and zero stale responses.

The event timestamps split the observed first-preview latency as follows:

| Stage | Measurement |
| --- | ---: |
| Recording start → first complete 10s window observed | 10.938 s |
| Worker pickup → request start | 0.001 s |
| First API request | 6.868 s |
| Recording start → first preview response/update | 17.807 s |

The first window needs 10 seconds of speech. In this run, first-request API time was the main component beyond that window. These are measurements from one session, not service guarantees. GTK compositor presentation was not acknowledged by the application, so physical visible latency is **not verified**.

## Controlled real-API window sweep

**Evidence:** Real API, prerecorded user audio; 3 serial attempts for each language/configuration (24 attempts total). Each trial used the first N seconds of the same English-detected source recording or the same Hindi-detected source recording, then submitted a complete WAV via the production `translate_chunk` function. Responses and transcript text were held in memory and not included here.

| Window / interval / overlap | Language | Runs | Nonempty HTTP success | Request p50 | Request max | Parse p50 | Window + request p50 estimate | Requests/min estimate | Audio seconds/min estimate |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 10 / 8 / 2 s | English | 3 | 3/3 | 1.925 s | 3.590 s | 0.034 ms | 11.925 s | 7.5 | 75 |
| 10 / 8 / 2 s | Hindi | 3 | 3/3 | 1.216 s | 6.130 s | 0.036 ms | 11.216 s | 7.5 | 75 |
| 8 / 6 / 2 s | English | 3 | 3/3 | 2.263 s | 5.851 s | 0.037 ms | 10.263 s | 10 | 80 |
| 8 / 6 / 2 s | Hindi | 3 | 3/3 | 1.584 s | 2.060 s | 0.036 ms | 9.584 s | 10 | 80 |
| 6 / 4 / 2 s | English | 3 | 3/3 | 5.779 s | 7.414 s | 0.036 ms | 11.779 s | 15 | 90 |
| 6 / 4 / 2 s | Hindi | 3 | 3/3 | 1.082 s | 6.038 s | 0.037 ms | 7.082 s | 15 | 90 |
| 5 / 4 / 1 s | English | 3 | 3/3 | 1.267 s | 1.977 s | 0.037 ms | 6.267 s | 15 | 75 |
| 5 / 4 / 1 s | Hindi | 3 | 2/3 | 6.598 s | 7.395 s | 0.036 ms | 11.598 s | 15 | 75 |

`Window + request p50` is only a rough first-response estimate for an idealized recording: it excludes recorder startup/polling, request-preparation overhead, socket delivery, GTK handling, and compositor display. The 5-second Hindi trials include one failed request; its specific failure reason was not preserved in the experiment summary. Sample size is three per row, too small for p95 reporting. The variable request times show provider/network variance; smaller windows did not consistently reduce first-response estimates.

**Quality trade-off:** no independent reference transcript was available for these uploaded clips. Nonempty responses do not establish meaning preservation, word boundary quality, numbers, corrections, or language-switching accuracy. The sweep is a latency/availability comparison only.

The repository's scripted phrase set was also checked against fresh source-language ASR for each recording. The highest normalized text similarities were 0.08 (English sample), 0.16 and 0.31 (two Hindi audio samples), 0.11 (Hindi voice note), and 0.18 (`jih.ogg`); none matched a scripted reference. This ASR-to-script comparison is only a reference-presence check, not a quality score or human transcript.

## Production final-pipeline runs on the five supplied recordings

**Evidence:** Real API, existing `transcribe_and_insert` path, with the output function redirected to a temporary sink so no text was typed into an application. Temporary output/history was deleted after each run. All five runs returned success and nonempty final output; this does not certify correctness.

| Detected language | Recording duration | Final path result | Final API attempts (transcription / cleanup / translation) | Wall time |
|---|---:|---|---:|---:|
| English | 44.7 s | success, output nonempty | 1 / 2 / 0 | 12.24 s |
| Hindi | 23.0 s | success, output nonempty | 1 / 1 / 0 | 5.38 s |
| Hindi | 15.0 s | success, output nonempty | 1 / 2 / 0 | 6.86 s |
| Hindi | 11.2 s | success, output nonempty | 1 / 1 / 0 | 7.59 s |
| Hindi | 17.3 s | success, output nonempty | 1 / 3 / 0 | 10.86 s |

Across these runs the final path made 14 API attempts (5 transcription, 9 cleanup, 0 fallback translation). The multiple cleanup attempts are included in usage counts; response text and billable data are not.

## Production preview-worker smoke check on all five recordings

**Evidence:** Real API, one 10-second first window per supplied recording, production worker and WAV wrapper, with socket events captured in memory rather than sent to a desktop UI. All five returned nonempty HTTP 200 previews. Request duration ranged from 0.854 to 6.419 seconds (median 5.890 seconds, n=5). The recording detected as English and four recordings detected as Hindi in the full-pipeline pass; `jih.ogg` was also detected as Hindi, so these trials do not establish a distinct Hinglish category. This checks request-path availability, not meaning accuracy or first-visible-preview time.

## API usage and scaling

- Controlled sweep: 24 preview requests attempted; 23 produced nonempty HTTP 200 responses. Requested audio volume was 174 seconds total: `(10 + 8 + 6 + 5) × 3 trials × 2 languages`.
- Phase 6 live session: 11 preview requests, about 110 audio seconds processed across a 97.7-second take.
- Current 10/8/2 configuration: about 7.5 requests and 75 seconds of submitted audio per minute of continuous recording, plus final-pipeline requests.
- **10-minute estimate:** approximately 74–75 preview requests and 740–750 audio seconds submitted (roughly 12.3–12.5 minutes of repeated audio) plus the final pipeline. Actual count depends on recording stop and request timing.
- Request counts are not billable-cost data. Monetary usage was not available and no cost is inferred.

## Configuration decision

Retain the existing 10/8/2 defaults and keep preview opt-in. The 5/4/1 setting had one Hindi request failure and lacks a reference-based quality check. The 6/4/2 and 8/6/2 latency results varied by language and API response. No evidence shows a shorter setting is a safe quality-preserving default.

## Unverified

- Same-reference English, Hindi, and Hinglish comparisons of preview vs final.
- Repeated real-microphone trials at each window size.
- p95 latency (three API attempts per cell are insufficient).
- GTK frame/compositor visible latency and pointer pass-through. A synthetic event did reach GTK, create the `qiro-live-preview` Hyprland layer, leave the active window unchanged, and clear on `preview_final`; this is state-level evidence, not a frame-present acknowledgment or pointer test.
- Direct insertion and actual buffer inspection in GTK, terminal, and browser.
- Current provider billable usage/cost.
