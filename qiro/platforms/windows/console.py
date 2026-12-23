"""Console attachment for the windowed Windows executable.

PyInstaller's windowed mode gives no console; when the user runs
``Qiro.exe setup`` from cmd or PowerShell, attach to the parent console so CLI
output and prompts work without flashing a console for the widget.
"""
from __future__ import annotations

import os
import sys


def enable_console_output() -> None:
    if sys.platform == "win32":
        try:
            import ctypes

            ATTACH_PARENT_PROCESS = -1
            attached = bool(ctypes.windll.kernel32.AttachConsole(ATTACH_PARENT_PROCESS))
            if attached:
                sys.stdout = open("CONOUT$", "w", encoding="utf-8", errors="replace", buffering=1)
                sys.stderr = open("CONOUT$", "w", encoding="utf-8", errors="replace", buffering=1)
                sys.stdin = open("CONIN$", "r", encoding="utf-8", errors="replace", buffering=1)
                os.environ.setdefault("PYTHONIOENCODING", "utf-8")
        except Exception:
            # Console output is a convenience; never block the app for it.
            pass
    # A windowed PyInstaller build starts with sys.stdout/stderr set to None
    # when no parent console exists; keep print() safe for error paths.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
