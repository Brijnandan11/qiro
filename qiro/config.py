"""KEY=VALUE configuration shared by the Windows core.

The file format matches the existing Linux ``~/.config/qiro/config`` and
``etc/config.example``, so the same keys work on both operating systems.
"""
from __future__ import annotations

import os
import stat
from pathlib import Path

from qiro import paths

DEFAULTS: dict[str, str] = {
    "GEMINI_API_KEY": "",
    "GROQ_API_KEY": "",
    "QIRO_GEMINI_MODEL": "",
    "QIRO_LIVE_PREVIEW": "1",
    "QIRO_PREVIEW_CHUNK_SECONDS": "10",
    "QIRO_PREVIEW_INTERVAL_SECONDS": "8",
    "QIRO_PREVIEW_OVERLAP_SECONDS": "2",
    "QIRO_PREVIEW_TIMEOUT_SECONDS": "20",
    "QIRO_PREVIEW_MAX_CONCURRENT_REQUESTS": "1",
    "QIRO_TRANSCRIBE_TIMEOUT": "20",
    "CLEANUP_MODEL": "openai/gpt-oss-20b",
    "CLEANUP_REASONING": "low",
    "CLEANUP_LEVEL": "light",
    "CLEANUP_ALWAYS": "0",
    "MIC_SOURCE": "",
    "OUTPUT": "type",
    "QIRO_TIMING": "0",
    "QIRO_TIMER": "0",
    "QIRO_HOTKEY_TOGGLE": "ctrl+alt+space",
    "QIRO_HOTKEY_CANCEL": "ctrl+alt+x",
    "QIRO_MAX_RECORDING_SECONDS": "600",
}

# Keys forwarded to the preview worker and inherited by helper processes.
EXPORTED_KEYS = (
    "GEMINI_API_KEY",
    "GROQ_API_KEY",
    "QIRO_GEMINI_MODEL",
    "QIRO_LIVE_PREVIEW",
    "QIRO_PREVIEW_CHUNK_SECONDS",
    "QIRO_PREVIEW_INTERVAL_SECONDS",
    "QIRO_PREVIEW_OVERLAP_SECONDS",
    "QIRO_PREVIEW_TIMEOUT_SECONDS",
    "QIRO_PREVIEW_MAX_CONCURRENT_REQUESTS",
)

_KEY_RE = None


def _valid_key(key: str) -> bool:
    global _KEY_RE
    if _KEY_RE is None:
        import re

        _KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
    return bool(_KEY_RE.match(key))


def parse_kv_file(path: Path) -> dict[str, str]:
    """Read KEY=VALUE lines without executing them (same rules as bin/qiro)."""
    values: dict[str, str] = {}
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return values
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.replace(" ", "").replace("\t", "")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if not value or not _valid_key(key):
            continue
        values[key] = value
    return values


def load_config(
    config_file: Path | None = None,
    env: dict[str, str] | None = None,
    platform: str | None = None,
) -> dict[str, str]:
    """Build the effective config: defaults, environment, then config files."""
    environ = os.environ if env is None else env
    cfg = dict(DEFAULTS)
    for key in DEFAULTS:
        value = environ.get(key, "")
        if value:
            cfg[key] = value
    if environ.get("QIRO_ENV"):
        cfg.update(parse_kv_file(Path(environ["QIRO_ENV"])))
    target = config_file or paths.config_file(environ, platform)
    cfg.update(parse_kv_file(target))
    return cfg


def apply_to_env(cfg: dict[str, str], environ: dict[str, str] | None = None) -> None:
    """Export config values the preview module and workers read from env."""
    target = os.environ if environ is None else environ
    for key in EXPORTED_KEYS:
        if key in cfg:
            target[key] = cfg[key]


def save_key(
    key: str,
    value: str,
    config_file: Path | None = None,
    env: dict[str, str] | None = None,
    platform: str | None = None,
) -> Path:
    """Store one key while keeping every other line in the config file."""
    environ = os.environ if env is None else env
    target = config_file or paths.config_file(environ, platform)
    target.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    found = False
    try:
        existing = target.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        existing = []
    for line in existing:
        stripped = line.lstrip()
        if stripped.startswith("#") is False and "=" in line:
            name = line.partition("=")[0].replace(" ", "").replace("\t", "")
            if name == key:
                lines.append(f"{key}={value}")
                found = True
                continue
        lines.append(line)
    if not found:
        lines.append(f"{key}={value}")
    tmp = target.with_name(target.name + f".tmp.{os.getpid()}")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, target)
    if os.name != "nt":
        try:
            os.chmod(target, stat.S_IRUSR | stat.S_IWUSR)
        except OSError:
            pass
    return target


def redact(text: str, cfg: dict[str, str]) -> str:
    """Remove API keys from an error message before logging or display."""
    result = str(text)
    for key in ("GEMINI_API_KEY", "GROQ_API_KEY"):
        secret = cfg.get(key, "")
        if secret:
            result = result.replace(secret, "[redacted]")
    return result
