# Qiro Phase 7 — Inspection Findings and Test Plan

**Status:** the initial read-only inspection and test plan were recorded before Phase 7 code changes. The narrow race fix and measurement additions below were made only after the race reproduced and the baseline measurements showed missing stage/accounting data. This remains a living decision record.

## Existing architecture confirmed

- `bin/qiro` starts one `pw-record` process at 16 kHz mono s16 into the runtime `clip.wav`. Stop finalizes that file, moves it to a take path, then calls the unchanged full-audio transcription/translation, cleanup, local correction, and insertion functions.
- `bin/qiro_preview.py` reads complete PCM frames from that growing file using `pread`, creates a complete in-memory WAV window, and performs one synchronous curl request at a time to Groq `audio/translations` with `whisper-large-v3`.
- Defaults remain opt-in preview, 10-second windows, 8-second interval, 2-second overlap, 20-second timeout, and one in-flight request. Slow requests do not build a queue; the next request targets the newest available audio.
- The GUI uses a second LayerShell window with keyboard mode `NONE`; the worker and GUI exchange one JSON message per Unix socket connection. Preview text is not passed to the final pipeline.
- Preview timing metrics currently record window-ready, request-start/completion, first response, update/revision counts, stop, finalization, and final action. They do not yet isolate worker pickup, response parsing, socket send, GTK handling, actual compositor presentation, total submitted audio duration, or final-pipeline request counts.
- Existing focused tests cover WAV layout, mocked provider outcomes, stop cancellation, append-during-request, config bounds, and stale-session ordering. `test_features.sh` exercises the final pipeline with mocked curl and reports 192 passing checks in the Phase 6 baseline.

## Findings and risks to verify

1. **First preview is window-fill plus provider latency.** Re-reading the Phase 6 session rows gives 10.938 seconds from recording start to first complete window, 0.001 seconds from chunk-ready to request-start, and 6.868 seconds for the first request. These sum to 17.807 seconds. This session therefore attributes most excess over the configured 10-second window to first-request API latency, while recorder startup/polling contributes about 0.94 seconds over the nominal window. This is one run, not a general latency claim.
2. **The recorded request-duration field does not equal visible latency.** Curl duration excludes the 10-second capture wait and does not prove GTK/compositor presentation. The GUI currently has no render/presentation acknowledgment. Report UI event handling separately; mark actual visible time NOT VERIFIED unless compositor observation is available.
3. **Shorter windows are a quality trade-off.** Current validation has no reference transcripts and no isolated English/Hindi/Hinglish examples. Do not change defaults based on latency alone.
4. **Rapid start/stop is not serialized across shell invocations.** Recorder and preview pid files are shared; test immediate stop during startup and immediate restart before adding synchronization. Preserve the existing final file path.
5. **Preview worker failures have no parent supervisor.** Expected API/audio failures update the panel, but an abrupt process crash may leave no user-facing error. Test worker exit, stale pid cleanup, and next-session behavior.
6. **The socket send is best-effort and unacknowledged.** A successful send does not establish that GTK handled or displayed text. Measure send and GTK handler durations; do not call either a confirmed visible update.
7. **Usage accounting is incomplete.** `request_bytes` and request counters exist, but total audio seconds, successful/failed totals, per-session volume summaries, requests/minute, and separate final-pipeline request counts are not yet exposed.
8. **Final pipeline is out of scope for optimization.** Leave its model, endpoint selection, cleanup, local correction, and insertion behavior unchanged unless a reproduced regression demands a minimal fix.

## Phase 7 baseline checks completed before code changes

- `python3 -m unittest discover -s tests -v`: 10 passed.
- `bash test_features.sh`: 192 passed, 0 failed.
- Bash and Python syntax checks passed.
- Existing Phase 6 real-mic session: 11/11 preview requests HTTP 200, no recorded preview failures/stale events. First-window/request split above; one session only.
- No reference phrases were provided with the available recordings. Existing audio can exercise API and format handling, but cannot support a human quality comparison or the controlled language-by-language acceptance matrix.

## Test plan

### Automated baseline and focused failures

