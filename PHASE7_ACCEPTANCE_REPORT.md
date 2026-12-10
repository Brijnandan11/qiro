# Qiro Phase 7 — Acceptance Report

## Status

**Partial.** Phase 7 instrumentation and one reproducible lifecycle fix are implemented; automated regression and real API checks pass. A synthetic preview event was handled by the GTK widget and observed as a Hyprland layer without changing the active window. Speech-quality acceptance is not complete because the provided recordings do not include independent reference transcripts, Hinglish is not independently identified, and final text was not inserted into target application buffers. No new real-microphone trials were run for the four configurations.

Live preview remains opt-in (`QIRO_LIVE_PREVIEW=0`) and the final pipeline/default window settings are unchanged.

## What changed

- Added preview stage timings for worker pickup, window preparation, request start/completion, response parsing, socket send, and GTK `present()` call duration. `present()` completion is not treated as compositor visibility.
- Added cumulative per-session preview counts, success/failure/cancel totals, requested audio seconds, mean window duration, and requests per minute.
- Added separate final transcription/cleanup/translation API attempt events without bodies, transcript text, or credentials.
- Added [a metadata-only usage summary command](benchmarks/scripts/summarize_qiro_usage.py).
- Reproduced and fixed a start/cancel race that could launch a preview worker after cancellation. Start now checks session validity before and after publishing the worker pid; Stop/cancel invalidate the session before worker cleanup.
- Added controlled race, stop-before-window, HTTP failure continuation, usage privacy, summary, and UI-static checks.

## What did not change

- No speech provider, API key, model, final endpoint, cleanup behavior, local corrections, or final insertion path changed.
- Preview still uses one `pw-record`, the growing WAV, read-only complete PCM snapshots, one worker, and one in-flight request.
- Defaults remain 10-second window / 8-second interval / 2-second overlap. The experimental settings were not promoted because output quality was not independently assessed and the short Hindi configuration had a failed request.

## Speech and final-pipeline results

### English

- **Real API, prerecorded:** one supplied recording, 44.7 seconds, detected as English; production final pipeline completed with nonempty output in 12.24 seconds. It made one transcription and two cleanup attempts.
- **Preview API windows:** the 10-, 8-, 6-, and 5-second windows each returned nonempty output in 3/3 controlled attempts. The production preview worker also returned a nonempty preview for the first 10-second window of this recording.
- **Quality vs reference:** **NOT VERIFIED.** No independent reference text was supplied, so meaning preservation, fillers, self-corrections, names, dates, and numbers were not scored.

### Hindi

- **Real API, prerecorded:** four supplied recordings, 11.2–23.0 seconds, detected as Hindi; all four production final-pipeline runs completed with nonempty output. Wall time ranged from 5.38 to 10.86 seconds; API attempts ranged from 2 to 4, including cleanup retries.
- **Preview API windows:** 10-, 8-, and 6-second windows returned nonempty output in 3/3 attempts each. The 5-second setting returned nonempty output in 2/3 attempts; the failed attempt's precise reason was not preserved. The production worker returned nonempty 10-second previews for all four Hindi-detected recordings, including `jih.ogg`.
- **Quality vs reference:** **NOT VERIFIED.** The recordings have no separate reference transcript.

### Hinglish

- **NOT VERIFIED.** The `jih.ogg` sample was detected as Hindi overall. There is no independent evidence that it is a separate natural Hinglish sample or a reference transcript for its language switches and technical terms.

Preview and final responses were tested independently through their respective production request paths, but no human reference-based wording/meaning comparison was performed. Output text was not included in benchmark artifacts; temporary test outputs were isolated and removed.

## Latency

### Real microphone baseline (Phase 6, one session)

The 97.7-second microphone session produced 11 successful preview updates. Timestamp split for the first update:

| Stage | Time |
|---|---:|
| Recording start to first complete 10-second window observed | 10.938 s |
| Worker pickup to request start | 0.001 s |
| First API request | 6.868 s |
| Recording start to first preview update | 17.807 s |

This identifies the main measured delay as the 10-second minimum audio window plus a slow first API request. It is one run; it is not a guarantee. The new response-parse, socket, and GTK-call instrumentation was added afterward and has not been measured in a fresh live microphone session. Physical compositor presentation time remains **NOT VERIFIED**.

### Controlled real API window sweep

