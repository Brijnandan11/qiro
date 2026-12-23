"""Loopback command and preview-event server for the Windows widget daemon."""
from __future__ import annotations

import json
import os
import socket
import threading
from pathlib import Path
from typing import Any, Callable


class CommandServer:
    """Listen on 127.0.0.1, publish the port in <state_dir>/gui.port."""

    def __init__(
        self,
        state_dir: Path,
        on_command: Callable[[str], str | None],
        on_event: Callable[[dict[str, Any]], None],
    ):
        self.state_dir = Path(state_dir)
        self.on_command = on_command
        self.on_event = on_event
        self.sock: socket.socket | None = None
        self.port = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> int:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        sock.listen(8)
        sock.settimeout(0.2)
        self.sock = sock
        self.port = int(sock.getsockname()[1])
        port_file = self.state_dir / "gui.port"
        tmp = port_file.with_name(f"gui.port.tmp.{os.getpid()}")
        tmp.write_text(str(self.port), encoding="ascii")
        tmp.replace(port_file)
        self._thread = threading.Thread(target=self._serve, name="qiro-ipc", daemon=True)
        self._thread.start()
        return self.port

    def _serve(self) -> None:
        while not self._stop.is_set():
            assert self.sock is not None
            try:
                conn, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(
                target=self._handle, args=(conn,), name="qiro-ipc-conn", daemon=True
            ).start()

    def _handle(self, conn: socket.socket) -> None:
        try:
            conn.settimeout(0.5)
            data = b""
            while not data.endswith(b"\n") and len(data) < 65536:
                part = conn.recv(4096)
                if not part:
                    break
                data += part
            text = data.decode("utf-8", "replace").strip()
            if not text:
                return
            if text.startswith("{"):
                try:
                    event = json.loads(text)
                except ValueError:
                    return
                if isinstance(event, dict):
                    self.on_event(event)
                return
            command = text.split()[0].lower()
            reply = self.on_command(command)
            if reply is not None:
                try:
                    conn.sendall((str(reply) + "\n").encode("utf-8"))
                except OSError:
                    pass
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def stop(self) -> None:
        self._stop.set()
        sock = self.sock
        self.sock = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.0)
        try:
            (self.state_dir / "gui.port").unlink(missing_ok=True)
        except OSError:
            pass
