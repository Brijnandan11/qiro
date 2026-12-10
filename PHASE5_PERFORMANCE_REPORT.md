# Qiro Phase 5 — Connection Reuse, Reliability & Insertion Optimization

Date: 2026-12-10

## Status

**Phase 5 is complete.** The paired two-stage API comparison, safe WA-2 replay,
short/medium/long visible-text benchmark, implementation changes, regression
tests, report, and live-preview architecture decision are complete. Qiro keeps
curl because the persistent client did not improve the measured pipeline after
including initial connection setup. The measured 1 ms ydotool key-hold setting
is enabled, with a documented compatibility override.

The Phase 4 phrase “file-ready to visible text” was overstated. Its stop point
was the return from Qiro's injector call, not independent observation of the
target application's text buffer. Phase 4 timings should be read as
**file-ready-to-insertion-complete**, as clarified in that report.

## 1. Baseline and scope

Before Phase 5 edits, `bash test_features.sh` passed **175 checks**. Existing
Phase 4 speech runs and their five recordings were inspected. They remain
exploratory speech-quality data: there are no independently prepared reference
transcripts, and the actual Stop-to-visible interval was not measured.

The current implementation uses separate `curl` processes for Whisper and
cleanup. Those processes cannot share a live connection. Qiro's Whisper stage
requests `verbose_json`, trims whitespace, filters segments using Whisper
metadata, removes known stock phrases and implausible-length output, then sends
the surviving text to the rest of the pipeline. A blank result already stops
before cleanup and insertion, but the trace did not say whether the provider
returned blank text or Qiro filtered all segments.

## 2. Real API connection-reuse pilot

**Measurement type: real API.** One approximately 11-second FLAC sample was
sent to the same Groq transcription endpoint with the same multipart request
body. Five cold-curl requests were alternated with five requests on one
persistent HTTP/1.1 TLS connection. A separate persistent warm-up established
the connection. The recorded run checked HTTP status and discarded response
bodies, so it did **not** validate the JSON shape. The runner now validates
response shape without printing or retaining transcript text; its validation
and malformed-response handling are covered by local unit tests. Socket
identity was checked after every persistent request.

| Request measure | Cold curl, n=5 | Persistent warm requests, n=5 |
|---|---:|---:|
| Full request p50 | 5,805 ms | 593 ms |
| Full request p95 | 7,287 ms | 653 ms |
| Setup | p50 5,223 ms; p95 5,693 ms | Initial connection setup 5,278 ms |
| Status / reuse | 5 × HTTP 200; new process per request | 5 × HTTP 200; same socket reused all 5 times |

The persistent warm-up request took 719 ms. The cold curl arm had DNS lookups
around 5.1–5.3 seconds on four of five requests; the persistent initial setup
also took 5.28 seconds. Therefore the warm-request table **does not mean Qiro
would save 5.2 seconds on every dictation**: it excludes the persistent
connection's first setup and the test has only one audio sample. Server-side
time varied as well. The pilot confirms reuse avoids connection setup on warm
requests, but does not establish a whole-dictation saving. No provider or
default model changed.

Raw metadata is in the ignored local artifact
`benchmarks/results/connection-reuse-pilot.json`; it contains status and timing
fields, not speech output or credentials. The runner is
`benchmarks/scripts/connection_reuse_experiment.py`.

### Paired two-stage pipeline comparison

**Measurement type: real API.** Three audio samples (WA-2, WA-3, WA-5) were
tested with alternating arm order. Each timed arm sent a Whisper request then
a cleanup request using the same model, prompt, reasoning setting, and exact
request body within each sample pair. To isolate cleanup latency from
Whisper's variable wording, one successful preflight Whisper response per
sample was held in memory and used as the identical cleanup input in both
arms. Timed Whisper responses were separately validated; they differed for
WA-2, showing why cleanup input was pinned. Curl used a new process/connection
per stage. The persistent arm opened one TLS connection per pair and reused it
for cleanup; initial setup is included in its total. All twelve timed requests
returned HTTP 200, and all three persistent cleanup requests reused the
connection. Results save timing, status, and equality flags only. This is a
paired two-request network experiment; cleanup did not consume each arm's
separately timed Whisper output, so the total is not a production end-to-end
replay.

| Timed request sequence | Cold curl, n=3 | Persistent including setup, n=3 |
|---|---:|---:|
| Timed two-request total p50 | 7,640 ms | 7,789 ms |
| Timed two-request total p95 | 10,007 ms | 10,162 ms |
| Connection setup p50 | 5,484 ms summed over two calls | 6,233 ms initial connection |
| Equal cleanup request payloads | 3/3 | 3/3 |
| Cleanup reused the connection | not applicable | 3/3 |

Paired total differences (persistent minus curl) were +156, +149, and
−3,909 ms. Model and network variation is large in this small sample. The
persistent median and p95 were about 150 ms slower, while it won one pair by
3.9 seconds. The decision is to **keep curl**: reuse worked, but this
experiment did not show a reliable latency gain after including initial
setup. This is not a claim that persistent connections are universally
slower. Timing-only results are in
`benchmarks/results/pipeline-connection-reuse.json`.

## 3. Empty transcription investigation and reliability changes

**Real API replay, same WA-2 audio.** The first HTTP 200 response contained
four segments; Qiro's existing confidence filters kept zero, so its usable
transcript was empty. The bounded retry on the identical FLAC kept one segment
and returned successfully. This replay attributes the reproduced empty result
to Qiro's segment filtering of provider confidence metadata, not malformed JSON
or a failed upload/network request. Segment acceptance varied across identical
requests. Phase 4 did not save segment counts, so this cannot establish that
every historical WA-2 empty result had the same cause. Transcript text was not
saved or logged, and no recognition-quality claim is made.