Three serial requests per language/configuration were sent from the same English and Hindi source recordings; only prefix-window durations varied. The 24 requests produced 23 nonempty HTTP 200 responses. Request times, expected-latency arithmetic, and evidence limits are in [PHASE7_BENCHMARK_RESULTS.md](PHASE7_BENCHMARK_RESULTS.md). These were prerecorded windows, not live microphone or same-reference speech-quality trials. Sample size is too small for p95.

No settings were promoted. A 5-second window was not reliably faster overall (especially for Hindi), and no quality comparison justified shortening the initial window.

## UI, focus, insertion, and reliability

- **Static UI checks:** preview window retains LayerShell keyboard mode `NONE` and is non-focusable; its event handler contains no text-insertion or cleanup call.
- **Actual Hyprland panel smoke test:** **PASS (state-level).** Restarted the widget from this checkout, sent a synthetic preview update through its Unix socket, observed the `qiro-live-preview` layer in `hyprctl -j layers`, observed GTK's preview `present()` handler metric, confirmed the active window address did not change, and confirmed the layer disappeared after `preview_final`. This verifies event handling and compositor layer lifecycle; no screenshot/frame-present acknowledgment was captured.
- **GTK, terminal, browser buffer insertion:** **NOT VERIFIED.** Phase 6's live final action was clipboard-based to protect the active `.env` editor. The five Phase 7 real API final-pipeline runs used a temporary capture sink, not an application buffer.
- **Scratch-window insertion attempt:** **NOT RUN.** The installed Hyprland 0.56.2 rejects the legacy `hyprctl dispatch focuswindow` syntax. The failed focus command happened before any test text was sent; the `.env` editor remained active and untouched. Retrying through pointer focus or a compositor-specific Lua dispatcher needs a safe supported method.
- **Synthetic failure coverage:** HTTP 429, 500/503, empty/malformed response, timeout, stop during request, stop before a full window, continued recording after preview HTTP failure, stale sequence/session, WAV frame alignment, and immediate cancel during startup.
- The immediate cancel/start race reproduced before the fix and passed afterward. The final pipeline remained separate from preview.
- **Widget restart, Unix socket disconnect, and actual focus/pointer pass-through:** **NOT VERIFIED.**

## API usage and cost

- Controlled preview sweep: 24 attempts, 23 nonempty responses, 174 requested audio seconds.
- The previous live session: 11 preview requests, approximately 110 seconds of audio windows across a 97.7-second recording.
- Five production final-pipeline audio runs: 14 final API attempts total (5 transcription, 9 cleanup, 0 fallback translation).
- Five production preview-worker smoke requests: all 5 returned HTTP 200 and nonempty output; prerecorded, not microphone latency.
- Current 10/8/2 setting: about 7.5 requests and 75 requested audio seconds per minute. A 10-minute take is approximately 74–75 preview requests and 740–750 requested audio seconds, plus final-pipeline calls.
- Preview and final API counts are separately recorded per session in `$XDG_RUNTIME_DIR/qiro/preview-metrics.jsonl`; run `python3 benchmarks/scripts/summarize_qiro_usage.py` for an aggregate view.
- Monetary billing was unavailable; no dollar cost is inferred.

## Tests

- Focused Python tests: **17 passed**.
- `bash test_features.sh`: **196 passed, 0 failed**.
- Bash/Python syntax checks passed.
- The existing suite continues to cover final transcription, translation, cleanup, corrections, history, and one final insertion using mocks. Real API final runs succeeded on all five supplied recordings but used an isolated sink instead of typing into the user's applications.

## Remaining acceptance items

- **NOT VERIFIED:** independent reference-based English, Hindi, and Hinglish preview/final quality.
- The repo's known scripted phrase set was compared with fresh source-language ASR for each supplied recording; no clip matched (maximum normalized similarities were 0.08 English, 0.16/0.31 Hindi clips, 0.11 Hindi voice note, 0.18 `jih.ogg`). This ASR comparison only confirms the clips are not those prepared references; it is not human ground truth.
- **NOT VERIFIED:** repeated real-microphone trials across all window configurations.
- **NOT VERIFIED:** actual frame-presentation latency, pointer pass-through, or insertion into GTK/terminal/browser buffers. The synthetic layer lifecycle and unchanged active-window state were verified as described above.
- **NOT VERIFIED:** widget restart and socket-disconnect recovery under the target desktop session.
- **NOT MEASURED:** provider billing.

Recommendation: keep preview opt-in. The implementation is stable under current automated checks and real API smoke tests, but available evidence does not establish the Phase 7 acceptance criteria for speech quality or desktop interaction.
