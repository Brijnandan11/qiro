"""OS-aware application paths (XDG on Linux, AppData on Windows)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DIR_NAME = "Qiro"
LINUX_APP_DIR_NAME = "qiro"


def _env(env: dict[str, str] | None) -> dict[str, str]:
    return os.environ if env is None else env


def _is_windows(platform: str | None = None) -> bool:
    if platform is not None:
        return platform == "windows"
    return sys.platform == "win32" or os.name == "nt"


def _home(env: dict[str, str]) -> Path:
    return Path(env.get("USERPROFILE") or env.get("HOME") or str(Path.home()))


def config_file(env: dict[str, str] | None = None, platform: str | None = None) -> Path:
    """Config KEY=VALUE file. ``QIRO_CONFIG`` overrides everything."""
    values = _env(env)
    override = values.get("QIRO_CONFIG")
    if override:
        return Path(override)
    if _is_windows(platform):
        appdata = values.get("APPDATA")
        base = Path(appdata) if appdata else _home(values) / "AppData" / "Roaming"
        return base / APP_DIR_NAME / "config"
    xdg = values.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else _home(values) / ".config"
    return base / LINUX_APP_DIR_NAME / "config"


def state_dir(env: dict[str, str] | None = None, platform: str | None = None) -> Path:
    """Runtime state: socket/port, active clip, preview files, metrics."""
    values = _env(env)
    override = values.get("QIRO_STATE_DIR")
    if override:
        return Path(override)
    if _is_windows(platform):
        local = values.get("LOCALAPPDATA")
        base = Path(local) if local else _home(values) / "AppData" / "Local"
        return base / APP_DIR_NAME / "state"
    runtime = values.get("XDG_RUNTIME_DIR") or "/tmp"
    return Path(runtime) / LINUX_APP_DIR_NAME


def history_dir(env: dict[str, str] | None = None, platform: str | None = None) -> Path:
    """Dictation history logs. ``QIRO_HISTORY`` overrides everything."""
    values = _env(env)
    override = values.get("QIRO_HISTORY")
    if override:
        return Path(override)
    if _is_windows(platform):
        appdata = values.get("APPDATA")
        base = Path(appdata) if appdata else _home(values) / "AppData" / "Roaming"
        return base / APP_DIR_NAME / "history"
    data = values.get("XDG_DATA_HOME")
    base = Path(data) if data else _home(values) / ".local" / "share"
    return base / LINUX_APP_DIR_NAME / "history"


def log_dir(env: dict[str, str] | None = None, platform: str | None = None) -> Path:
    values = _env(env)
    if _is_windows(platform):
        local = values.get("LOCALAPPDATA")
        base = Path(local) if local else _home(values) / "AppData" / "Local"
        return base / APP_DIR_NAME / "logs"
    state = values.get("XDG_STATE_HOME")
    base = Path(state) if state else _home(values) / ".local" / "state"
    return base / LINUX_APP_DIR_NAME / "logs"


def audio_dir(env: dict[str, str] | None = None, platform: str | None = None) -> Path:
    """Temporary recording directory."""
    values = _env(env)
    if _is_windows(platform):
        local = values.get("LOCALAPPDATA")
        base = Path(local) if local else _home(values) / "AppData" / "Local"
        return base / APP_DIR_NAME / "audio"
    return state_dir(values, platform)


def cache_dir(env: dict[str, str] | None = None, platform: str | None = None) -> Path:
    """Non-essential cache data (fallback audio copies, preview scratch)."""
    values = _env(env)
    if _is_windows(platform):
        local = values.get("LOCALAPPDATA")
        base = Path(local) if local else _home(values) / "AppData" / "Local"
        return base / APP_DIR_NAME / "cache"
    cache = values.get("XDG_CACHE_HOME")
    base = Path(cache) if cache else _home(values) / ".cache"
    return base / LINUX_APP_DIR_NAME


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path
