# Contributing to Qiro

Thanks for helping improve Qiro. It is one application with one shared core and
two platform integrations: Linux (existing bash + GTK4 Wayland stack) and
Windows 10/11 (Python + Tk + Win32 APIs).

## Development setup

### Linux

The existing Linux runtime needs `pw-record` (PipeWire), `curl`, `jq`,
`wtype` (or `ydotool`), `python3-gi`, GTK4, and `gtk4-layer-shell`. For the
Python tests:

```bash
python3 -m venv venv
./venv/bin/pip install websockets
./venv/bin/python -m unittest discover -s tests -v
bash test_features.sh   # broad Linux spec suite
```

`test_features.sh` is the broad specification suite for the bash pipeline.
At the time of the Windows migration it had 189 passing checks and one
pre-existing failure unrelated to the migration (`--help mentions Gemini
transcription (want=0 got=1)`); do not weaken or delete checks to hide
failures — fix them or document them.

The Linux GUI smoke check needs a Wayland session with GTK4 and
gtk4-layer-shell:

```bash
./bin/qiro-gui show
./bin/qiro-gui status
./bin/qiro-gui hide
```

### Windows

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt -r packaging\windows\requirements-build.txt
python -m unittest discover -s tests -v
python -m qiro --version
python -m qiro setup AIza_YOUR_GEMINI_API_KEY
python -m qiro
```

Tkinter ships with the python.org Windows installer. See
[WINDOWS.md](WINDOWS.md) for full setup, build and manual-test steps.

## Architecture

```text
bin/qiro                  Linux entry: PipeWire + curl/Gemini + wtype (bash)
bin/qiro-gui(.py)         Linux Wayland widget: GTK4 + Gtk4LayerShell
bin/qiro_preview.py       Shared Gemini Live preview/transcription worker

qiro/                     Shared Python core + Windows integration
  platform.py             get_platform(), validate_dependencies()
  paths.py                XDG paths on Linux, AppData paths on Windows
  config.py               KEY=VALUE config, env precedence, key redaction
  state.py                DictationState enum, preview event acceptance
  ipc.py                  widget IPC: Unix socket (Linux) / TCP (Windows)
  cleanup.py              cleanup decision, Groq client, local fallbacks
  preview_launcher.py     preview worker start/stop, one-shot transcription
  pipeline.py             DictationController state machine (UI-independent)
  app.py, __main__.py     Windows CLI dispatcher, daemon launcher
  platforms/windows/      Windows adapters (audio, text input, hotkeys,
                          overlay, IPC server, permissions, console)
```

Rules for changes:

- **Gemini stays the provider.** Do not replace Gemini with Groq/OpenAI or
  change the model, endpoint, request format, response parsing or API-key
  configuration unless a real compatibility issue requires it. Groq is only
  the optional cleanup pass.
- **Shared core is platform-independent.** `qiro/state.py`, `cleanup.py`,
  `pipeline.py`, `config.py`, `paths.py` and `ipc.py` must not import GTK,
  Win32, `sounddevice` or Tk.
- **Platform checks live in `qiro/platform.py`** (or the adapter loader).
  Do not scatter `sys.platform` checks through business logic.
- **Never import Linux-only modules on the Windows path.** GTK,
  Gtk4LayerShell and GLib stay behind the Linux programs/AppImage. The
  PyInstaller spec explicitly excludes them.
- **Never shell-execute transcribed text.** Text goes through `wtype` (Linux)
  or `SendInput` (Windows) only.
- **Never print or commit API keys.** Errors pass through `config.redact()`;
  `.env` is gitignored.
- **Never leave recording or preview child processes alive** on cancel, error
  or quit.
- **Do not duplicate business logic** in the GUI: both widgets observe
  `DictationController` state and events. The Python cleanup port in
  `qiro/cleanup.py` intentionally mirrors the bash cleanup because Windows has
  no bash/sed; keep both aligned when changing prompts or fallback rules.
- **Mark deliberate shortcuts** with a `shortcut:` comment naming the ceiling
  and upgrade path (for example the canvas-drawn widget icon).

## Testing

```bash
# All unit/integration tests (Linux and Windows CI)
python -m unittest discover -s tests -v

# Focused Windows-migration suite
python -m unittest tests.test_windows_migration -v
```

`tests/test_preview.py` covers the shared Gemini preview/transcription worker.
`tests/test_windows_migration.py` covers platform detection, paths, config,
cleanup vectors, IPC (Unix + TCP), audio with a fake stream, `SendInput`
event construction with a fake sender, `RegisterHotKey` message-loop behavior
with a fake API, the dictation pipeline with fake audio/text/preview, preview
portability, and CLI setup/status. No test needs a real API key, microphone or
Windows desktop.

Win32 paths, WASAPI hardware, Tk rendering, focus behavior, real hotkey
registration and installer behavior cannot be validated by unit tests; see
the manual checklist in [WINDOWS.md](WINDOWS.md). CI (`.github/workflows/`)
runs the test suite on Linux and builds `Qiro.exe` + `QiroSetup.exe` on
`windows-latest`.

## Build instructions

### Linux AppImage

Needs Docker; the build runs in Ubuntu 24.04 and produces
`dist/qiro-x86_64.AppImage`:

```bash
./packaging/appimage/build.sh
```

### Windows executable

```powershell
python -m PyInstaller --noconfirm --clean packaging\windows\Qiro.spec
# -> dist\Qiro\Qiro.exe (+ dist\Qiro\_internal\)
```

### Windows installer

Install Inno Setup 6, then either:

```powershell
iscc packaging\windows\Qiro.iss
# -> installer\QiroSetup.exe
```

or run everything (tests, exe, installer) in one step:

```powershell
powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
```

The app icon is generated from `assets/widget/idle.svg` by
`packaging/windows/make_icon.py` (needs `rsvg-convert` and Pillow).
