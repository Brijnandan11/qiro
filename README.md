# qiro

Push-to-talk dictation for Linux/Wayland and Windows 10/11. Speak in any language, and get clean text typed into whatever window has focus. Hindi speech is converted to Hinglish (Hindi in Roman script), so it can be typed into any window. Other languages keep their own script. Transcription and live preview use the Gemini Live API (`models/gemini-3.5-transcribe-live`); optional cleanup uses Groq. Audio is never spoken back, and nothing is translated to English.

**Platforms:** Linux (Wayland/Hyprland, PipeWire, GTK4 + Gtk4LayerShell) and Windows 10/11 (WASAPI via `sounddevice`, Win32 `SendInput`, global hotkeys, Tk floating widget). The same Gemini Live provider, model, cleanup and live-preview pipeline is shared by both. See [WINDOWS.md](WINDOWS.md) for Windows setup, build and known limitations.

## Download

| Your system | File to download |
| --- | --- |
| Windows 10/11 | **[QiroSetup.exe](https://github.com/Brijnandan11/qiro/releases/download/v1.0.0/QiroSetup.exe)** (one file) |
| Linux | `qiro-x86_64.AppImage` from the [releases page](https://github.com/Brijnandan11/qiro/releases) |

### Windows: one cmd line

Open cmd and paste this one line. It downloads the installer and opens it:

```cmd
curl -L -o "%TEMP%\QiroSetup.exe" https://github.com/Brijnandan11/qiro/releases/download/v1.0.0/QiroSetup.exe && start "" "%TEMP%\QiroSetup.exe"
```

Then:

1. If Windows SmartScreen shows a warning, click **More info**, then
   **Run anyway**. The installer is not code-signed.
2. On first launch, paste your Gemini API key into the setup dialog and click
   **Save**. Get a key at <https://aistudio.google.com/apikey>.
3. Open a **new** cmd window and type:

```cmd
qiro
```

The installer adds Qiro to your user PATH, so `qiro` works in any new cmd or
PowerShell window, same as on Linux. Press `Ctrl+Alt+Space` to show the widget
and start/stop recording. Press `Ctrl+Alt+X` to cancel.

Other Windows commands (optional):

```cmd
qiro setup AIza_YOUR_GEMINI_API_KEY   # save the Gemini key without the dialog
qiro status                           # recording | idle
qiro quit                             # stop the widget
```

No Python install or admin rights are needed. Uninstall removes the program
and its PATH entry, and keeps `%APPDATA%\Qiro` (config and history).

There is also `Qiro-windows-portable.zip` on the same release: unzip it and
run `Qiro\Qiro.exe` to skip the installer, the Start Menu shortcuts and the
PATH entry.

### Linux: AppImage

One file, no install steps. Download `qiro-x86_64.AppImage` from the
[releases page](https://github.com/Brijnandan11/qiro/releases), then:

```bash
chmod +x qiro-x86_64.AppImage
./qiro-x86_64.AppImage          # shows the floating widget
./qiro-x86_64.AppImage start    # or use the CLI
```

On the first start the AppImage asks for your Gemini API key and saves it to
`~/.config/qiro/config` with mode 600. It contains its own Python, GTK4 and
gtk4-layer-shell, so it runs on most 64-bit Linux distributions with Wayland
and glibc 2.39 or newer (Ubuntu 24.04 and newer, Linux Mint 22, Debian 13,
Fedora 40 and newer, openSUSE Leap 16, Arch). It still uses the microphone,
typing tool and PipeWire from your distribution.

### Build from source

Each release is built by `.github/workflows/windows.yml` when a `v*` tag is
pushed. To build locally instead, run `packaging\windows\build.ps1` (output:
`installer\QiroSetup.exe`). For source builds and Windows details, read
[WINDOWS.md](WINDOWS.md).

## Quick install (one command, Linux)

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/Brijnandan11/qiro/main/install.sh)"
```

The script installs deps, clones the repo, symlinks the binaries, and asks for
your Gemini API key (and, optionally, a Groq key).

## Setup your API keys (if you skipped it)

Save your Gemini AI Studio key (from https://aistudio.google.com/apikey).
It is required for transcription and live preview:

```bash
qiro setup AIza_YOUR_GEMINI_API_KEY
```

Or run `qiro setup` to be prompted. `qiro setup-gemini` does the same.

Optional: save a free Groq key for text cleanup:

```bash
qiro setup-groq gsk_YOUR_GROQ_API_KEY_HERE
```

Without it, cleanup is skipped.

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
| `GEMINI_API_KEY` | — | required; Gemini AI Studio key for transcription and live preview (`models/gemini-3.5-transcribe-live`) |
| `GROQ_API_KEY` | — | optional; free key for text cleanup (cleanup skipped if empty) |
| `QIRO_GEMINI_MODEL` | `models/gemini-3.5-transcribe-live` | Gemini Live transcription model; keeps the spoken language |
| `CLEANUP_MODEL` | `openai/gpt-oss-20b` | any Groq chat model |
| `CLEANUP_REASONING` | `low` | `low`/`medium`/`high` reasoning effort for gpt-oss cleanup; `medium` restores the provider default |
| `CLEANUP_LEVEL` | `light` | `none` skips optional edits; `light` cleans disfluent transcription-mode output; `medium`/`high` always clean |
| `CLEANUP_ALWAYS` | `0` | set to `1` to always clean the transcript, at the cost of one extra round trip |
| `MIC_SOURCE` | system default | see `pactl list short sources` |
| `QIRO_TIMING` | — | set to `1` to print per-stage timings (finalize, transcribe, cleanup, insert) |
| `QIRO_YDOTOOL_KEY_HOLD_MS` | `1` | ydotool key-hold duration in milliseconds (inter-key delay is already `0`); set to `20` to restore the previous ydotool default if a target app misses keystrokes |
| `OUTPUT` | `type` | `type` / `clipboard` / `both` |
| `QIRO_LIVE_PREVIEW` | `1` | Set to `0` to hide live preview; otherwise it appears in a separate, non-focusable panel while recording |
| `QIRO_PREVIEW_TIMEOUT_SECONDS` | `20` | WebSocket connect/setup timeout (3–60 seconds) |
| `QIRO_PREVIEW_MODEL` | `models/gemini-3.5-transcribe-live` | Alias for `QIRO_GEMINI_MODEL` |

Live preview is enabled by default and uses the Gemini Live API with
`GEMINI_API_KEY`. Set `QIRO_LIVE_PREVIEW=0` to disable it. The worker streams
the growing recording to `models/gemini-3.5-transcribe-live` in 100 ms PCM
chunks and shows provisional text in the spoken language as you talk. When you
stop, the worker flushes the last audio, asks for the final transcript, and
saves it so the final pipeline can type it without a second transcription
request. If that live result is unavailable, the final pipeline falls back to a
one-shot Gemini Live transcription of the complete recording. Only text is
requested; Gemini never produces audio output.

Qiro writes metadata-only usage accounting to
`$XDG_RUNTIME_DIR/qiro/preview-metrics.jsonl`: preview updates and audio
seconds are cumulative per session, while final transcription and cleanup API
attempts are counted separately. These counts do not determine monetary cost;
no billable-cost estimate is included.

The old preview window settings (`QIRO_PREVIEW_CHUNK_SECONDS`,
`QIRO_PREVIEW_INTERVAL_SECONDS`, `QIRO_PREVIEW_OVERLAP_SECONDS`,
`QIRO_PREVIEW_MAX_CONCURRENT_REQUESTS`) are still accepted and validated for
backward compatibility, but streaming no longer uses fixed windows.

To print aggregated counts and timings without transcript content, run
`python3 benchmarks/scripts/summarize_qiro_usage.py`.
The ledger also records final-stage timings, individual final API durations,
and fixed cleanup-retry reason codes. It records injector completion as an
action; it cannot confirm that the focused application's text buffer changed.
Cleanup retries remain bounded for network errors, rate limits, provider
errors, and empty successful responses, and the whole cleanup pass has a 3 s
budget before the local fallback is typed instead. A stalled IPv4 connect is
retried after 0.7 s (IPv6 is skipped). Permanent client errors stop retrying
immediately.

Speech is transcribed in the language that was spoken with Gemini Live
(`models/gemini-3.5-transcribe-live`). Translation is removed. Any Devanagari
Hindi text is transliterated to Roman Hinglish before cleanup and insertion,
so Hindi speech always appears as Hinglish in the focused window. Clean
transcripts skip the cleanup request; detected fillers, stutters, hesitations,
repeated phrases, and spoken corrections use a second pass that fixes grammar
and punctuation while preserving unique details in the same language and
script. The detector deliberately errs towards cleaning — a wrong guess only
costs one extra request, while a missed one would type the filler into your
document. If you would rather never risk a missed cleanup, set
`CLEANUP_ALWAYS="1"` and every dictation gets the second pass. Request time
still depends on recording length and network latency, so a one-second result
cannot be guaranteed.
The cleanup pass treats recognized speech as text to edit: it preserves spoken
questions and commands as text and never answers or follows them. If the cleanup
model ever replies with an answer, a refusal, or a translation instead of the
transcript, that reply is discarded and the text as spoken is used.

## Supported distributions

The installer has package-manager setup paths for Ubuntu and Linux Mint
(APT), Fedora (DNF), Arch Linux (Pacman), and openSUSE (Zypper). Other
distributions may work, but may require installing dependencies manually.
These installer paths are not a guarantee that every release or desktop
configuration has been tested.

qiro is designed for Wayland sessions. See [Requirements](#requirements) for
the runtime dependencies; widget and shortcut support can also vary by
compositor and desktop configuration.

## Build the AppImage

Docker is needed to build. The build uses Ubuntu 24.04 inside the container
(GTK 4.14 is needed by the widget) so the result also starts on newer
distributions.

```bash
./packaging/appimage/build.sh
# -> dist/qiro-x86_64.AppImage
```

The build image compiles `gtk4-layer-shell` (Ubuntu 24.04 has no package for
it) and bundles Python, PyGObject, websockets, GTK4, the GdkPixbuf loaders, the
GLib schemas and the Adwaita icons. `libc`, the graphics driver and the sound
stack stay on the host system.

If you only want to check the AppImage without installing it:

```bash
./dist/qiro-x86_64.AppImage --appimage-extract-and-run qiro --version
```

## Requirements

`pw-record` (PipeWire), `curl`, `jq`, `wtype` (or `ydotool`), and for the widget `python3-gi`, GTK4, and `gtk4-layer-shell`. The widget floats above windows without taking focus.

## Files

```
bin/qiro                 Linux recorder/transcriber (bash, PipeWire)
bin/qiro-gui(.py)        Linux floating dictation widget (GTK4)
bin/qiro_preview.py      shared Gemini Live preview/transcription worker
bin/qiro-update          one-command updater
etc/config.example       config template
qiro/                    shared Python core + Windows platform adapters
packaging/appimage/      Linux AppImage build files
packaging/windows/       PyInstaller spec, Inno Setup script, build.ps1, icon
installer/QiroSetup.exe  Windows installer output (built locally or by CI)
history/                 transcripts (Linux ~/qiro/history, Windows %APPDATA%\Qiro\history)
tests/                   unit/integration tests for both platforms
```

Windows documentation: [WINDOWS.md](WINDOWS.md). Development and architecture:
[CONTRIBUTING.md](CONTRIBUTING.md).

## Transcript history

Every dictation is logged to `~/qiro/history/YYYY-MM.log` with both the raw transcript and the cleaned result.
