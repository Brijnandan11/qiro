#!/usr/bin/env python3
"""Qiro GTK4 layer-shell floating icon widget."""

import atexit
import json
import logging
import math
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import traceback
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")

from gi.repository import Gdk, GLib, Gtk, Gtk4LayerShell

SIZE = 52
DRAG_THRESHOLD = 4
DRAG_POLL_MS = 25
VERSION = "1.0.0"


def qiro_bin() -> str:
    """Locate the qiro CLI, preferring the checkout this widget lives in."""
    override = os.environ.get("QIRO_BIN")
    if override:
        return override
    here = Path(__file__).resolve().parent
    for candidate in (here / "qiro", here.parent / "bin" / "qiro"):
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    found = shutil.which("qiro")
    if found:
        return found
    return str(here / "qiro")


def runtime_dir() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    p = Path(base) / "qiro"
    p.mkdir(parents=True, exist_ok=True)
    return p


RT = runtime_dir()
SOCK = RT / "gui.sock"
LOCK = RT / "gui.lock"
PIDFILE = RT / "gui.pid"
STATE_FILE = RT / "gui_state.json"
LAST_ERROR = RT / "last_error"
LOG = RT / "gui.log"

LOG_FORMAT = "%(asctime)s %(levelname)s %(message)s"


def setup_logging(foreground: bool = False) -> None:
    handlers = []
    try:
        handlers.append(logging.FileHandler(LOG, mode="a", encoding="utf-8"))
    except Exception:
        pass
    if foreground:
        handlers.append(logging.StreamHandler())
    if handlers:
        logging.basicConfig(level=logging.INFO, format=LOG_FORMAT, handlers=handlers, force=True)


