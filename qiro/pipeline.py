"""Platform-neutral dictation pipeline and state machine.

The Linux pipeline lives in ``bin/qiro`` (bash). This module is the shared
Python core used by the Windows app: record, live preview, Gemini Live
transcription, optional cleanup, local correction, history, insertion.
Platform adapters provide ``audio`` and ``text_input``.
"""
from __future__ import annotations

import datetime as _dt
import os
import random
import threading
import time
from pathlib import Path
from typing import Any, Callable

from qiro import cleanup as cleanup_mod
from qiro import config as config_mod
from qiro import ipc, preview_launcher
from qiro.state import ACTIVE_STATES, IDLE_LIKE, DictationState


def _truthy(value: str | None) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


class DictationController:
    def __init__(
        self,
        cfg: dict[str, str],
        audio: Any,
        text_input: Any,
        state_dir: Path,
        history_dir: Path,
        preview: Any | None = None,
        transcribe: Callable[[Path], str] | None = None,
        clean: Callable[[str, dict[str, str]], str] | None = None,
        on_state: Callable[[DictationState], None] | None = None,
        send_event: Callable[[dict[str, Any]], Any] | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.cfg = dict(cfg)
        self.audio = audio
        self.text_input = text_input
        self.state_dir = Path(state_dir)
        self.history_dir = Path(history_dir)
        self.preview = preview
        self._transcribe = transcribe or self._default_transcribe
        self._clean = clean or cleanup_mod.clean_text
        self._on_state = on_state
        self._send_event = send_event or self._default_send_event
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.RLock()
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self.state = DictationState.IDLE
        self.last_error = ""
        self.warning = ""
        self.session_id = ""
        self._wav_path: Path | None = None
        self._started_at = 0.0
        self._preview_active = False
        self._preview_enabled = False

    # -------------------------------------------------------------- helpers --

    def _default_send_event(self, event: dict[str, Any]) -> Any:
        return ipc.send_event(event, runtime=self.state_dir, tcp=(os.name == "nt"))

    def _default_transcribe(self, audio_path: Path) -> str:
        api_key = (self.cfg.get("GEMINI_API_KEY") or "").strip()
        if not api_key:
            raise RuntimeError("no Gemini API key — run: qiro setup")
        timeout = float(
            self.cfg.get("QIRO_TRANSCRIBE_TIMEOUT")
            or self.cfg.get("QIRO_PREVIEW_TIMEOUT_SECONDS")
            or 20
        )
        model = (self.cfg.get("QIRO_GEMINI_MODEL") or "").strip() or None
        return preview_launcher.transcribe_once(
            audio_path, api_key, timeout=timeout, model=model
        )

    def _to_hinglish(self, text: str) -> str:
        preview = preview_launcher.import_preview()
        return preview.devanagari_to_hinglish(text)

    def _emit_state(self) -> None:
        if self._on_state is not None:
            try:
                self._on_state(self.state)
            except Exception:
                pass

    def _set_state(self, state: DictationState) -> None:
        with self._lock:
            self.state = state
        self._emit_state()

    def _send(self, event: dict[str, Any]) -> None:
        try:
            self._send_event(event)
        except Exception:
            pass

    def _write_last_error(self, message: str) -> None:
        try:
            self.state_dir.mkdir(parents=True, exist_ok=True)
            (self.state_dir / "last_error").write_text(message, encoding="utf-8")
        except OSError:
            pass

    def _clear_last_error(self) -> None:
        try:
            (self.state_dir / "last_error").unlink(missing_ok=True)
        except OSError:
            pass

    def _remove_clip_files(self, wav: Path | None = None) -> None:
        target = wav if wav is not None else self._wav_path
        if target is not None:
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass
        if wav is None or wav == self._wav_path:
            try:
                (self.state_dir / "session_id").unlink(missing_ok=True)
            except OSError:
                pass

    def _kill_preview(self) -> None:
        self._preview_active = False
        if self.preview is not None:
            try:
                self.preview.kill()
            except Exception:
                pass

    def _ensure_preview(self):
        if self.preview is not None:
            return self.preview
        env = dict(os.environ)
        config_mod.apply_to_env(self.cfg, env)
        env["QIRO_STATE_DIR"] = str(self.state_dir)
        self.preview = preview_launcher.PreviewSession(self.state_dir, env=env)
        return self.preview

    # ------------------------------------------------------------ lifecycle --

    def start(self) -> bool:
        with self._lock:
            if self.state in ACTIVE_STATES:
                return False
            self._cancel = threading.Event()
            self.last_error = ""
            self.warning = ""
            self.session_id = f"{time.time_ns()}-{os.getpid()}-{random.randint(0, 32767)}"
            self._wav_path = self.state_dir / "clip.wav"
        self._clear_last_error()
        self._set_state(DictationState.STARTING)
        try:
            self.state_dir.mkdir(parents=True, exist_ok=True)
            for stale in self.state_dir.glob("preview-final-*.txt"):
                try:
                    stale.unlink()
                except OSError:
                    pass
            try:
                self._wav_path.unlink(missing_ok=True)
            except OSError:
                pass
        except OSError as exc:
            return self._fail(f"could not prepare the recording directory: {exc}")
        try:
            self.audio.start(self._wav_path)
        except Exception as exc:
            return self._fail(f"Could not start the microphone recorder: {exc}")
        try:
            (self.state_dir / "session_id").write_text(self.session_id, encoding="utf-8")
        except OSError:
            pass
        self._started_at = self._clock()
        self._preview_enabled = _truthy(self.cfg.get("QIRO_LIVE_PREVIEW", "1")) and bool(
            (self.cfg.get("GEMINI_API_KEY") or "").strip()
        )
        if self._preview_enabled:
            try:
                session = self._ensure_preview()
                self._preview_active = bool(session.start(self._wav_path, self.session_id))
            except Exception:
                self._preview_active = False
        self._send(
            {
                "event": "recording_start",
                "session_id": self.session_id,
                "preview_enabled": self._preview_enabled,
            }
        )
        self._set_state(DictationState.RECORDING)
        threading.Thread(target=self._watch, name="qiro-watch", daemon=True).start()
        return True

    def _watch(self) -> None:
        """Auto-stop at the recording limit and surface device disconnects."""
        session = self.session_id
        cancel = self._cancel
        try:
            max_seconds = float(self.cfg.get("QIRO_MAX_RECORDING_SECONDS") or 600)
        except ValueError:
            max_seconds = 600.0
        while not cancel.wait(0.25):
            with self._lock:
                if self.state != DictationState.RECORDING or self.session_id != session:
                    return
            error = getattr(self.audio, "error", None)
            if error:
                self._abort(session, error)
                return
            if max_seconds > 0 and (self._clock() - self._started_at) >= max_seconds:
                self.stop()
                return

    def _abort(self, session: str, message: str) -> None:
        with self._lock:
            if self.state != DictationState.RECORDING or self.session_id != session:
                return
            self.state = DictationState.STOPPING
        self._emit_state()
        try:
            self.audio.cancel()
        except Exception:
            pass
        self._kill_preview()
        self._send({"event": "preview_final", "session_id": session, "success": False})
        self._remove_clip_files()
        self._fail(message)

    def stop(self) -> bool:
        with self._lock:
            if self.state != DictationState.RECORDING:
                return False
            self.state = DictationState.STOPPING
            cancel = self._cancel
            session = self.session_id
            wav = self._wav_path
        self._emit_state()
        self._thread = threading.Thread(
            target=self._finish, args=(cancel, session, wav), name="qiro-finish", daemon=True
        )
        self._thread.start()
        return True

    def cancel(self) -> bool:
        with self._lock:
            if self.state in IDLE_LIKE:
                return False
            self._cancel.set()
            state = self.state
            session = self.session_id
        try:
            self.audio.cancel()
        except Exception:
            pass
        self._kill_preview()
        self._send({"event": "preview_stop", "session_id": session})
        self._remove_clip_files()
        self._send({"event": "preview_final", "session_id": session, "success": False})
        self._set_state(DictationState.CANCELLED)
        return state not in IDLE_LIKE

    def wait(self, timeout: float | None = None) -> None:
        thread = self._thread
        if thread is not None:
            thread.join(timeout)

    def status_text(self) -> str:
        with self._lock:
            return "recording" if self.state in ACTIVE_STATES else "idle"

    # -------------------------------------------------------------- failure --

    def _fail(
        self,
        message: str,
        cancel: threading.Event | None = None,
        session: str | None = None,
        wav: Path | None = None,
    ) -> bool:
        cancel = cancel or self._cancel
        if cancel.is_set():
            return False
        message = config_mod.redact(message, self.cfg)
        self._kill_preview()
        self._remove_clip_files(wav)
        self._write_last_error(message)
        self._send(
            {"event": "preview_final", "session_id": session or self.session_id, "success": False}
        )
        with self._lock:
            self.last_error = message
            if session is None or self.session_id == session:
                self.state = DictationState.ERROR
        self._emit_state()
        return False

    # --------------------------------------------------------------- finish --

    def _finish(self, cancel: threading.Event, sid: str, wav: Path | None) -> None:
        try:
            duration = float(self.audio.stop() or 0.0)
        except Exception as exc:
            if not cancel.is_set():
                self._fail(f"could not finish the recording: {exc}", cancel, sid, wav)
            return
        if cancel.is_set():
            return
        if duration < 1.0:
            self._fail("Too short — speak a little longer", cancel, sid, wav)
            return
        self._set_state(DictationState.AUDIO_READY)

        self._send({"event": "preview_stop", "session_id": sid})
        final_text = ""
        provisional_preview = False
        if self._preview_active and self.preview is not None:
            try:
                final_text = self.preview.stop(sid) or ""
                provisional_preview = bool(getattr(self.preview, "last_stop_was_provisional", False))
            except Exception:
                final_text = ""
            self._preview_active = False
        if cancel.is_set():
            return
        self._set_state(DictationState.PROCESSING)

        try:
            raw = final_text.strip()
            if not raw:
                raw = (self._transcribe(wav) or "").strip()
        except Exception as exc:
            if not cancel.is_set():
                self._fail(str(exc) or "could not transcribe the audio", cancel, sid, wav)
            return
        if cancel.is_set():
            return
        if not raw:
            self._fail("No speech detected", cancel, sid, wav)
            return
        raw = self._to_hinglish(raw).strip()

        level = (self.cfg.get("CLEANUP_LEVEL") or "light").lower()
        run_cleanup = True
        if level == "none" or not (self.cfg.get("GROQ_API_KEY") or "").strip():
            run_cleanup = False
        elif str(self.cfg.get("CLEANUP_ALWAYS") or "0") != "1":
            run_cleanup = cleanup_mod.needs_cleanup(raw)
        if run_cleanup and not provisional_preview:
            try:
                text = self._clean(raw, self.cfg)
            except Exception:
                text = raw
                self.warning = "cleanup unavailable — inserted the transcript as spoken"
        else:
            text = raw
        if not text.strip():
            text = raw
        text = cleanup_mod.local_correction(text)
        text = self._to_hinglish(text).strip()
        if cancel.is_set():
            return

        self._write_history(raw, text)

        if not self._insert(text):
            if not cancel.is_set():
                self._fail(
                    "could not insert the text — the focused window rejected input",
                    cancel,
                    sid,
                    wav,
                )
            return
        self._remove_clip_files(wav)
        self._send({"event": "preview_final", "session_id": sid, "success": True})
        self._set_state(DictationState.COMPLETED)

    def _write_history(self, raw: str, text: str) -> None:
        try:
            self.history_dir.mkdir(parents=True, exist_ok=True)
            now = _dt.datetime.now().astimezone()
            stamp = now.strftime("%Y-%m-%dT%H:%M:%S%z")
            log_file = self.history_dir / f"{now.strftime('%Y-%m')}.log"
            with log_file.open("a", encoding="utf-8") as stream:
                stream.write(f"[{stamp}] RAW: {raw}\n[{stamp}] OUT: {text}\n\n")
        except OSError:
            pass

    def _insert(self, text: str) -> bool:
        mode = (self.cfg.get("OUTPUT") or "type").strip().lower()
        inserted = False
        if mode == "clipboard":
            try:
                inserted = bool(self.text_input.copy_text(text))
            except Exception:
                inserted = False
        elif mode == "both":
            copied = False
            typed = False
            try:
                copied = bool(self.text_input.copy_text(text))
            except Exception:
                copied = False
            try:
                typed = bool(self.text_input.type_text(text))
            except Exception:
                typed = False
            inserted = copied or typed
        else:
            try:
                inserted = bool(self.text_input.type_text(text))
            except Exception:
                inserted = False
            if not inserted and not self._cancel.is_set():
                self._sleep(0.12)
                try:
                    inserted = bool(self.text_input.type_text(text))
                except Exception:
                    inserted = False
            if not inserted and not self._cancel.is_set():
                try:
                    inserted = bool(self.text_input.copy_text(text))
                except Exception:
                    inserted = False
                if inserted:
                    self.warning = "could not type — text copied to clipboard instead"
        return inserted
