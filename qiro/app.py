"""Entry point for the Windows Qiro executable (``Qiro.exe``)."""
from __future__ import annotations

import getpass
import os
import subprocess
import sys
import time
from pathlib import Path

from qiro import __version__, config as config_mod, ipc, paths
from qiro.platform import get_platform
from qiro.platforms.windows.console import enable_console_output

HELP = """qiro — cloud push-to-talk dictation

Usage: Qiro.exe [command]

  setup [KEY]        save your Gemini AI Studio key (needed to transcribe)
  setup-gemini [KEY] same as 'setup'
  setup-groq [KEY]   save your optional Groq key for text cleanup
  devices            list available microphones
  widget             start the floating widget and global hotkeys (default)
  show / hide        show or hide the floating widget
  toggle             show, or start/stop recording when the widget is visible
  start              start recording (starts the widget if needed)
  stop               stop, transcribe, clean, and type into the focused window
  cancel             discard the current recording
  status             print "recording" or "idle"
  quit               stop the widget and release hotkeys
  --version, --help

Hotkeys (configurable in %APPDATA%\\Qiro\\config):
  QIRO_HOTKEY_TOGGLE (default ctrl+alt+space)  show, or start/stop recording
  QIRO_HOTKEY_CANCEL (default ctrl+alt+x)      cancel and hide

Config: %APPDATA%\\Qiro\\config
"""

DAEMON_COMMANDS = {"widget", "show", "hide", "toggle", "start", "stop", "cancel", "quit", "status"}


def _prompt_key() -> str:
    try:
        return getpass.getpass("API key: ").strip()
    except (EOFError, KeyboardInterrupt, OSError):
        return ""


def _setup_key(kind: str, argv: list[str]) -> int:
    if kind == "gemini":
        key_name = "GEMINI_API_KEY"
        hint = "Get your Gemini key at: https://aistudio.google.com/apikey"
        prefix = "Gemini API key (starts with AIza)"
    else:
        key_name = "GROQ_API_KEY"
        hint = "Get your free Groq key at: https://console.groq.com/keys"
        prefix = "Groq API key (starts with gsk_, optional)"
    if len(argv) > 1 and argv[1].strip():
        key = argv[1].strip()
    else:
        print(hint)
        key = _prompt_key()
    if not key:
        print("qiro: no API key given", file=sys.stderr)
        return 1
    target = config_mod.save_key(key_name, key)
    print(f"{key_name} saved to {target}")
    if kind == "gemini":
        print("Run 'Qiro.exe widget' (or Qiro.exe) to start the floating widget.")
    return 0


def _cmd_devices() -> int:
    if get_platform() != "windows":
        print("qiro: microphone listing uses the Windows runtime", file=sys.stderr)
        return 1
    try:
        from qiro.platforms.windows import audio

        devices = audio.list_input_devices()
    except Exception as exc:
        print(f"qiro: {exc}", file=sys.stderr)
        return 1
    if not devices:
        print("No input microphones found.")
        return 1
    for device in devices:
        marker = "*" if device["default"] else " "
        print(f"{marker} {device['index']:>2}  {device['name']}")
    print("\nSet MIC_SOURCE in the config to a device index or part of its name,")
    print("or leave it empty to use the Windows default microphone.")
    return 0


def _launch_daemon(initial: str, state_dir: Path) -> subprocess.Popen | None:
    paths.ensure_dir(state_dir)
    if getattr(sys, "frozen", False):
        command = [sys.executable, "--daemon", initial]
    else:
        root = str(Path(__file__).resolve().parents[1])
        command = [sys.executable, "-m", "qiro", "--daemon", initial]
    cwd = None if getattr(sys, "frozen", False) else str(Path(__file__).resolve().parents[1])
    kwargs: dict = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if os.name == "nt":
        kwargs["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        )
    if cwd:
        kwargs["cwd"] = cwd
    try:
        return subprocess.Popen(command, **kwargs)
    except OSError as exc:
        print(f"qiro: could not start the widget: {exc}", file=sys.stderr)
        return None


def _last_error_text(state_dir: Path) -> str:
    try:
        return (state_dir / "last_error").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _launch_and_wait(initial: str, state_dir: Path, timeout: float = 12.0) -> int:
    process = _launch_daemon(initial, state_dir)
    if process is None:
        return 1
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        reply = ipc.send_command(state_dir, "status", expect_reply=True)
        if reply is not None:
            if initial != "start" or reply == "recording":
                return 0
        elif process.poll() is not None:
            message = _last_error_text(state_dir)
            if message:
                print(f"qiro: {message}", file=sys.stderr)
            else:
                print(
                    "qiro: the widget exited during startup; check "
                    f"{paths.log_dir() / 'qiro.log'}",
                    file=sys.stderr,
                )
            return 1
        time.sleep(0.1)
    if initial == "start":
        message = _last_error_text(state_dir)
        print(f"qiro: {message or 'recording did not start'}", file=sys.stderr)
        return 1
    print("qiro: the widget did not respond in time", file=sys.stderr)
    return 1


def _handle_daemon_command(command: str) -> int:
    if get_platform() != "windows":
        print(
            "qiro: the widget daemon is for Windows; on Linux use bin/qiro and bin/qiro-gui",
            file=sys.stderr,
        )
        return 1
    state_dir = paths.state_dir()
    paths.ensure_dir(state_dir)
    if command == "widget":
        command = "show"
    reply = ipc.send_command(
        state_dir, command, expect_reply=(command == "status")
    )
    if reply is not None:
        if command == "status":
            print(reply or "idle")
            return 0
        if command == "start":
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                if ipc.send_command(state_dir, "status", expect_reply=True) == "recording":
                    return 0
                time.sleep(0.1)
            message = _last_error_text(state_dir)
            print(f"qiro: {message or 'recording did not start'}", file=sys.stderr)
            return 1
        return 0
    if command == "status":
        print("idle")
        return 0
    if command == "stop":
        print("nothing recording")
        return 0
    if command in ("cancel", "hide", "quit"):
        return 0
    if command in ("show", "toggle", "start"):
        initial = "start" if command == "start" else "show"
        return _launch_and_wait(initial, state_dir)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "--preview-worker":
        from qiro import preview_launcher

        return preview_launcher.run_preview_worker(args[1:])
    enable_console_output()

    if not args:
        return _handle_daemon_command("widget")
    first = args[0]
    if first == "--daemon":
        if get_platform() != "windows":
            print("qiro: daemon mode is for Windows only", file=sys.stderr)
            return 1
        from qiro.platforms import load_windows_app

        initial = args[1] if len(args) > 1 else "show"
        return load_windows_app().run_daemon(initial)
    if first in ("--version", "-V"):
        print(f"qiro {__version__}")
        return 0
    if first in ("--help", "-h", "help"):
        print(HELP)
        return 0
    if first in ("setup", "setup-gemini"):
        return _setup_key("gemini", args)
    if first == "setup-groq":
        return _setup_key("groq", args)
    if first == "devices":
        return _cmd_devices()
    if first in DAEMON_COMMANDS:
        return _handle_daemon_command(first)
    print(f"qiro: unknown command: {first} (try --help)", file=sys.stderr)
    return 1
