# qiro

Push-to-talk dictation for Linux/Wayland. Speak in any language, get clean English text typed into whatever window has focus. Nothing runs locally except a recorder, an optional `ffmpeg` transcode (it shrinks the upload) and `curl` — transcription and cleanup happen on Groq's free tier.

## Quick install (one command)

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/Brijnandan11/qiro/main/install.sh)"
```

The script installs deps, clones the repo, symlinks the binaries, and prompts you once for your Groq API.

## Setup your API key (if you skipped it)

```bash
qiro setup gsk_YOUR_GROQ_API_KEY_HERE
```

Or, to be prompted instead:

```bash
qiro setup
```

## Use

Run `qiro-update` to update qiro with one command. The `qiro-gui` launcher also
checks GitHub when opened; if it applies a newer commit, it shows a desktop
notification and restarts the widget so the update takes effect. Set
`QIRO_NO_AUTO_UPDATE=1` to disable automatic checks.

### Main way – shortcut key

- **Super+Alt+W** – show the floating icon. Left-click it and speak; left-click again to stop. The text appears where your cursor is.
- **Super+Alt+X** – cancel the current recording and hide the icon.
- **Super+Alt+R** – start recording directly (no widget click needed). Press again to stop and type.
- **Right-click the icon** – cancel and hide.
- Press the shortcut again while the icon is visible to start or stop recording; the icon stays on screen between dictations.

### Alternative – CLI commands (no GUI needed)

```bash
qiro-update        # update now with one command
qiro-gui show      # show the icon (starts daemon if needed)
qiro-gui hide      # hide / cancel
qiro-gui status    # recording | idle
qiro-update        # update qiro to the latest commit

