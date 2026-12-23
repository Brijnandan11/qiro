"""Centralized platform detection and dependency validation."""
from __future__ import annotations

import sys


def get_platform() -> str:
    """Return ``"linux"`` or ``"windows"``; raise for any other system."""
    if sys.platform == "win32":
        return "windows"
    if sys.platform.startswith("linux"):
        return "linux"
    raise RuntimeError(f"Unsupported operating system: {sys.platform}")


def validate_dependencies(platform: str | None = None) -> list[str]:
    """Return human-readable startup problems for the current platform.

    Empty list means required runtime pieces are importable. This never
    imports Linux-only modules on Windows.
    """
    target = platform or get_platform()
    problems: list[str] = []
    if target == "windows":
        try:
            import sounddevice  # noqa: F401
        except Exception as exc:  # pragma: no cover - depends on host packages
            problems.append(
                "Windows microphone recording needs 'sounddevice' "
                f"(install with: pip install sounddevice): {exc}"
            )
        try:
            import tkinter  # noqa: F401
        except Exception as exc:  # pragma: no cover - depends on host packages
            problems.append(
                "The floating widget needs Tk (tkinter), which this Python "
                f"build does not include: {exc}"
            )
    elif target == "linux":
        import shutil

        for tool in ("pw-record", "python3"):
            if not shutil.which(tool):
                problems.append(f"Linux dictation needs '{tool}' on PATH")
    return problems
