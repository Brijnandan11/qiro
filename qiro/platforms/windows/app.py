"""Windows daemon: floating widget, hotkeys, recording and dictation pipeline."""
from __future__ import annotations

import ctypes
import logging
import os
import sys

from qiro import config as config_mod
from qiro import ipc, paths
from qiro.pipeline import DictationController
from qiro.platforms.windows import audio as win_audio
from qiro.platforms.windows import integration, overlay, permissions, text_input
from qiro.platforms.windows.hotkeys import GlobalHotkeys
from qiro.platforms.windows.server import CommandServer

log = logging.getLogger("qiro.windows")


class WindowsTextInput:
    """Adapter exposing the same type/copy interface the shared pipeline uses."""

    def type_text(self, text: str) -> bool:
        return text_input.type_text(text)

    def copy_text(self, text: str) -> bool:
        return text_input.copy_text(text)


def _setup_logging() -> None:
    log_dir = paths.log_dir()
    try:
        paths.ensure_dir(log_dir)
        handler = logging.FileHandler(log_dir / "qiro.log", encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        root = logging.getLogger()
        root.setLevel(logging.INFO)
        root.addHandler(handler)
    except OSError:
        pass


def _acquire_single_instance() -> tuple[bool, object | None]:
    """Named mutex so a second launch forwards 'show' instead of duplicating."""
    if os.name != "nt":
        return True, None
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.SetLastError(0)
        handle = kernel32.CreateMutexW(None, False, "Local\\QiroWidgetDaemon")
        if not handle:
            return True, None
        if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            kernel32.CloseHandle(handle)
            return False, None
        return True, handle
    except Exception:
        return True, None


def run_daemon(initial_command: str = "show") -> int:
    """Run the single Windows widget/recording process until quit."""
    _setup_logging()
    cfg = config_mod.load_config()
    integration.apply_config(cfg)
    integration.prepare_directories()

    unique, mutex_handle = _acquire_single_instance()
    if not unique:
        ipc.send_command(paths.state_dir(), "show")
        log.info("another Qiro widget is already running; asked it to show")
        return 0
    _keepalive = mutex_handle  # release happens when the process exits

    if os.name == "nt" and not (cfg.get("GEMINI_API_KEY") or "").strip():
        try:
            overlay.run_setup_dialog()
        except Exception:
            log.exception("first-run setup dialog failed")
        cfg = config_mod.load_config()
        integration.apply_config(cfg)

    problems = integration.validate_startup(cfg)
    blocking = [p for p in problems if "GEMINI API key" not in p]
    if blocking:
        for problem in blocking:
            print(f"qiro: {problem}", file=sys.stderr)
            log.error("startup: %s", problem)
        return 1
    for problem in problems:
        log.warning("startup: %s", problem)
        print(f"qiro: {problem}", file=sys.stderr)

    state_dir = paths.state_dir()
    history_dir = paths.history_dir()
    try:
        max_seconds = float(cfg.get("QIRO_MAX_RECORDING_SECONDS") or 600)
    except ValueError:
        max_seconds = 600.0
    recorder = win_audio.Recorder(mic_source=cfg.get("MIC_SOURCE", ""), max_seconds=max_seconds)
    controller_holder: dict = {}

    def forward_state(state):
        widget = controller_holder.get("widget")
        if widget is not None:
            widget.on_controller_state(state)

    controller = DictationController(
        cfg,
        recorder,
        WindowsTextInput(),
        state_dir,
        history_dir,
        on_state=forward_state,
    )

    try:
        from qiro import preview_launcher

        preview_module = preview_launcher.import_preview()
    except Exception:
        preview_module = None

    widget = overlay.QiroWidget(cfg, controller, state_dir, None, None, preview_module=preview_module)
    controller_holder["widget"] = widget

    server = CommandServer(
        state_dir,
        on_command=widget.handle_command,
        on_event=lambda event: widget.queue.put(("preview", event)),
    )
    widget.server = server
    try:
        port = server.start()
        log.info("widget IPC listening on 127.0.0.1:%s", port)
    except OSError as exc:
        print(f"qiro: could not start the widget IPC server: {exc}", file=sys.stderr)
        log.error("IPC server failed: %s", exc)
        widget.server = None
        return 1

    hotkeys = GlobalHotkeys(
        {
            "toggle": cfg.get("QIRO_HOTKEY_TOGGLE", "ctrl+alt+space"),
            "cancel": cfg.get("QIRO_HOTKEY_CANCEL", "ctrl+alt+x"),
        },
        handler=widget.handle_hotkey,
    )
    widget.hotkeys = hotkeys
    errors = hotkeys.start()
    for error in errors:
        log.warning("hotkey: %s", error)
        print(f"qiro: {error}", file=sys.stderr)

    ok, microphone_message = permissions.microphone_status()
    log.info("microphone status: %s", microphone_message)
    if not ok:
        log.warning("%s %s", microphone_message, permissions.permission_help())

    widget.queue.put(("command", initial_command or "show"))
    try:
        widget.run()
    finally:
        try:
            controller.cancel()
        except Exception:
            pass
        try:
            recorder.cancel()
        except Exception:
            pass
        try:
            hotkeys.stop()
        except Exception:
            pass
        try:
            server.stop()
        except Exception:
            pass
        log.info("qiro widget stopped")
    return 0