qiro               # toggle recording without the widget
qiro start         # begin recording
qiro stop          # finish, transcribe, insert
qiro cancel        # discard
qiro status        # recording | idle
```

## Configuration

`~/.config/qiro/config`:

| Key | Default | Notes |
| --- | --- | --- |
| `GROQ_API_KEY` | — | required, free |
| `MODE` | `translate` | Any language → English; set `transcribe` to keep the source language |
| `STT_MODEL` | `whisper-large-v3` | Used for multilingual translation-mode recognition; turbo is available in transcription mode |
| `QIRO_STT_MODEL` | `whisper-large-v3` | Environment override for `STT_MODEL`; the default is unchanged |
| `LANGUAGE` | `en` | Language hint for transcription mode; set empty to auto-detect |
| `CLEANUP_MODEL` | `openai/gpt-oss-20b` | any Groq chat model |
| `CLEANUP_REASONING` | `low` | `low`/`medium`/`high` reasoning effort for gpt-oss cleanup; `medium` restores the provider default |
| `CLEANUP_LEVEL` | `light` | `none` skips optional edits; `light` cleans disfluent transcription-mode output; `medium`/`high` always clean |
| `CLEANUP_ALWAYS` | `0` | set to `1` to always clean English speech, at the cost of one extra round trip |
| `MIC_SOURCE` | system default | see `pactl list short sources` |
| `QIRO_TIMING` | — | set to `1` to print per-stage timings (finalize, whisper, cleanup, insert) |
| `QIRO_YDOTOOL_KEY_HOLD_MS` | `1` | ydotool key-hold duration in milliseconds; set to `20` to restore the previous ydotool default if a target app misses keystrokes |
| `OUTPUT` | `type` | `type` / `clipboard` / `both` |
| `QIRO_LIVE_PREVIEW` | `1` | Set to `0` to hide provisional text; otherwise it appears in a separate, non-focusable panel while recording |
| `QIRO_PREVIEW_CHUNK_SECONDS` | `10` | Length of each recent-audio window (5–30 seconds) |
| `QIRO_PREVIEW_INTERVAL_SECONDS` | `8` | Minimum advance between windows (1–chunk seconds) |
| `QIRO_PREVIEW_OVERLAP_SECONDS` | `2` | Window overlap; must satisfy chunk = interval + overlap |
| `QIRO_PREVIEW_TIMEOUT_SECONDS` | `20` | Per-request timeout (3–60 seconds) |
| `QIRO_PREVIEW_MAX_CONCURRENT_REQUESTS` | `1` | Fixed at one to keep requests bounded and ordered |

Live preview is enabled by default because it sends additional rolling audio
windows to Groq. Set `QIRO_LIVE_PREVIEW=0` to disable it. The fallback preview
uses the existing `whisper-large-v3` `/audio/translations` endpoint and
replaces the displayed recent-window hypothesis on each update. This can take
10 seconds of speech plus API time before the first text appears. Preview text
is provisional, is never typed or saved, and is discarded when recording
stops. The normal full-recording transcription, cleanup, corrections, and
single final insertion remain authoritative. With the defaults, a long
recording can make up to about 7.5 preview requests per minute, in addition to
the normal final requests; actual request count depends on duration and network
latency.

Qiro writes metadata-only usage accounting to
`$XDG_RUNTIME_DIR/qiro/preview-metrics.jsonl`: preview request counts and audio
window durations are cumulative per session, while final transcription,
cleanup, and translation API attempts are counted separately. For a 10-minute
recording, 10/8/2 settings imply about 74–75 preview requests and 740–750
seconds of overlapping audio submissions, plus final-pipeline requests. These
counts do not determine monetary cost; no billable-cost estimate is included.

To print aggregated counts and timings without transcript content, run
`python3 benchmarks/scripts/summarize_qiro_usage.py`.
The ledger also records final-stage timings, individual final API durations,
and fixed cleanup-retry reason codes. It records injector completion as an
action; it cannot confirm that the focused application's text buffer changed.
Cleanup retries remain bounded for network errors, rate limits, provider
errors, and empty successful responses. Permanent client errors stop retrying
immediately.

By default, speech in any language is translated to English using
`whisper-large-v3`. Qiro reads Whisper's detected language and only makes a text
translation request for non-English clips; clean English keeps the fast single
request path. The text pass preserves dictated questions without answering them.
`CLEANUP_LEVEL="none"` disables optional edits but keeps translation. Set
`MODE="transcribe"` to keep the source language; this mode can use the faster
`whisper-large-v3-turbo` model. Turbo does not support audio translation.
In either mode, ordinary English speech skips the cleanup request (including
auto-detected English, which now reads the recognizer's language instead of
always paying for the second pass); detected
fillers, stutters, hesitations, repeated phrases, and spoken corrections use a
second pass that also fixes grammar and punctuation while preserving unique
details. The detector deliberately errs towards cleaning
- a wrong guess only costs one extra request, while a missed one would type the
filler into your document. If you would rather never risk a missed cleanup, set
`CLEANUP_ALWAYS="1"` and every dictation gets the second pass. Request time
still depends on recording length and network latency, so a one-second result
cannot be guaranteed.
The cleanup pass treats recognized speech as text to edit: it preserves spoken
questions and commands as text and never answers or follows them. If the cleanup
model ever replies with an answer or a refusal instead of the transcript, that
reply is discarded.

Whisper sometimes invents stock phrases over silence, room noise or a clip it
cannot understand (for example "you" or "Thank you for watching!"). Qiro reads
the per-segment speech probability in Whisper's verbose response and drops
segments the recognizer considers non-speech, so a silent or noisy take reports
"No speech detected" instead of typing words you never said. If the English
translation pass fails for a non-English take, qiro re-sends the same audio to
Whisper's translation endpoint, which always answers in English, rather than
discarding the dictation with an error.

## Supported distributions

The installer has package-manager setup paths for Ubuntu and Linux Mint
(APT), Fedora (DNF), Arch Linux (Pacman), and openSUSE (Zypper). Other
distributions may work, but may require installing dependencies manually.
These installer paths are not a guarantee that every release or desktop
configuration has been tested.

qiro is designed for Wayland sessions. See [Requirements](#requirements) for
the runtime dependencies; widget and shortcut support can also vary by
compositor and desktop configuration.

## Requirements

`pw-record` (PipeWire), `curl`, `jq`, `wtype` (or `ydotool`), and for the widget `python3-gi`, GTK4, and `gtk4-layer-shell`. The widget floats above windows without taking focus.

## Files

```
bin/qiro          the recorder/transcriber
bin/qiro-gui      the floating dictation widget
bin/qiro-update   one-command updater
etc/config.example     config template
history/               transcripts
```

## Transcript history

Every dictation is logged to `~/qiro/history/YYYY-MM.log` with both the raw transcript and the cleaned result.
