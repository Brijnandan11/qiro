"""Widget IPC transport shared by the Windows core and preview worker.

Linux keeps its Unix domain socket at ``$XDG_RUNTIME_DIR/qiro/gui.sock``.
Windows has no Unix sockets in the standard library on all supported Python
builds, so the widget listens on 127.0.0.1 and publishes its port in
``<state_dir>/gui.port``.
"""
from __future__ import annotations

import json
import os
import socket
from pathlib import Path
from typing import Any


def runtime_dir(env: dict[str, str] | None = None) -> Path:
    values = os.environ if env is None else env
    override = values.get("QIRO_STATE_DIR")
    if override:
        return Path(override)
    return Path(values.get("XDG_RUNTIME_DIR") or "/tmp") / "qiro"


def is_tcp(platform_windows: bool | None = None) -> bool:
    if platform_windows is None:
        return os.name == "nt"
    return platform_windows


def send_event(
    event: dict[str, Any],
    runtime: Path | None = None,
    tcp: bool | None = None,
    timeout: float = 0.15,
) -> bool:
    """Best-effort event delivery to the widget; never raises."""
    root = Path(runtime) if runtime is not None else runtime_dir()
    payload = json.dumps(event, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
    if is_tcp(tcp) if tcp is not None else is_tcp():
        try:
            port = int((root / "gui.port").read_text(encoding="ascii").strip())
        except (OSError, ValueError):
            return False
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=timeout) as conn:
                conn.sendall(payload)
            return True
        except OSError:
            return False
    sock_path = root / "gui.sock"
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(timeout)
            conn.connect(str(sock_path))
            conn.sendall(payload)
        return True
    except OSError:
        return False


def send_command(runtime: Path, command: str, timeout: float = 0.5, expect_reply: bool = False) -> str | None:
    """Send a widget command over the Windows loopback channel.

    Returns the reply (empty string when no reply was expected) or ``None``
    when no widget is listening.
    """
    root = Path(runtime)
    try:
        port = int((root / "gui.port").read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return None
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout) as conn:
            conn.settimeout(timeout)
            conn.sendall((command.strip() + "\n").encode("utf-8"))
            if not expect_reply:
                return ""
            chunks = b""
            while not chunks.endswith(b"\n"):
                part = conn.recv(4096)
                if not part:
                    break
                chunks += part
            return chunks.decode("utf-8", "replace").strip()
    except OSError:
        return None
