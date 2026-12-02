#!/usr/bin/env python3
"""Qiro GTK4 layer-shell floating icon widget — universal Wayland version."""

import json
import logging
import math
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")

from gi.repository import Gdk, GLib, Gtk, Gtk4LayerShell

SIZE = 76
EXPANDED_WIDTH = 176
DRAG_THRESHOLD = 4
ASSETS = Path(__file__).resolve().parent.parent / "assets" / "widget"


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

logging.basicConfig(
    filename=str(LOG),
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)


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
        self._drag_start_margin_x = 0
        self._drag_start_margin_y = 0
        
        # Monitor info - will be auto-detected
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
        self._detect_monitor()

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
            min-width: 76px;
            min-height: 76px;
            border-radius: 25px;
            background: linear-gradient(145deg, rgba(28,30,38,0.97), rgba(10,11,15,0.98));
            border: 1px solid rgba(255,255,255,0.16);
            box-shadow: 0 10px 30px rgba(0,0,0,0.52), inset 0 1px rgba(255,255,255,0.09);
            padding: 5px;
            margin: 0;
        }
        .wf-button:hover { background: linear-gradient(145deg, rgba(40,42,52,0.99), rgba(15,16,21,0.99)); }
        .wf-button:active { background: rgba(20,22,28,0.99); }
        .wf-button.wf-recording { border-color: rgba(255,70,70,0.85); box-shadow: 0 0 0 3px rgba(240,40,46,0.2), 0 10px 30px rgba(0,0,0,0.5); }
        .wf-button.wf-working { border-color: rgba(245,166,35,0.62); }
        .wf-button.wf-expanded { min-width: 176px; min-height: 76px; padding: 5px 10px 5px 5px; }
        .wf-art { min-width: 64px; min-height: 64px; }
        .wf-caption { color: #f8f8fa; font: 600 12px sans-serif; letter-spacing: 0.2px; }
        .wf-pill { background: rgba(12,13,17,0.96); border: 1px solid rgba(255,255,255,0.16); border-radius: 13px; padding: 5px 9px; box-shadow: 0 5px 16px rgba(0,0,0,0.38); }
        .wf-pill-recording { border-color: rgba(255,85,85,0.45); }
        .wf-pill-working { border-color: rgba(245,166,35,0.45); }
        .wf-pulse { color: #ff5555; }
        .wf-idle { color: #e6e6e6; }
        .wf-done { color: #34c759; }
        .wf-error { color: #ff9500; }
        """)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        self.button = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.button.add_css_class("wf-button")
        self.button.set_size_request(SIZE, SIZE)
        self.button.set_halign(Gtk.Align.CENTER)
        self.button.set_valign(Gtk.Align.CENTER)
        self.button.set_overflow(Gtk.Overflow.VISIBLE)
        try:
            self.button.set_cursor(Gdk.Cursor.new_from_name("pointer"))
        except Exception:
            pass

        primary = Gtk.GestureClick(button=1)
        primary.connect("pressed", self._on_primary_pressed)
        primary.connect("released", self._on_primary_released)
        self.button.add_controller(primary)

        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._on_drag_begin)
        drag.connect("drag-update", self._on_drag_update)
        drag.connect("drag-end", self._on_drag_end)
        self.button.add_controller(drag)

        secondary = Gtk.GestureClick(button=3)
        secondary.connect("pressed", self._on_secondary_pressed)
        self.button.add_controller(secondary)

        self._set_icon("idle")
        self.win = self
        self.win.set_child(self.button)
        self.win.connect("close-request", self._on_close)

    def _set_icon(self, state: str) -> None:
        for child in list(self.button):
            self.button.remove(child)
        self.button.remove_css_class("wf-recording")
        self.button.remove_css_class("wf-working")
        self.button.remove_css_class("wf-expanded")

        if state in ("recording", "working"):
            self.button.add_css_class(f"wf-{state}")
            image_name = "listening.svg" if state == "recording" else "waiting.svg"
            art = Gtk.Picture.new_for_filename(str(ASSETS / image_name))
            art.set_content_fit(Gtk.ContentFit.CONTAIN)
            art.set_size_request(64, 64)
            art.add_css_class("wf-art")
            self.button.append(art)
            self.button.add_css_class("wf-expanded")
            self.button.set_size_request(EXPANDED_WIDTH, SIZE)
            self._icon = art

            pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            pill.add_css_class("wf-pill")
            pill.add_css_class("wf-pill-recording" if state == "recording" else "wf-pill-working")
            if state == "recording":
                dot = Gtk.Label(label="●")
                dot.add_css_class("wf-pulse")
                pill.append(dot)
                caption = "Listening"
            else:
                spinner = Gtk.Spinner(spinning=True, width_request=13, height_request=13)
                pill.append(spinner)
                caption = "Wait"
            label = Gtk.Label(label=caption)
            label.add_css_class("wf-caption")
            pill.append(label)
            self.button.append(pill)
            self._spinner = None
        else:
            self.button.set_size_request(SIZE, SIZE)
            if state == "idle":
                icon = Gtk.Picture.new_for_filename(str(ASSETS / "idle.svg"))
                icon.set_content_fit(Gtk.ContentFit.CONTAIN)
                icon.set_size_request(64, 64)
                icon.add_css_class("wf-art")
                self.button.append(icon)
                self._icon = icon
                self._spinner = None
                self.state = state
                try:
                    STATE_FILE.write_text(state)
                except OSError:
                    logging.debug("could not write widget state", exc_info=True)
                self.button.set_sensitive(True)
                return
            icon = Gtk.Image.new_from_icon_name(
                {
                    "idle": "audio-input-microphone-symbolic",
                    "done": "emblem-ok-symbolic",
                    "error": "dialog-warning-symbolic",
                }.get(state, "audio-input-microphone-symbolic")
            )
            icon.set_pixel_size(28)
            icon.add_css_class(f"wf-{state}")
            icon.set_halign(Gtk.Align.CENTER)
            icon.set_valign(Gtk.Align.CENTER)
            self.button.append(icon)
            self._icon = icon
            self._spinner = None

        self.state = state
        try:
            STATE_FILE.write_text(state)
        except OSError:
            logging.debug("could not write widget state", exc_info=True)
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

    def _on_primary_released(self, gesture, n_press, x, y) -> None:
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
        self._pressed = False

    def _on_drag_begin(self, gesture, start_x: float, start_y: float) -> None:
        self._drag_start_margin_x = self.margin_x
        self._drag_start_margin_y = self.margin_y

    def _on_drag_update(self, gesture, offset_x: float, offset_y: float) -> None:
        if math.hypot(offset_x, offset_y) < DRAG_THRESHOLD:
            return
        self._dragging = True
        self._move_icon(
            self.monitor_x + self.reserved_left + self._drag_start_margin_x + offset_x,
            self.monitor_y + self.reserved_top + self._drag_start_margin_y + offset_y,
        )

    def _on_drag_end(self, gesture, offset_x: float, offset_y: float) -> None:
        if self._dragging:
            self._pressed = False
            self._dragging = False

    def _move_icon(self, desired_x: float, desired_y: float) -> None:
        min_x = self.monitor_x + self.reserved_left
        width = EXPANDED_WIDTH if self.state in ("recording", "working") else SIZE
        max_x = self.monitor_x + self.monitor_width - self.reserved_right - width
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
        """Get cursor position - works on multiple Wayland compositors."""
        # Try hyprctl (Hyprland)
        try:
            out = subprocess.run(
                ["hyprctl", "cursorpos"],
                capture_output=True,
                text=True,
                timeout=1,
            ).stdout.strip()
            if "," in out:
                a, b = out.split(",", 1)
                return float(a.strip()), float(b.strip())
        except Exception:
            pass
        
        # Try swaymsg (Sway)
        try:
            out = subprocess.run(
                ["swaymsg", "-t", "get_inputs"],
                capture_output=True,
                text=True,
                timeout=1,
            ).stdout.strip()
            # Sway doesn't easily give cursor pos, skip
        except Exception:
            pass
        
        # Try wlr-ctl (generic wlroots)
        try:
            out = subprocess.run(
                ["wlr-ctl", "cursor", "position"],
                capture_output=True,
                text=True,
                timeout=1,
            ).stdout.strip()
            if " " in out:
                a, b = out.split(" ", 1)
                return float(a), float(b)
        except Exception:
            pass
        
        # Try reading from libinput debug events (last resort, requires root)
        # Not practical for normal use
        
        return None

    def _on_secondary_pressed(self, gesture, n_press, x, y) -> None:
        self._hide()

    def _click_action(self) -> None:
        logging.info("icon clicked (state=%s)", self.state)
        if self.state == "idle":
            self._start_recording()
        elif self.state == "recording":
            self._stop_recording()

    def _detect_monitor(self) -> None:
        """Auto-detect monitor info for current compositor."""
        # Try Hyprland
        if self._detect_hyprland():
            return
        # Try Sway
        if self._detect_sway():
            return
        # Try generic wlroots via wlr-randr
        if self._detect_wlr_randr():
            return
        # Fallback: use GDK monitor info
        self._detect_gdk()

    def _detect_hyprland(self) -> bool:
        try:
            # Get active window to find its monitor
            out = subprocess.run(
                ["hyprctl", "activewindow", "-j"],
                capture_output=True,
                text=True,
                timeout=2,
            ).stdout.strip()
            data = json.loads(out)
            mon_id = data.get("monitor")
            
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
                if mon_id is not None and m.get("id") == mon_id:
                    focused = m
                    break
            if focused is None:
                for m in monitors:
                    if m.get("focused"):
                        focused = m
                        break
            if focused is None and monitors:
                focused = monitors[0]
            
            if focused:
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
                
                # Set GTK monitor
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
                return True
        except Exception as exc:
            logging.debug("Hyprland monitor detection failed: %s", exc)
        return False

    def _detect_sway(self) -> bool:
        try:
            # Get focused output
            out = subprocess.run(
                ["swaymsg", "-t", "get_outputs"],
                capture_output=True,
                text=True,
                timeout=2,
            ).stdout.strip()
            outputs = json.loads(out)
            
            focused_output = None
            for o in outputs:
                if o.get("focused"):
                    focused_output = o
                    break
            if focused_output is None and outputs:
                focused_output = outputs[0]
            
            if focused_output:
                rect = focused_output.get("rect", {})
                self.monitor_name = focused_output.get("name")
                self.monitor_x = int(rect.get("x", 0))
                self.monitor_y = int(rect.get("y", 0))
                self.monitor_width = int(rect.get("width", self.monitor_width))
                self.monitor_height = int(rect.get("height", self.monitor_height))
                
                # Set GTK monitor
                display = Gdk.Display.get_default()
                if display:
                    for mon in display.get_monitors():
                        try:
                            if mon.get_connector() == self.monitor_name:
                                Gtk4LayerShell.set_monitor(self, mon)
                                break
                        except Exception:
                            pass
                return True
        except Exception as exc:
            logging.debug("Sway monitor detection failed: %s", exc)
        return False

    def _detect_wlr_randr(self) -> bool:
        try:
            out = subprocess.run(
                ["wlr-randr", "--json"],
                capture_output=True,
                text=True,
                timeout=2,
            ).stdout.strip()
            outputs = json.loads(out)
            
            # Find the first enabled output
            for o in outputs:
                if o.get("enabled"):
                    self.monitor_name = o.get("name")
                    # wlr-randr doesn't give position easily, assume primary at 0,0
                    self.monitor_x = 0
                    self.monitor_y = 0
                    modes = o.get("modes", [])
                    if modes:
                        current = next((m for m in modes if m.get("current")), modes[0])
                        self.monitor_width = int(current.get("width", self.monitor_width))
                        self.monitor_height = int(current.get("height", self.monitor_height))
                    
                    display = Gdk.Display.get_default()
                    if display:
                        for mon in display.get_monitors():
                            try:
                                if mon.get_connector() == self.monitor_name:
                                    Gtk4LayerShell.set_monitor(self, mon)
                                    break
                            except Exception:
                                pass
                    return True
        except Exception as exc:
            logging.debug("wlr-randr monitor detection failed: %s", exc)
        return False

    def _detect_gdk(self) -> bool:
        """Fallback: use GDK to get primary monitor."""
        try:
            display = Gdk.Display.get_default()
            if not display:
                return False
            
            # Get primary monitor or first monitor
            monitor = display.get_primary_monitor()
            if not monitor:
                monitors = display.get_monitors()
                if monitors.get_n_items() > 0:
                    monitor = monitors.get_item(0)
            
            if monitor:
                self.monitor_name = monitor.get_connector() or "default"
                geometry = monitor.get_geometry()
                self.monitor_x = geometry.x
                self.monitor_y = geometry.y
                self.monitor_width = geometry.width
                self.monitor_height = geometry.height
                
                Gtk4LayerShell.set_monitor(self, monitor)
                return True
        except Exception as exc:
            logging.debug("GDK monitor detection failed: %s", exc)
        return False

    def _set_default_position(self) -> None:
        """Position at top-right of monitor (inside reserved area)."""
        self.margin_x = max(0, self.monitor_width - self.reserved_left - self.reserved_right - SIZE - 16)
        self.margin_y = 16
        self.positioned = True
        self._apply_margins()

    def _apply_margins(self) -> None:
        Gtk4LayerShell.set_margin(self, Gtk4LayerShell.Edge.LEFT, self.margin_x)
        Gtk4LayerShell.set_margin(self, Gtk4LayerShell.Edge.TOP, self.margin_y)

    def _show(self) -> None:
        # Re-detect monitor in case it changed
        self._detect_monitor()
        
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
        elif self.state in ("recording", "working"):
            # Restore width if GTK recreated the window during a monitor change.
            self.button.set_size_request(EXPANDED_WIDTH, SIZE)
        
        self.win.present()
        self.visible = True

    def _hide(self) -> None:
        self._stop_drag()
        if self.state == "recording":
            subprocess.run(
                [str(Path(__file__).resolve().parent / "qiro"), "cancel"],
                capture_output=True,
                text=True,
            )
        self._set_icon("idle")
        self.win.set_visible(False)
        self.visible = False

    def _start_recording(self) -> None:
        # Starting pw-record should be quick, but verify its actual state before
        # advertising that recording began. The CLI persists startup failures.
        LAST_ERROR.unlink(missing_ok=True)
        result = subprocess.run(
            [str(Path(__file__).resolve().parent / "qiro"), "start"],
            capture_output=True,
            text=True,
            timeout=5,
            env={**os.environ, "QIRO_QUIET": "1"},
        )
        try:
            status = subprocess.run(
                [str(Path(__file__).resolve().parent / "qiro"), "status"],
                capture_output=True, text=True, timeout=2,
            ).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            status = ""
        if result.returncode == 0 and status == "recording":
            self._set_icon("recording")
            return
        detail = LAST_ERROR.read_text().strip() if LAST_ERROR.exists() else "Could not start the microphone recorder"
        logging.error("recording start failed: %s", detail)
        self._set_icon("error")
        self._schedule_hide(4000)

    def _stop_recording(self) -> None:
        self._set_icon("working")
        # Transcription can take over a minute. Keep it off GTK's main loop so
        # click handling, socket commands and status polling continue working.
        self._stop_process = subprocess.Popen(
            [str(Path(__file__).resolve().parent / "qiro"), "stop"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env={**os.environ, "QIRO_QUIET": "1"},
        )
        self._poll_source = GLib.timeout_add(250, self._poll_status)

    def _poll_status(self) -> bool:
        process = getattr(self, "_stop_process", None)
        if process is not None and process.poll() is None:
            return True
        if process is not None:
            self._stop_process = None
        try:
            out = subprocess.run(
                [str(Path(__file__).resolve().parent / "qiro"), "status"],
                capture_output=True,
                text=True,
                timeout=2,
            ).stdout.strip()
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

    def _after_done(self) -> bool:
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
        try:
            STATE_FILE.unlink(missing_ok=True)
        except Exception:
            pass
        Gtk.Application.get_default().quit()


def send_command(cmd: str) -> bool:
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(0.5)
            s.connect(str(SOCK))
            s.sendall((cmd + "\n").encode())
        return True
    except Exception as exc:
        logging.error("send_command %s failed: %s", cmd, exc)
        return False


def _recover_stale_daemon(lock_fd: int, cmd: str) -> bool:
    """Recover a wedged GUI that owns the lock but has a dead command socket."""
    try:
        state = STATE_FILE.read_text().strip()
    except OSError:
        state = ""
    if state in ("recording", "working"):
        logging.error("GUI socket failed while state is %s; leaving active take alone", state)
        return False

    try:
        pid = int(PIDFILE.read_text().strip())
        command = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
        if str(Path(__file__).resolve()) not in command:
            return False
        os.kill(pid, 15)
    except (OSError, ValueError):
        pass

    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        try:
            import fcntl
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                SOCK.unlink(missing_ok=True)
            except OSError:
                pass
            logging.warning("recovered stale GUI process; starting a fresh widget")
            return True
        except BlockingIOError:
            time.sleep(0.05)
        except OSError:
            break
    return send_command(cmd)


def main() -> None:
    lock_fd = os.open(str(LOCK), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        import fcntl
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except Exception:
        # Another daemon is running; forward command.
        cmd = sys.argv[1] if len(sys.argv) > 1 else "toggle"
        if send_command(cmd) or not _recover_stale_daemon(lock_fd, cmd):
            return

    # become daemon
    try:
        PIDFILE.write_text(str(os.getpid()))
    except Exception:
        pass

    app = Gtk.Application(application_id="org.qiro.icon")
    state = {"cmd": sys.argv[1] if len(sys.argv) > 1 else "toggle"}

    def on_activate(a):
        win = QiroIcon(a, state)
        win.set_default_size(SIZE, SIZE)
        cmd = state["cmd"]
        if cmd == "start":
            GLib.idle_add(lambda: (win._show(), win._start_recording()))
        elif cmd == "show":
            GLib.idle_add(win._show)
        elif cmd == "hide" or cmd == "cancel":
            GLib.idle_add(win._hide)
        elif cmd == "stop":
            GLib.idle_add(lambda: (win._show(), win._stop_recording() if win.state == "recording" else None))
        else:
            GLib.idle_add(win._show)

    app.connect("activate", on_activate)
    app.run()


if __name__ == "__main__":
    main()
