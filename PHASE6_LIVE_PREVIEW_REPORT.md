# Qiro Phase 6 — Live English Preview

**Status: implementation, mocked regression checks, and one real microphone/API session are complete. Speech-quality acceptance is still partial:** the microphone session was classified as Hindi overall, but the English, Hindi, and Hinglish portions were not independently ground-truthed. The final text was sent to the clipboard to avoid typing into the active `.env` editor.

## Architecture and audio capture

The design decision was recorded before implementation in [PHASE6_ARCHITECTURE.md](PHASE6_ARCHITECTURE.md). Qiro keeps its existing single `pw-record` capture at 16 kHz, mono, signed 16-bit PCM and its existing `clip.wav` final-audio path. A separate background worker opens that growing file read-only, parses its RIFF chunks, snapshots only complete PCM frames with `pread`, and wraps each snapshot as a complete WAV in memory. It does not start another microphone capture, alter the original file, wait on the recorder, or pass an incomplete WAV to ffmpeg or the provider.

**Synthetic test:** focused tests validate WAV construction, RIFF layout, incomplete headers, PCM frame alignment, and bounded request configuration. They do not establish behavior with a live PipeWire file writer.

## Chunking and translation

Defaults are a 10-second audio window, an 8-second advance, 2 seconds of overlap, a 20-second timeout, and one in-flight request. Configuration is validated; the window must equal advance plus overlap. Requests run serially in one worker. If a request is slow, the worker skips missed windows and processes the newest available window instead of queuing work.

The worker calls Qiro's existing Groq `/audio/translations` endpoint with `whisper-large-v3`, the same explicit English translation route already used by Qiro's final fallback. It makes no cleanup request for preview. The panel replaces its text with the newest recent-window hypothesis; it does not join overlapping translations into a claimed full transcript.

**Estimate:** in a long recording with a responsive API, an 8-second advance can produce up to 7.5 preview requests per minute, in addition to requests in the unchanged final pipeline. Each request carries up to 10 seconds of audio, so repeated overlapping inference can process roughly 75 seconds of audio per minute of continuous recording. Actual usage depends on recording duration, request latency, failures, and stop timing. Monetary cost was not measured because this validation captured request counts and timings but no billable usage data; provider pricing can change.

## UI, sessions, and Stop behavior

The GTK widget receives preview events through its existing Unix socket and displays a separate LayerShell panel marked **LIVE PREVIEW · PROVISIONAL**. It uses keyboard mode `NONE`, is not focusable, and never invokes text insertion. Preview text is held in the widget only; it is not written to history, trace, or metrics files.

Each recording gets a session ID, and each update has a monotonically increasing sequence. The UI rejects events for other sessions and stale or duplicate sequences. Stop immediately sends a preview-stop event and signals the preview worker without waiting for it. The original recorder is then finalized and the existing whole-recording transcription, translation/cleanup, local correction, and final insertion flow proceeds unchanged. Preview text is cleared at Stop and is never fed into the final pipeline. A preview error only changes the preview panel; it does not cancel recording or the final pipeline.

## Configuration

All settings are available in the existing config/environment loading path:

| Setting | Default | Validation / effect |
| --- | ---: | --- |
| `QIRO_LIVE_PREVIEW` | `0` | Set to `1` to enable; otherwise existing recording behavior is used |
| `QIRO_PREVIEW_CHUNK_SECONDS` | `10` | 5–30 seconds |
| `QIRO_PREVIEW_INTERVAL_SECONDS` | `8` | 1–window seconds |
| `QIRO_PREVIEW_OVERLAP_SECONDS` | `2` | 0–less than window; window = interval + overlap |
| `QIRO_PREVIEW_TIMEOUT_SECONDS` | `20` | 3–60 seconds |
| `QIRO_PREVIEW_MAX_CONCURRENT_REQUESTS` | `1` | Must remain exactly one |

See [README.md](README.md) for setup and request-volume notes.

## Instrumentation and results