class QiroIcon(Gtk.ApplicationWindow):
    def __init__(self, app: Gtk.Application, cli_state: dict):
        super().__init__(application=app)
        self.cli_state = cli_state
        self.state = "idle"  # idle, recording, working, done, error
        self.visible = False
        self._poll_source = 0
        self._hide_source = 0
        self._spinner = None
        self._icon = None
        self._pressed = False
        self._dragging = False
        self._press_x = 0.0
        self._press_y = 0.0
        self._grab_cursor = (0.0, 0.0)
        self._drag_timer = 0
        self.monitor_name = None
        self.monitor_x = 0
        self.monitor_y = 0
        self.monitor_width = 1920
        self.monitor_height = 1080
        self.reserved_left = 0
        self.reserved_top = 0
        self.reserved_right = 0
        self.reserved_bottom = 0
        self.positioned = False
        self.margin_x = 0
        self.margin_y = 0
        self._build_ui()
        self._setup_socket()

    def _build_ui(self) -> None:
        Gtk4LayerShell.init_for_window(self)
        Gtk4LayerShell.set_namespace(self, "qiro")
        Gtk4LayerShell.set_layer(self, Gtk4LayerShell.Layer.TOP)
        Gtk4LayerShell.set_anchor(self, Gtk4LayerShell.Edge.TOP, True)
        Gtk4LayerShell.set_anchor(self, Gtk4LayerShell.Edge.LEFT, True)
        Gtk4LayerShell.set_anchor(self, Gtk4LayerShell.Edge.RIGHT, False)
        Gtk4LayerShell.set_anchor(self, Gtk4LayerShell.Edge.BOTTOM, False)
        Gtk4LayerShell.set_margin(self, Gtk4LayerShell.Edge.LEFT, 0)
        Gtk4LayerShell.set_margin(self, Gtk4LayerShell.Edge.TOP, 0)
        Gtk4LayerShell.set_exclusive_zone(self, 0)
        Gtk4LayerShell.set_keyboard_mode(self, Gtk4LayerShell.KeyboardMode.NONE)

        css = Gtk.CssProvider()
        css.load_from_string("""
        .wf-button {
            min-width: 52px;
            min-height: 52px;
            border-radius: 26px;
            background: rgba(20, 22, 28, 0.92);
            border: 1px solid rgba(255,255,255,0.12);
            box-shadow: 0 4px 16px rgba(0,0,0,0.45);
            padding: 0;
            margin: 0;
        }
        .wf-button:hover { background: rgba(30,33,42,0.96); }
        .wf-button:active { background: rgba(40,44,56,0.98); }
        .wf-idle { color: #e6e6e6; }
        .wf-recording { color: #ff3b30; }
        .wf-working { color: #f5a623; }
        .wf-done { color: #34c759; }
        .wf-error { color: #ff9500; }
        """)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        self.button = Gtk.Box()
        self.button.add_css_class("wf-button")
        self.button.set_size_request(SIZE, SIZE)
        self.button.set_halign(Gtk.Align.CENTER)
        self.button.set_valign(Gtk.Align.CENTER)
        self.button.set_overflow(Gtk.Overflow.HIDDEN)
        try:
            self.button.set_cursor(Gdk.Cursor.new_from_name("pointer"))
        except Exception:
            pass

        primary = Gtk.GestureClick(button=1)
        primary.connect("pressed", self._on_primary_pressed)
        primary.connect("released", self._on_primary_released)
        self.button.add_controller(primary)

        secondary = Gtk.GestureClick(button=3)
        secondary.connect("pressed", self._on_secondary_pressed)
        self.button.add_controller(secondary)

        self._set_icon("idle")
        self.win = self
        self.win.set_child(self.button)
        self.win.connect("close-request", self._on_close)

    def _icon_name(self, state: str) -> str | None:
        """Return the first icon that this theme actually has."""
        candidates = {
            "idle": ("audio-input-microphone-symbolic", "microphone-symbolic",
                     "audio-input-microphone"),
            "recording": ("media-record-symbolic", "media-record", "record"),
            "done": ("emblem-ok-symbolic", "object-select-symbolic", "emblem-ok"),
            "error": ("dialog-warning-symbolic", "dialog-warning", "dialog-error"),
        }.get(state, ("audio-input-microphone-symbolic",))
        try:
            display = Gdk.Display.get_default()
            theme = Gtk.IconTheme.get_for_display(display) if display else None
            if theme is not None:
                for name in candidates:
                    if theme.has_icon(name):
                        return name
        except Exception:
            pass
        return None

    def _set_icon(self, state: str) -> None:
        for child in list(self.button):
            self.button.remove(child)
        if state == "working":
            spinner = Gtk.Spinner(spinning=True, width_request=24, height_request=24)
            spinner.add_css_class("wf-working")
            spinner.set_halign(Gtk.Align.CENTER)
            spinner.set_valign(Gtk.Align.CENTER)
            self.button.append(spinner)
            self._spinner = spinner
            self._icon = None
        else:
            name = self._icon_name(state)
            if name:
                icon = Gtk.Image.new_from_icon_name(name)
                icon.set_pixel_size(24)
                icon.add_css_class(f"wf-{state}")
                icon.set_halign(Gtk.Align.CENTER)
                icon.set_valign(Gtk.Align.CENTER)
                widget = icon
            else:
                # Icon themes can be incomplete; a glyph keeps the button usable.
                glyph = {"idle": "🎤", "recording": "●", "done": "✓", "error": "!"}.get(state, "🎤")
                label = Gtk.Label(label=glyph)
                label.add_css_class(f"wf-{state}")
                label.set_halign(Gtk.Align.CENTER)
                label.set_valign(Gtk.Align.CENTER)
                widget = label
            self.button.append(widget)
            self._icon = widget
            self._spinner = None
        self.state = state
        try:
            self.button.set_sensitive(state not in ("working",))
        except Exception:
            pass

    def _on_primary_pressed(self, gesture, n_press, x, y) -> None:
        if self.state == "working":
            return
        self._pressed = True
        self._dragging = False
        self._press_x = x
        self._press_y = y
        cursor = self._cursor_pos()
        if cursor is None:
            cursor = (
                self.monitor_x + self.reserved_left + self.margin_x + x,
                self.monitor_y + self.reserved_top + self.margin_y + y,
            )
        self._grab_cursor = cursor
        if self._drag_timer:
            try:
                GLib.source_remove(self._drag_timer)
            except Exception:
                pass
        self._drag_timer = GLib.timeout_add(DRAG_POLL_MS, self._poll_drag)

    def _on_primary_released(self, gesture, n_press, x, y) -> None:
        self._stop_drag()
        if not self._pressed:
            return
        self._pressed = False
        if self._dragging:
            self._dragging = False
            return
        if math.hypot(x - self._press_x, y - self._press_y) > DRAG_THRESHOLD:
            return
        self._click_action()

    def _stop_drag(self) -> None:
        if self._drag_timer:
            try:
                GLib.source_remove(self._drag_timer)
            except Exception:
                pass
            self._drag_timer = 0
        self._pressed = False

    def _poll_drag(self) -> bool:
        if not self._pressed:
            self._drag_timer = 0
            return False
        cursor = self._cursor_pos()
        if cursor is None:
            return True
        if not self._dragging:
            dx = cursor[0] - self._grab_cursor[0]
            dy = cursor[1] - self._grab_cursor[1]
            if (dx * dx + dy * dy) ** 0.5 >= DRAG_THRESHOLD:
                self._dragging = True
        if self._dragging:
            self._move_icon(cursor[0] - self._press_x, cursor[1] - self._press_y)
        return True

    def _move_icon(self, desired_x: float, desired_y: float) -> None:
        min_x = self.monitor_x + self.reserved_left
        max_x = self.monitor_x + self.monitor_width - self.reserved_right - SIZE
        min_y = self.monitor_y + self.reserved_top
        max_y = self.monitor_y + self.monitor_height - self.reserved_bottom - SIZE
        if max_x < min_x:
            max_x = min_x
        if max_y < min_y:
            max_y = min_y
        x = min(max(desired_x, min_x), max_x)
        y = min(max(desired_y, min_y), max_y)
        mx = int(round(x - (self.monitor_x + self.reserved_left)))
        my = int(round(y - (self.monitor_y + self.reserved_top)))
        if mx != self.margin_x or my != self.margin_y:
            self.margin_x = mx
            self.margin_y = my
            Gtk4LayerShell.set_margin(self, Gtk4LayerShell.Edge.LEFT, self.margin_x)
            Gtk4LayerShell.set_margin(self, Gtk4LayerShell.Edge.TOP, self.margin_y)

    def _cursor_pos(self):
        try:
            out = subprocess.run(
                ["hyprctl", "cursorpos"],
                capture_output=True,
                text=True,
                timeout=1,
            ).stdout.strip()
        except Exception:
            return None
        if "," not in out:
            return None
        try:
            a, b = out.split(",", 1)
            return float(a.strip()), float(b.strip())
        except Exception:
            return None

    def _on_secondary_pressed(self, gesture, n_press, x, y) -> None:
        self._hide()

    def _click_action(self) -> None:
        logging.info("icon clicked (state=%s)", self.state)
        if self.state == "idle":
            self._start_recording()
        elif self.state == "recording":
            self._stop_recording()

    def _place_on_focused_monitor(self) -> None:
        try:
            out = subprocess.run(
                ["hyprctl", "activewindow", "-j"],
                capture_output=True,
                text=True,
                timeout=2,
            ).stdout.strip()
            data = json.loads(out)
            mon = data.get("monitor")
            monitors = json.loads(
                subprocess.run(
                    ["hyprctl", "monitors", "-j"],
                    capture_output=True,
                    text=True,
                    timeout=2,
                ).stdout
            )
            focused = None
            for m in monitors:
                if mon is not None and m.get("id") == mon:
                    focused = m
                    break
            if focused is None:
                for m in monitors:
                    if m.get("focused"):
                        focused = m
                        break
            if focused is None:
                return
            changed = focused.get("name") != self.monitor_name
            self.monitor_name = focused.get("name")
            self.monitor_x = int(focused.get("x", 0))
            self.monitor_y = int(focused.get("y", 0))
            self.monitor_width = int(focused.get("width", self.monitor_width))
            self.monitor_height = int(focused.get("height", self.monitor_height))
            reserved = focused.get("reserved", [0, 0, 0, 0])
            if isinstance(reserved, list) and len(reserved) >= 4:
                self.reserved_left = int(reserved[0])
                self.reserved_top = int(reserved[1])
                self.reserved_right = int(reserved[2])
                self.reserved_bottom = int(reserved[3])
            display = Gdk.Display.get_default()
            if display:
                for mon in display.get_monitors():
                    try:
                        if mon.get_connector() == self.monitor_name:
                            Gtk4LayerShell.set_monitor(self, mon)
                            break
                    except Exception:
                        pass
            if changed:
                self.positioned = False
        except Exception as exc:
            logging.warning("monitor placement failed: %s", exc)

    def _set_default_position(self) -> None:
        self.margin_x = max(0, self.monitor_width - self.reserved_left - self.reserved_right - SIZE - 16)
        self.margin_y = 16
        self.positioned = True
        self._apply_margins()

    def _apply_margins(self) -> None:
        Gtk4LayerShell.set_margin(self, Gtk4LayerShell.Edge.LEFT, self.margin_x)
        Gtk4LayerShell.set_margin(self, Gtk4LayerShell.Edge.TOP, self.margin_y)

    def _show(self) -> None:
        self._place_on_focused_monitor()
        if not self.positioned:
            self._set_default_position()
        else:
            self._apply_margins()
        if self._hide_source:
            try:
                GLib.source_remove(self._hide_source)
            except Exception:
                pass
            self._hide_source = 0
        if self.state in ("done", "error"):
            self._set_icon("idle")
        self.win.present()
        self.visible = True

    def _run_qiro(self, *args: str, timeout: float | None = None) -> subprocess.CompletedProcess:
        env = dict(os.environ, QIRO_QUIET="1")
        return subprocess.run(
            [qiro_bin(), *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
        )

    def _hide(self) -> None:
        self._stop_drag()
        if self.state == "recording":
            try:
                self._run_qiro("cancel", timeout=10)
            except Exception as exc:
                logging.warning("cancel failed: %s", exc)
        self._set_icon("idle")
        self.win.set_visible(False)
        self.visible = False

    def _start_recording(self) -> None:
        self._set_icon("recording")
        try:
            self._run_qiro("start", timeout=15)
        except Exception as exc:
            logging.error("start failed: %s", exc)
            self._set_icon("error")
            self._schedule_hide(4000)

    def _stop_recording(self) -> None:
        # Never block the GTK main loop: the spinner must keep animating while
        # the audio is uploaded and transcribed in the background.
        self._set_icon("working")
        try:
            subprocess.Popen(
                [qiro_bin(), "stop"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=dict(os.environ, QIRO_QUIET="1"),
                start_new_session=True,
            )
        except Exception as exc:
            logging.error("stop failed: %s", exc)
            self._set_icon("error")
            self._schedule_hide(4000)
            return
        self._poll_source = GLib.timeout_add(250, self._poll_status)

    def _poll_status(self) -> bool:
        try:
            out = self._run_qiro("status", timeout=2).stdout.strip()
        except Exception:
            return True
        if out == "idle":
            if self._check_last_error():
                self._set_icon("error")
                self._schedule_hide(4000)
            else:
                self._set_icon("done")
                self._schedule_hide(1300)
            return False
        return True

    def _check_last_error(self) -> bool:
        try:
            return LAST_ERROR.exists() and LAST_ERROR.read_text().strip() != ""
        except Exception:
            return False

    def _schedule_hide(self, ms: int) -> None:
        if self._hide_source:
            try:
                GLib.source_remove(self._hide_source)
            except Exception:
                pass
        self._hide_source = GLib.timeout_add(ms, self._after_done)

    def _after_done(self) -> None:
        self._hide_source = 0
        self._set_icon("idle")
        return False

    def _on_close(self, *args) -> bool:
        return True

    def _setup_socket(self) -> None:
        try:
            if SOCK.exists():
                SOCK.unlink()
        except Exception:
            pass
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(str(SOCK))
        self.server.listen(4)
        self.server.setblocking(False)
        GLib.io_add_watch(self.server, GLib.IO_IN, self._on_socket_activity)

    def _on_socket_activity(self, source, cond) -> bool:
        try:
            conn, _ = self.server.accept()
            conn.settimeout(1.0)
            data = conn.recv(256).decode().strip()
            conn.close()
        except Exception:
            return True
        if not data:
            return True
        cmd = data.split()[0]
        if cmd == "toggle":
            if self.visible:
                self._hide()
            else:
                self._show()
        elif cmd == "show":
            self._show()
        elif cmd == "hide":
            self._hide()
        elif cmd == "start":
            self._show()
            if self.state == "idle":
                self._start_recording()
        elif cmd == "stop":
            if self.state == "recording":
                self._stop_recording()
        elif cmd == "cancel":
            self._hide()
        elif cmd == "quit":
            self._quit()
        return True

    def _quit(self) -> None:
        try:
            if self.server:
                self.server.close()
        except Exception:
            pass
        try:
            if SOCK.exists():
                SOCK.unlink()
        except Exception:
            pass
        Gtk.Application.get_default().quit()


def send_command(cmd: str, deadline: float = 2.0) -> bool:
    """Forward a command to a running daemon.

    The daemon may still be initialising when a second hotkey press arrives
    (the lock is taken before the socket is bound), so retry briefly.
    """
    end = time.monotonic() + deadline
    last_error = None
    while True:
        s = None
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.settimeout(0.5)
            s.connect(str(SOCK))
            s.sendall((cmd + "\n").encode())
            s.close()
            return True
        except Exception as exc:
            last_error = exc
            if s is not None:
                try:
                    s.close()
                except Exception:
                    pass
            if time.monotonic() >= end:
                break
            time.sleep(0.05)
    logging.error("send_command %s failed: %s", cmd, last_error)
    return False


def daemonize() -> None:
    """Double-fork so a hotkey or a terminal invocation both return promptly."""
    if os.environ.get("QIRO_GUI_DAEMONIZED") == "1":
        return
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:
        pass
    if os.fork() > 0:
        os._exit(0)
    os.setsid()
    if os.fork() > 0:
        os._exit(0)
    os.environ["QIRO_GUI_DAEMONIZED"] = "1"
    os.umask(0o077)
    os.chdir("/")
    try:
        devnull = os.open(os.devnull, os.O_RDWR)
        os.dup2(devnull, 0)
        os.dup2(devnull, 1)
        logfd = os.open(str(LOG), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        os.dup2(logfd, 2)
    except Exception:
        pass


def _cleanup() -> None:
    try:
        if SOCK.exists():
            SOCK.unlink()
    except Exception:
        pass
    try:
        if PIDFILE.exists():
            PIDFILE.unlink()
    except Exception:
        pass


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = {a for a in sys.argv[1:] if a.startswith("--")}
    cmd = args[0] if args else "toggle"

    if cmd in ("version", "-V") or "--version" in flags:
        print(f"qiro-gui {VERSION}")
        return 0
    if cmd in ("-h", "help") or "--help" in flags:
        print(
            "usage: qiro-gui [toggle|show|hide|start|stop|cancel|quit|status]\n\n"
            "  toggle   show the widget, or hide/cancel it       (default)\n"
            "  show     show the widget\n"
            "  hide     hide and cancel recording\n"
            "  start    show the widget and start recording\n"
            "  stop     stop recording and insert the transcript\n"
            "  quit     stop the background daemon\n"
            "  --foreground  stay attached to the terminal\n"
            "  --version     print the version"
        )
        return 0

    foreground = "--foreground" in flags or os.environ.get("QIRO_GUI_FOREGROUND") == "1"
    setup_logging(foreground=foreground)

    if cmd == "status":
        try:
            probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            probe.settimeout(0.5)
            probe.connect(str(SOCK))
            probe.close()
            print("running")
            return 0
        except Exception:
            print("stopped")
            return 1

    lock_fd = os.open(str(LOCK), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        import fcntl

        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        is_daemon = True
    except Exception:
        is_daemon = False

    if not is_daemon:
        # Another daemon is running (or starting); forward the command.
        if not send_command(cmd):
            logging.error("qiro-gui daemon did not accept %r", cmd)
            # Nothing to hide/cancel/quit when no widget is running.
            if cmd in ("hide", "cancel", "stop", "quit"):
                try:
                    SOCK.unlink(missing_ok=True)
                except Exception:
                    pass
                return 0
            return 1
        return 0

    if not (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
        logging.error("no Wayland or X display; cannot show the widget")
        return 1

    if not foreground:
        daemonize()

    # Keep the lock description open for the daemon's lifetime.
    globals()["_LOCK_FD"] = lock_fd
    try:
        PIDFILE.write_text(str(os.getpid()))
        os.chmod(PIDFILE, 0o600)
    except Exception:
        pass
    atexit.register(_cleanup)

    logging.info("starting daemon pid=%s cmd=%s", os.getpid(), cmd)

    app = Gtk.Application(application_id="org.qiro.icon")
    state = {"cmd": cmd}
    window = {"win": None}

    def on_activate(a):
        win = QiroIcon(a, state)
        win.set_default_size(SIZE, SIZE)
        window["win"] = win
        cmd = state["cmd"]
        if cmd == "start":
            GLib.idle_add(lambda: (win._show(), win._start_recording()))
        elif cmd == "show":
            GLib.idle_add(win._show)
        elif cmd in ("hide", "cancel"):
            GLib.idle_add(win._hide)
        elif cmd == "stop":
            GLib.idle_add(lambda: (win._show(), win._stop_recording() if win.state == "recording" else None))
        else:
            GLib.idle_add(win._show)

    def on_signal(*_):
        logging.info("received signal, quitting")
        GLib.idle_add(app.quit)

    def on_shutdown(*_args):
        _cleanup()

    app.connect("activate", on_activate)
    app.connect("shutdown", on_shutdown)
    try:
        signal.signal(signal.SIGTERM, on_signal)
        signal.signal(signal.SIGINT, on_signal)
    except Exception:
        pass

    try:
        app.run()
    except Exception:
        logging.exception("fatal error in the qiro widget")
        return 1
    finally:
        _cleanup()
    return 0


if __name__ == "__main__":
    sys.exit(main())
