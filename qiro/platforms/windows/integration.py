"""Windows startup validation and adapter composition helpers."""
from __future__ import annotations

from qiro import config as config_mod
from qiro import paths
from qiro.platform import validate_dependencies


def validate_startup(cfg: dict[str, str]) -> list[str]:
    """Return human-readable startup problems, including first-run guidance."""
    problems = list(validate_dependencies("windows"))
    if not (cfg.get("GEMINI_API_KEY") or "").strip():
        problems.append(
            "No Gemini API key is configured. Run 'Qiro.exe setup' with an AI Studio key "
            "from https://aistudio.google.com/apikey to start dictating."
        )
    return problems


def prepare_directories() -> dict[str, str]:
    """Create all AppData directories and return their paths."""
    directories = {
        "state": paths.state_dir(),
        "history": paths.history_dir(),
        "logs": paths.log_dir(),
        "audio": paths.audio_dir(),
        "cache": paths.cache_dir(),
    }
    config_path = paths.config_file()
    paths.ensure_dir(config_path.parent)
    for directory in directories.values():
        paths.ensure_dir(directory)
    return {key: str(value) for key, value in directories.items()}


def apply_config(cfg: dict[str, str]) -> None:
    import os

    config_mod.apply_to_env(cfg)
    os.environ["QIRO_STATE_DIR"] = str(paths.state_dir())
