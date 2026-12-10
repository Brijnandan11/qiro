# Qiro Phase 6 — Architecture Decision

Status: implementation plan, written before Phase 6 code changes.

## Capture choice

Qiro currently starts one `pw-record` process at 16 kHz, mono, signed 16-bit
PCM and writes `$XDG_RUNTIME_DIR/qiro/clip.wav`. Phase 6 will keep that capture
process, file format, and final WAV path unchanged.

The preview worker will open this same growing WAV file read-only. It will parse
the RIFF chunks, validate the PCM format, and use `pread` to snapshot only
complete 16-bit sample frames within the data chunk. It will never pass the
incomplete original WAV to ffmpeg or the API. Each snapshot is wrapped as a
separate complete WAV in memory and uploaded as a preview-only request. The
final pipeline still waits for `pw-record` to finalize the original file and
then processes that whole file using the current Qiro code.

This avoids a second microphone client, a capture tee, changes to the final
recording format, and concurrent reads of unfinished WAV metadata. If the
format/header is unsupported or incomplete, preview pauses/fails safely while
recording continues.

## Alternatives considered

1. **Tee a single capture stream.** Safe in principle, but would restructure
   recorder process ownership, stop signaling, and final WAV creation.
2. **A second processing pipeline attached to PipeWire.** Rejected because it
   risks opening a competing microphone capture stream.
3. **Read finalized PCM frames from the existing growing WAV.** Chosen because
   it preserves the current recorder and final file. Reads are bounded,
   aligned to complete PCM frames, and used only to create independent preview
   windows.

## Preview request and reconciliation

Use the existing Groq account and `curl`, calling the already-used
`/audio/translations` endpoint with `whisper-large-v3`. This endpoint is the
explicit English translation path already used by Qiro's `translate_audio()`
fallback; the preview will not assume `/audio/transcriptions` translates.
Preview does not run the chat cleanup request. It therefore makes one API
request per rolling window, while the final translation/cleanup path remains
authoritative and unchanged.

The initial defaults are a 10-second window, 8-second update interval, 2-second
overlap, 20-second request timeout, and one in-flight request. The settings are
coupled (`window = interval + overlap`) so the rolling windows have the stated
overlap. A worker never queues missed windows: after a slow request it skips
to the newest complete window. The UI labels this as a **recent-window preview**;
each accepted response replaces the previous preview instead of blindly
concatenating translated chunks.

## Session and UI behavior

Each recording receives a session ID; each preview request has a sequence
number. A single background worker serializes requests. The GTK tray daemon
receives JSON events over its existing Unix socket and renders a separate
non-focusable LayerShell preview panel. The panel holds text only in memory and
never types it into the focused application or writes it to transcript history.

Stop first disables new windows and terminates any in-flight curl request
without waiting. The UI dismisses/marks the provisional preview as finalizing.
The existing whole-recording pipeline then runs as before and inserts once.
Session and sequence checks reject late or old events. Preview startup, parsing,
network, and UI errors do not change final recording or transcription behavior.

## Measurement and constraints

Preview counters and stage timestamps contain metadata only. Audio chunks and
response text are held only in memory and are not written to logs or benchmark
results. Preview is opt-in. Real microphone/API validation is a separate
acceptance step; mocked tests do not establish translation quality.