1. Run `python3 -m unittest discover -s tests -v`, syntax checks, and the required `bash test_features.sh` before behavioral changes.
2. Extend mocked tests for per-session audio/request accounting, safe stop before first window, cancellation, 429/5xx/timeout/malformed/empty outcomes, missing/malformed WAV, stale session after rapid restart, and preview-disabled behavior.
3. Retain current final-pipeline tests and verify no preview text is supplied to insertion or cleanup.

### Real API and controlled window sizes

1. Use the existing user-provided real audio only for API/path smoke tests; the clips have no independent reference transcript, so they cannot certify language quality.
2. For 10/8/2, 8/6/2, 6/4/2, and 5/4/1, use the same known English, Hindi, and Hinglish phrases, at least three runs per configuration when API limits permit.
3. Record first-window fill separately from worker pickup, request duration, parsing, socket send, GTK handler/present call, and total start-to-first-update. Report actual compositor visibility separately as NOT VERIFIED if not observable.
4. Compare provisional preview and authoritative final result independently against the human reference. Keep text out of metrics and benchmark artifacts.

### Microphone, UI, and target applications

1. Run separate reference-based English, Hindi, and Hinglish microphone sessions on Hyprland. User participation is needed to speak and confirm the reference phrases.
2. Verify panel appearance/update/clear, keyboard focus, pointer interaction, cancel, stop during request, and immediate next session.
3. Verify final insertion in GTK, terminal, and browser fields by inspecting each actual buffer. Any clipboard run is labeled clipboard-only and is not an insertion test.

### Reports and decision gates

- `PHASE7_BENCHMARK_RESULTS.md`: per-run configuration, language, duration, request count/volume, latency distributions, failures, and evidence class.
- `PHASE7_ACCEPTANCE_REPORT.md`: quality, UI, cancellation, compatibility, and unverified acceptance results.
- This document remains the architecture decision; retain the current design unless a reproduced measurement warrants a narrow change.
- Live preview stays opt-in. No window default or final-pipeline change is made without comparable quality and latency evidence.

## Decisions after Phase 7 measurements

- **Fix the reproduced late-worker race.** A deterministic test paused `start_recording` after the recorder pid was written, cancelled the recording, then resumed startup. The old code created `preview.pid` after cancellation. Session invalidation plus pre/post worker-launch checks now prevents the late worker; the regression test passes.
- **Add stage and usage metadata, not a new capture architecture.** Worker pickup/preparation, request duration, parse time, socket send, GTK present-call duration, per-session audio-window totals, and separate final API attempt categories can now be derived without storing speech content. GTK `present()` completion is not a compositor-visible acknowledgment.
- **Retain 10/8/2.** A three-attempt-per-cell real API sweep showed inconsistent request latency by language/window and a nonempty-result miss in one of three 5-second Hindi trials. It did not include reference transcripts, so it cannot justify a quality trade-off or new default.
- **Do not tune the final pipeline.** All five supplied recordings completed the current final pipeline through a temporary output sink. No measured evidence justified changing its models, cleanup, local correction, or insertion behavior.
- **Acceptance remains partial.** Uploaded samples support API smoke tests, not independent English/Hindi/Hinglish quality scoring or actual app-buffer insertion. Keep preview disabled by default until reference-based speech and compositor/application checks are available.

## Post-change verification

- Focused Python tests: 17 passed. Existing `bash test_features.sh`: 196 passed, 0 failed. Bash/Python syntax checks passed.
- The corrected cancel-during-startup regression now passes; before the guard, it reliably observed a late `preview.pid`.
- Controlled prerecorded API sweep: 24 preview attempts across 4 windows × 2 detected languages × 3 trials; 23 nonempty HTTP 200 results. The 5/4/1 Hindi row was 2/3.
- Production final pipeline and preview worker each ran on all five supplied recordings. Final pipeline: five successful runs, 14 API attempts. Preview worker: five 10-second windows, all HTTP 200/nonempty.
- These measurements still have no independent references, no isolated Hinglish evidence, and no actual target-app insertion/visual compositor confirmation. Acceptance stays partial.
