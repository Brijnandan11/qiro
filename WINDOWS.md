# Qiro on Windows 10/11

Qiro gives the same voice-dictation experience on Windows as on Linux: press a
global hotkey (or click the floating mic), speak, press again, and the cleaned
text is typed into whatever window has focus. Transcription and live preview
use the same Gemini Live model and the same requirement (a Gemini API key) as
Linux. Optional text cleanup uses Groq exactly as on Linux.

> **Status:** the Windows adapter is implemented and unit-tested on Linux with
> mocks, and a Windows CI workflow builds `Qiro.exe` + the installer. It has
> **not yet been run on a physical Windows 10/11 machine** in the environment
> where it was written. See [Limitations](#known-limitations) and
> [Manual test checklist](#manual-test-checklist) before treating it as
> verified on your hardware.

## Requirements

- Windows 10 (1809+) or Windows 11, x64.
- A microphone that Windows can see (Settings > System > Sound > Input).
- A Gemini API key from <https://aistudio.google.com/apikey> (required).
- Optional: a free Groq key from <https://console.groq.com/keys> for cleanup.
- For building from source: Python 3.12 x64 (with Tcl/Tk, included in the
  python.org installer), Inno Setup 6 for the installer.

Qiro uses `sounddevice` (PortAudio/WASAPI) for recording, `SendInput` with
`KEYEVENTF_UNICODE` for typing, `RegisterHotKey` for global hotkeys, and
Tkinter for the floating widget. GTK, Gtk4LayerShell, PipeWire, `wtype` and
Hyprland are **never** used on Windows.

## Install (prebuilt)

1. Download `QiroSetup.exe` from the
   [releases page](https://github.com/Brijnandan11/qiro/releases) and run it.
   It installs to `%LOCALAPPDATA%\Programs\Qiro` by default, creates Start Menu
   shortcuts, and optionally a desktop shortcut. It also adds that folder to
   your user PATH, so after install you can type `qiro` in any new cmd or
   PowerShell window (same command as Linux). No Python install and no admin
   rights are needed.
   - No installer? Use `Qiro-windows-portable.zip` from the same release:
     unzip it and run `Qiro\Qiro.exe`.
   - No release published yet? Run `packaging\windows\build.ps1` on a Windows
     machine, or download the `Qiro-windows` artifact from a green
     [Windows workflow run](https://github.com/Brijnandan11/qiro/actions/workflows/windows.yml)
     (needs a GitHub login), and run `installer\QiroSetup.exe` from there.
   - Maintainers publish a release by pushing a version tag:
     `git tag v1.0.0 && git push origin v1.0.0`.
2. On first launch, paste your Gemini API key into the setup dialog and click
   **Save**. The key is stored in `%APPDATA%\Qiro\config`.
3. Click the floating red mic (or press `Ctrl+Alt+Space`) and speak. Press
   `Ctrl+Alt+Space` again (or click the mic, or right-click / `Ctrl+Alt+X`) to
   stop or cancel.

The installer is not code-signed, so Windows SmartScreen may ask you to confirm
the publisher ("More info" > "Run anyway").

## Use

Interaction is **toggle** (press to start, press again to stop), matching the
existing Qiro model — not hold-to-talk.

| Action | Default |
| --- | --- |
| Show widget / start recording / stop recording | `Ctrl+Alt+Space` (toggle) |
| Cancel recording and hide widget | `Ctrl+Alt+X` |
| Left-click the mic | start / stop recording |
| Drag the mic | move the widget (position is remembered) |
| Right-click the mic | cancel and hide |
| `Qiro.exe start` / `stop` / `cancel` / `toggle` / `show` / `hide` / `status` / `quit` | CLI equivalents |

Change the hotkeys in `%APPDATA%\Qiro\config`, for example:

```ini
QIRO_HOTKEY_TOGGLE=ctrl+alt+space
QIRO_HOTKEY_CANCEL=ctrl+alt+x
```

Modifiers: `ctrl`, `alt`, `shift`, `win` (aliases `control`, `super`). Keys:
`a`–`z`, `0`–`9`, `f1`–`f24`, `space`, `enter`, `tab`, `esc`, `backspace`,
`delete`, `insert`, `home`, `end`, `pageup`, `pagedown`, arrows, `pause`,
`printscreen`. At least one modifier is recommended. If a combination is
already owned by another application, Qiro logs and prints a clear error and
keeps running with the other hotkey / the widget click.

While recording, a provisional live-preview panel appears near the bottom
right and streams text as you speak. The final cleaned text replaces the
preview and is typed into the focused window when you stop. Set
`QIRO_LIVE_PREVIEW=0` to disable live preview.

## Configuration

`%APPDATA%\Qiro\config` uses the same `KEY=VALUE` format and the same keys as
Linux (`etc/config.example`):

| Key | Default | Notes |
| --- | --- | --- |
| `GEMINI_API_KEY` | — | required; Gemini AI Studio key |
| `GROQ_API_KEY` | — | optional; Groq cleanup key |
| `QIRO_GEMINI_MODEL` | `models/gemini-3.5-transcribe-live` | Gemini Live transcription model |
| `CLEANUP_MODEL` | `openai/gpt-oss-20b` | Groq chat model |
| `CLEANUP_REASONING` | `low` | `low` / `medium` / `high` |
| `CLEANUP_LEVEL` | `light` | `none` / `light` / `medium` / `high` |
| `CLEANUP_ALWAYS` | `0` | `1` = always run cleanup |
| `MIC_SOURCE` | Windows default | device index or part of the device name (see `Qiro.exe devices`) |
| `OUTPUT` | `type` | `type` / `clipboard` / `both` |
| `QIRO_LIVE_PREVIEW` | `1` | `0` disables live preview |
| `QIRO_PREVIEW_TIMEOUT_SECONDS` | `20` | Gemini Live connect/setup timeout |
| `QIRO_MAX_RECORDING_SECONDS` | `600` | automatic stop after 10 minutes |
| `QIRO_HOTKEY_TOGGLE` | `ctrl+alt+space` | global toggle hotkey |
| `QIRO_HOTKEY_CANCEL` | `ctrl+alt+x` | global cancel hotkey |

Environment variables override the config file; `QIRO_CONFIG`,
`QIRO_STATE_DIR` and `QIRO_HISTORY` override paths.

### Where Qiro stores things on Windows

| Data | Path |
| --- | --- |
| Config | `%APPDATA%\Qiro\config` |
| History (raw + cleaned transcript) | `%APPDATA%\Qiro\history\YYYY-MM.log` |
| State (port, active clip, preview files) | `%LOCALAPPDATA%\Qiro\state\` |
| Logs | `%LOCALAPPDATA%\Qiro\logs\qiro.log` |
| Temporary audio | `%LOCALAPPDATA%\Qiro\audio\` |
| Cache | `%LOCALAPPDATA%\Qiro\cache\` |

Uninstalling removes the application but keeps `%APPDATA%\Qiro` (config and
history).

## CLI and first-run setup

`Qiro.exe` is a windowed executable. When run from `cmd.exe` or PowerShell it
attaches to that console for output and prompts; when double-clicked it opens
the widget and, on first run, a setup dialog.

After the installer runs, open a new cmd or PowerShell window and use `qiro`
(Windows finds `Qiro.exe` on your PATH; `Qiro.exe` also works):

```cmd
qiro setup AIza_YOUR_GEMINI_API_KEY   # or "qiro setup" to be prompted
qiro setup-groq gsk_YOUR_GROQ_KEY     # optional cleanup
qiro devices                          # list microphones ( * = default)
qiro                                  # start widget + hotkeys (default)
qiro status                           # "recording" or "idle"
qiro stop                             # stop, transcribe, clean, type
qiro quit                             # stop widget, unregister hotkeys
```

For the portable zip (no installer), run `Qiro\Qiro.exe` from the unzipped
folder instead.

Starting the widget when it is already running just shows it (a per-user
named mutex prevents duplicate daemons). CLI commands talk to the daemon over
`127.0.0.1` with the port published in `%LOCALAPPDATA%\Qiro\state\gui.port`.

## Development setup (run from source)

```powershell
git clone https://github.com/Brijnandan11/qiro.git
cd qiro
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m qiro --version
python -m qiro setup AIza_YOUR_GEMINI_API_KEY
python -m qiro            # widget + hotkeys
python -m qiro status
```

`python -m qiro --daemon` is what the launcher spawns; `--preview-worker` is
the bundled Gemini Live preview worker process.

## Build the executable

```powershell
python -m pip install -r requirements.txt -r packaging\windows\requirements-build.txt
python -m PyInstaller --noconfirm --clean packaging\windows\Qiro.spec
```

Output: `dist\Qiro\Qiro.exe` with its runtime in `dist\Qiro\_internal\`
(one-folder build; `Qiro.exe` bundles Python, `sounddevice`/PortAudio, Tk,
`websockets` and `bin/qiro_preview.py` as a hidden module; no Python
installation is needed on the target machine).

## Build the installer

Install [Inno Setup 6](https://jrsoftware.org/isinfo.php), then:

```powershell
iscc packaging\windows\Qiro.iss
# or set ISCC to the full path of ISCC.exe and run:
powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
```

Output: `installer\QiroSetup.exe`. The script installs per-user by default
(`PrivilegesRequired=lowest`), creates Start Menu and optional desktop
shortcuts, and leaves `%APPDATA%\Qiro` intact on uninstall.

`build.ps1` runs the test suite, PyInstaller and Inno Setup in one step.
`packaging/windows/make_icon.py` regenerates `qiro.ico` from
`assets/widget/idle.svg` (needs `rsvg-convert` and Pillow).

## Architecture

```text
qiro/
├── __main__.py, app.py        Windows CLI dispatcher + daemon launcher
├── platform.py                centralized platform detection + dependency check
├── paths.py                   XDG (Linux) / AppData (Windows) paths
├── config.py                  KEY=VALUE config, env precedence, key redaction
├── ipc.py                     widget IPC (Unix socket on Linux, TCP on Windows)
├── state.py                   DictationState + preview event ordering
├── cleanup.py                 cleanup decision, Groq request, fallbacks
├── preview_launcher.py        shared preview worker lifecycle + one-shot API
├── pipeline.py                platform-independent dictation state machine
└── platforms/
    ├── __init__.py            lazy platform adapter loader
    └── windows/
        ├── app.py             daemon composition (widget + hotkeys + pipeline)
        ├── audio.py           sounddevice/WASAPI recording, 16 kHz mono WAV
        ├── text_input.py      SendInput Unicode typing + clipboard
        ├── hotkeys.py         RegisterHotKey message-loop thread
        ├── overlay.py         Tk floating mic + live preview panel
        ├── server.py          loopback command/event server + gui.port
        ├── console.py         parent-console attach for CLI output
        ├── permissions.py     microphone availability/privacy guidance
        └── integration.py     startup validation + directory setup
```

Linux keeps its existing, latency-tuned implementation untouched:
`bin/qiro` (bash, PipeWire `pw-record`, `wtype`/`ydotool`, Hyprland/PipeWire)
and `bin/qiro-gui` + `bin/qiro-gui.py` (GTK4 + Gtk4LayerShell). The shared
Python pieces (`bin/qiro_preview.py`, `qiro/preview_launcher.py`,
`qiro/cleanup.py`, `qiro/pipeline.py`) keep the same Gemini endpoint, model,
request format and response parsing on both systems.

## Known limitations

- **Not yet validated on real Windows hardware.** Unit tests run on Linux and
  Windows CI with mocks/fakes; microphone capture, WASAPI device changes,
  focus/typing into real apps, hotkey conflicts, DPI/multi-monitor geometry,
  and the installer must be checked manually.
- **Elevated targets / secure desktop.** Windows UIPI blocks `SendInput` into
  windows running elevated (as administrator) unless Qiro also runs elevated;
  UAC prompts and the lock screen cannot receive simulated input. Some games
  and anti-cheat/protected apps also ignore `SendInput`. Typing is attempted
  once, retried once, then falls back to copying the text to the clipboard
  with a visible warning; if clipboard copy also fails, the widget shows the
  error and logs it.
- **Focus.** The widget uses `WS_EX_NOACTIVATE` and `ShowWindow(SW_SHOWNOACTIVATE)`
  so clicking/dragging it does not take focus. If you change focus while
  recording, the text goes to whichever window has focus when typing starts
  (same as Linux). The first-run setup dialog is a normal window.
- **Hotkeys.** `RegisterHotKey` cannot override a combination already grabbed
  by another app; registration errors are logged, printed at daemon start, and
  the other hotkey / click still works. Hotkeys are toggle, not hold-to-talk.
- **Widget rendering.** The icon is drawn on a Tk canvas rather than
  rasterising `assets/widget/*.svg`, so it matches the red/mic identity, not
  every SVG detail. `-transparentcolor` needs a normal Windows composition
  session. The process is system-DPI-aware, not per-monitor-v2; moving between
  monitors with different scaling can leave it slightly blurry until restart.
  Widget state is clamped to the virtual desktop; after a monitor is removed
  or resolution changes it re-clamps on the next show.
- **Audio format.** Recording is fixed at 16 kHz mono 16-bit PCM WAV (same as
  Linux); PortAudio/WASAPI resamples from the device's native rate. `MIC_SOURCE`
  accepts a device index or a case-insensitive substring of the name. A device
  disappearing mid-recording sets the error flag; the watcher (every 0.25 s)
  cancels and reports it. PortAudio device hot-plug is not watched while idle.
- **Cleanup duplication.** The Groq cleanup logic is ported to Python in
  `qiro/cleanup.py` so Windows does not shell out to bash/sed; it mirrors the
  Linux rules (same prompt, 3 s budget, 3 attempts, local correction/fallback)
  and is covered by vectors copied from the Linux test suite. Keep the two in
  sync if you change one.
- **Secrets.** The API key is stored as plain text in `%APPDATA%\Qiro\config`
  (same model as Linux's mode-600 file). It is never logged (errors redact it),
  embedded in the executable, or sent anywhere except the configured Gemini /
  Groq endpoints. Windows DPAPI encryption of the config file is not
  implemented.
- **Installer.** Unsigned; SmartScreen may warn. One-folder distribution
  (`Qiro.exe` + `_internal`), not a single-file exe, for faster startup and
  easier DLL/driver handling.
- **Preview transport.** The widget listens on `127.0.0.1` with an ephemeral
  port; commands are plain-text lines, events are JSON lines. It is loopback
  only and short-lived, with no authentication — another local process running
  as the same user could send commands. This matches the trust model of the
  Linux per-user Unix socket.

## Manual test checklist (physical Windows 10/11)

- [ ] Install from `QiroSetup.exe` on a clean machine without Python; app starts.
- [ ] First run shows the key dialog; key saves to `%APPDATA%\Qiro\config`.
- [ ] `Qiro.exe devices` lists microphones; recording works with default and
      with `MIC_SOURCE` set to a USB device; unplugging mid-recording shows an
      error and leaves no recording process/file.
- [ ] `Ctrl+Alt+Space` starts/stops; `Ctrl+Alt+X` cancels; a conflicting app
      hotkey produces a clear error; `quit` releases hotkeys.
- [ ] Type into Notepad, Windows Terminal, VS Code, a browser text field, and
      a chat app: English, punctuation, newlines, long paragraph, Hindi →
      Hinglish, emoji. Focus stays in the target app when clicking/dragging
      the widget.
- [ ] Elevated app (e.g. Task Manager / admin Notepad) refuses typing with a
      clear error (expected).
- [ ] Live preview appears, updates, finalizes, and never overwrites final
      text with a stale preview; `QIRO_LIVE_PREVIEW=0` hides it.
- [ ] Drag widget, restart remembers position; test multi-monitor and 125% /
      150% / 200% scaling.
- [ ] `OUTPUT=clipboard`, `both`, and clipboard fallback on typing failure.
- [ ] Uninstall keeps config/history; reinstall still has settings.
- [ ] Shutdown/quit during recording or processing leaves no orphaned
      `Qiro.exe`/preview worker processes and no `clip.wav`.
