"""Start and stop the existing Gemini Live preview worker.

The worker itself stays in ``bin/qiro_preview.py`` so Linux and Windows share
one transcription implementation (same Gemini model, endpoint and parsing).
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from qiro import config as qiro_config

FINAL_FLUSH_WAIT_SECONDS = 0.0
POLL_SECONDS = 0.005


def _preview_script() -> Path:
    return Path(__file__).resolve().parents[1] / "bin" / "qiro_preview.py"


def import_preview():
    """Import bin/qiro_preview.py as a module (source and frozen builds)."""
    if getattr(sys, "frozen", False):
        import qiro_preview  # bundled as a hidden import by the PyInstaller spec

        return qiro_preview
    script_dir = str(_preview_script().parent)
    if script_dir not in sys.path:
        sys.path.insert(0, script_dir)
    import qiro_preview

    return qiro_preview


def worker_command(audio_path: Path, session_id: str, python: str | None = None) -> list[str]:
    exe = python or sys.executable
    if getattr(sys, "frozen", False):
        return [exe, "--preview-worker", "--audio", str(audio_path), "--session", session_id]
    return [exe, str(_preview_script()), "--audio", str(audio_path), "--session", session_id]


class PreviewSession:
    """One live-preview worker process per recording session."""

    def __init__(self, state_dir: Path, env: dict[str, str] | None = None, popen=subprocess.Popen):
        self.state_dir = Path(state_dir)
        self.env = dict(os.environ if env is None else env)
        self._popen = popen
        self._process = None
        self.session_id = ""
        self.last_stop_was_provisional = False

    def final_text_path(self, session_id: str) -> Path:
        return self.state_dir / f"preview-final-{session_id}.txt"

    def latest_text_path(self, session_id: str) -> Path:
        return self.state_dir / f"preview-latest-{session_id}.txt"

    def start(self, audio_path: Path, session_id: str) -> bool:
        env = dict(self.env)
        env["QIRO_STATE_DIR"] = str(self.state_dir)
        command = worker_command(Path(audio_path), session_id)
        try:
            flags = 0
            if os.name == "nt":
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            self._process = self._popen(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=env,
                creationflags=flags,
            )
        except OSError:
            self._process = None
            return False
        self.session_id = session_id
        self.last_stop_was_provisional = False
        return True

    def _terminate(self):
        process = self._process
        if process is None:
            return
        try:
            process.terminate()
        except OSError:
            pass

    def stop(self, session_id: str, wait_seconds: float = FINAL_FLUSH_WAIT_SECONDS) -> str:
        """Return final text quickly, using the latest live transcript if needed."""
        process = self._process
        final = self.final_text_path(session_id)
        latest = self.latest_text_path(session_id)
        if process is None:
            return ""
        self._terminate()
        # Default to immediate checkpoint use; callers can still request a brief final flush.
        deadline = time.monotonic() + max(0.0, wait_seconds)
        while time.monotonic() < deadline:
            try:
                if final.is_file() and final.stat().st_size > 0:
                    break
            except OSError:
                pass
            if process.poll() is not None:
                break
            time.sleep(POLL_SECONDS)
        if process.poll() is None:
            try:
                process.kill()
            except OSError:
                pass
            threading.Thread(target=self._reap, args=(process,), daemon=True).start()
        self._process = None
        try:
            text = final.read_text(encoding="utf-8").strip()
            final.unlink(missing_ok=True)
            if text:
                latest.unlink(missing_ok=True)
                return text
        except OSError:
            pass
        try:
            text = latest.read_text(encoding="utf-8").strip()
            latest.unlink(missing_ok=True)
            self.last_stop_was_provisional = bool(text)
            return text
        except OSError:
            return ""

    @staticmethod
    def _reap(process) -> None:
        try:
            process.wait(timeout=1.0)
        except Exception:
            pass

    def kill(self):
        """Stop immediately (cancel path); remove the partial final file."""
        process = self._process
        if process is not None:
            self._terminate()
            try:
                process.wait(timeout=1.0)
            except Exception:
                try:
                    process.kill()
                    process.wait(timeout=1.0)
                except Exception:
                    pass
            self._process = None
        if self.session_id:
            for path in (
                self.final_text_path(self.session_id),
                self.latest_text_path(self.session_id),
            ):
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass

    def __del__(self):  # pragma: no cover - best-effort cleanup
        try:
            self.kill()
        except Exception:
            pass


def run_preview_worker(argv: list[str]) -> int:
    """In-process entry for ``Qiro.exe --preview-worker`` (frozen builds)."""
    audio = ""
    session = ""
    index = 0
    while index < len(argv):
        if argv[index] == "--audio" and index + 1 < len(argv):
            audio = argv[index + 1]
            index += 2
            continue
        if argv[index] == "--session" and index + 1 < len(argv):
            session = argv[index + 1]
            index += 2
            continue
        index += 1
    if not audio or not session:
        print("usage: --preview-worker --audio FILE --session ID", file=sys.stderr)
        return 2
    qiro_config.apply_to_env(qiro_config.load_config())
    preview = import_preview()
    return preview.run_worker(Path(audio), session)


def transcribe_once(
    audio_path: Path,
    api_key: str,
    timeout: float = 20.0,
    model: str | None = None,
) -> str:
    """One-shot Gemini Live transcription using the shared preview module."""
    import asyncio

    preview = import_preview()
    return asyncio.run(
        preview.gemini_transcribe_once(Path(audio_path), api_key, timeout=timeout, model=model or None)
    )