Qiro now:

- Validates that the response is a JSON object with a string `text` field and
  correctly typed optional language, segment, and duration fields. Malformed
  or missing-field responses fail with an HTTP-context message instead of
  silently becoming an empty successful result.
- Traces only safe reason codes and counts (`provider_empty`,
  `segments_filtered`, `hallucination`, segment counts, HTTP status, and whether
  a retry was scheduled). It no longer writes hallucination transcript text
  to trace logs.
- Retries once for a valid but empty provider response or when filtering
  removes every segment. Known stock hallucinations do not trigger a retry.
  If the retry is also empty, the caller reports no speech and inserts nothing.
- Returns only the final transcription to the pipeline, which has one insertion
  point. A successful retry therefore cannot duplicate insertion.

No keys, audio, or transcripts are added to trace or benchmark output. Existing
history behavior is unchanged. The default STT model, cleanup model, translation
path, local corrections, and final-only insertion remain unchanged.

## 4. Insertion latency

**Phase 4 measurement: real Qiro API pipeline, injector completion.** Median
insertion stage was 2,253 ms (medium reasoning) and 2,341 ms (low reasoning).
Recorded completed outputs were commonly around 96–120 characters; the
`ydotool` command itself took roughly 20–21 ms per character. WA-1 was much
longer (312–416 characters) and took 6.6–8.8 seconds to type.

Inspection found that `type_text` probes `ydotool --help` on each insertion,
sets the inter-key delay to 1 ms, and previously left ydotool's key-hold default
at 20 ms. It falls back to `wtype`; after an initial typing failure, the pipeline
waits 120 ms and tries again, then falls back to the clipboard if available.
The insertion stage timer wraps these attempts and any clipboard fallback.
New trace rows break out ydotool help-probe time, injector time, clipboard
operation time, retry sleep, and selected insertion method. None of the
behavioral controls were removed or changed.

**Local synthetic measurement: focused GTK4 buffer on Hyprland.** The exact
temporary test window was confirmed active before input. For each size, the
same synthetic phrase was typed with the old 20 ms hold and a 1 ms candidate;
the buffer callback recorded first change and exact complete text. The phrases
contained no user speech or personal content.

| Text size | Characters | 20 ms hold complete | 1 ms hold complete | Improvement |
|---|---:|---:|---:|---:|
| Short | 19 | 383.4 ms | 40.7 ms | 9.4× faster |
| Medium | 236 | 4,980.4 ms | 519.6 ms | 9.6× faster |
| Long | 824 | 17,447.2 ms | 1,812.0 ms | 9.6× faster |

All six final buffer values matched exactly. First buffer changes arrived in
1.9–2.2 ms. Qiro now requests `-H 1` when the installed ydotool supports it.
Set `QIRO_YDOTOOL_KEY_HOLD_MS=20` to restore the previous timing if an
application misses keystrokes. Older ydotool versions without the option keep
their own default. This verifies delivery in GTK4, not every target app. The
ignored timing artifact is `benchmarks/results/insertion-visible-pilot.json`.

## 5. Reliability verification

Added regression coverage for valid, empty, malformed, and missing-field
transcription responses; exactly one empty-response retry; retry exhaustion;
HTTP 429 and 503; curl timeout; injection failure; and one insertion after a
retry succeeds. A small Python test verifies same-socket reuse, response
validation, response draining, and non-2xx status handling in the experiment
client. Existing multilingual cleanup and local correction cases remain in the
suite.

Final verification: `bash test_features.sh` — **192 passed, 0 failed**.

## 6. Live-preview architecture decision

Live transcription was not implemented. The product target remains a live
English preview while speaking followed by corrected, finalized English text
after Stop. Preview must never be typed into the final-output location or
reconciled by naive concatenation.

| Approach | First preview / request cost | Language, translation, and revision risks | Assessment |
|---|---|---|---|
| Independent incremental chunks | Preview after the first chunk; one request per chunk | Each chunk lacks later context; Hindi/Hinglish translation may be inconsistent; chunk boundaries can split words and duplicate or omit phrases | Easy prototype, weak continuity; requires timestamped segment replacement |
| Overlapping chunks | Preview after first chunk; more upload bytes and requests due to overlap | Can recover boundary words, but overlapping hypotheses duplicate phrases; translated text can change across windows | Better boundary recovery, but requires alignment and replacement rules |
| Parallel preview plus current final pipeline | Preview requests run during speech; current full-clip path still runs after Stop | Hindi/Hinglish and English translation can use the known final path; preview may revise, but is isolated from final output | **Recommended first architecture.** Render preview in a separate, non-inserting area; discard it when the final pass arrives. Final latency remains separate and unchanged |
| Dedicated streaming connection | Potentially earliest partial hypotheses over one connection | Requires verified provider streaming support and language/translation behavior; partials revise, and reconnect/cost behavior needs measurement | Do not select until provider capabilities, billing, Hindi/Hinglish, and final reconciliation are validated |

For the recommended path, track `preview_first_text_ms` and `preview_revision_count`
separately from `stop_to_final_insert_complete_ms`. Keep the final full-audio
transcription, translation, cleanup, local correction, and single final
insertion authoritative. Do not merge preview strings into final output.

## 7. Completion and limits

All Phase 5 implementation, experiment, diagnosis, report, and regression-test
tasks are complete. The measurements remain exploratory: three audio pairs are
too few for a reliable tail-latency estimate, and insertion was measured in a
dedicated GTK buffer rather than every end-user application. No independently
reviewed reference meanings were provided, so speech and translation quality
were not scored. The next phase should test more target applications and
samples while keeping preview latency separate from final insertion latency.