The metadata-only JSONL file is `$XDG_RUNTIME_DIR/qiro/preview-metrics.jsonl`. It records recording start; chunk-ready, request-start, first-preview, request-complete and request-count events; update and revision counts; stale responses; Stop; recording finalization; final transcription and cleanup completion; and final insertion action completion. It never records the API key, audio bytes, or speech text. Timestamps can be used to derive time to first preview, intervals between updates, request duration/failure rate, request count, Stop-to-insertion-action time, and final processing after WAV finalization.

| Evidence class | Result |
| --- | --- |
| Synthetic test | 10 focused Python tests passed, covering configuration bounds, WAV creation/layout, incomplete input, response parsing/statuses/timeouts, concurrent recording-file growth, stop cancellation, and session ordering. |
| Synthetic / existing regression suite | `bash test_features.sh`: 192 passed, 0 failed. Existing output, correction, multilingual, and insertion paths remained green. |
| Local syntax check | `bash -n bin/qiro` and `py_compile` for the worker, GUI, and focused tests passed. |
| Real API audio checks | Five user-provided recordings (11.2–44.7 seconds) returned HTTP 200 from `whisper-large-v3`; the provider detected one as English and four as Hindi. API elapsed time ranged from 0.94 to 3.74 seconds (median 2.12 seconds). The benchmark output contains no transcript text; Qiro retained the live session's final transcript in its normal history log. |
| Real API preview-window checks | The actual preview worker sent one 10-second window from English audio and one from Hindi audio. Both `/audio/translations` requests returned HTTP 200 and nonempty preview text. Worker start-to-update times were 6.05 and 1.12 seconds; these are prerecorded-window checks, not live-microphone latency. |
| Real local microphone/API measurement | One 97.7-second Qiro/PipeWire session ran with preview enabled. It produced 11 preview updates from 11 requests, all HTTP 200, with zero failures and zero stale responses. Whisper classified the overall session as Hindi. |
| Live preview latency | **Real local/API measurement:** first preview 17.807 seconds from recording start; request duration median 1.893 seconds, maximum 8.156 seconds; median interval between updates 7.458 seconds; total preview request processing time 43.754 seconds across 11 serial requests. |
| Final pipeline latency | **Real local/API measurement:** Stop to final insertion action 17.779 seconds; WAV finalization to insertion action 17.669 seconds. The final action used clipboard output to protect the active editor. |
| Human-reviewed English/Hindi/Hinglish speech | **Partially verified:** the user was prompted to speak all three, but the single merged recording was classified as Hindi overall and there was no reference transcript to verify each language segment or meaning independently. |

The existing suite prints a few missing temporary `source-language` file warnings in mocked cleanup cases; these did not fail any checks and are unrelated to the preview worker.

## Failure handling and limitations

Timeout, HTTP 429, provider 5xx, other HTTP errors, malformed/empty JSON, missing credentials, unsupported/incomplete audio, and invalid settings produce a generic preview error state and metadata reason. There is no unbounded retry loop. Stop terminates an active curl request and stale events are ignored. API cleanup is intentionally absent from preview; only the authoritative final path performs the existing cleanup behavior.

The preview shows a recent window, not a complete transcript. The actual Wayland panel was launched during the real session, but its visual placement and focus behavior were not independently inspected. One successful microphone session does not establish quality across English, Hindi, Hinglish, short/long utterances, fillers, self-corrections, numbers, or times. The real session used 11 additional preview requests; defaults can reach 7.5 requests per minute. No monetary cost was recorded.

## Phase 7 recommendations

1. Review the finalized clipboard result against what was spoken, then run separate English, Hindi, and Hinglish sessions with known short reference phrases.
2. Include short/long speech, fillers, repetitions, self-corrections, numbers, and times; inspect the preview and final output for meaning preservation.
3. Verify on the target compositor that the preview panel remains non-focusable and does not affect focused-app insertion.
4. Keep the feature opt-in until broader quality and usage checks confirm acceptable behavior.
