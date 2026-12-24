#!/usr/bin/env python3
"""Qiro GTK4 layer-shell floating icon widget — universal Wayland version."""

import json
import logging
import math
import os
import random
import socket
import subprocess
import sys
import time
from pathlib import Path

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Gtk4LayerShell", "1.0")

from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Gtk4LayerShell
from qiro_preview import accept_preview_event, log_metric

SIZE = 104
EXPANDED_WIDTH = 168
WAIT_WIDTH = 140
DRAG_THRESHOLD = 4
ASSETS = Path(__file__).resolve().parent.parent / "assets" / "widget"
QIRO = Path(__file__).resolve().parent / "qiro"
# The launcher preloads gtk4-layer-shell for this GTK process only. Leaking it
# into qiro would make every command qiro spawns ~20 ms slower (GTK startup).
CHILD_ENV = {k: v for k, v in {**os.environ, "QIRO_QUIET": "1"}.items() if k != "LD_PRELOAD"}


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


class MascotView(Gtk.DrawingArea):
    """The floating widget mascot: live cursor eyes, head lean, blinks, boops."""

    SIZE = 100
    FRAME = 256.0
    SQUASH_SECONDS = 0.42
    # Eye centres in 256x256 frame coordinates: (x, y, outer-corner side).
    EYES = ((99.0, 134.6, -1.0), (160.0, 134.6, 1.0))
    STATE_FACES = {
        "recording": "brij-react-0.png",
        "working": "brij-react-7.png",
        "done": "brij-react-8.png",
        "error": "brij-react-6.png",
    }
    PAYOFFS = ("brij-react-1.png", "brij-react-2.png", "brij-react-8.png")
    IDLE_BASE = "brij-idle-base.png"
    IDLE_FACE = "brij-idle.png"

    def __init__(self):
        super().__init__()
        self._state = "idle"
        self._pixbufs = {}
        self._override = None
        self._override_source = 0
        self._blink_source = 0
        self._squash_source = 0
        self._squash_started = 0.0
        self._boop_count = 0
        self._boop_at = 0.0
        self._gaze_x = 0.0
        self._gaze_y = 0.0
        self._head_x = 0.0
        self._head_y = 0.0
        self._target_x = 0.0
        self._target_y = 0.0
        self._phase = 0.0
        self._last_tick = time.monotonic()
        self._last_draw = 0.0
        self.set_content_width(self.SIZE)
        self.set_content_height(self.SIZE)
        self.set_size_request(self.SIZE, self.SIZE)
        self.set_can_target(False)
        self.add_css_class("wf-art")
        self.set_draw_func(self._draw)
        for name in self._all_frames():
            self._pixbuf(name)
        self._schedule_blink()
        self._anim_source = GLib.timeout_add(33, self._tick_anim)

    @staticmethod
    def _all_frames():
        return [MascotView.IDLE_BASE, MascotView.IDLE_FACE,
                "brij-react-0.png", "brij-react-1.png", "brij-react-2.png",
                "brij-react-6.png", "brij-react-7.png", "brij-react-8.png"]

    def _pixbuf(self, name):
        if name not in self._pixbufs:
            path = ASSETS / name
            try:
                pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), 256, 256, True)
            except Exception:
                logging.exception("could not load mascot frame %s", path)
                pix = None
            self._pixbufs[name] = pix
        return self._pixbufs[name]

    def set_state(self, state):
        self._state = state
        if state == "error":
            self._clear_override()
        if state != "idle":
            self._clear_override()
        self.queue_draw()

    # ------------------------------------------------------ cursor tracking -

    def set_gaze(self, gx, gy):
        """Target look direction, each axis in -1..1."""
        gx = max(-1.0, min(1.0, gx))
        gy = max(-1.0, min(1.0, gy))
        if abs(gx - self._target_x) < 0.004 and abs(gy - self._target_y) < 0.004:
            return
        self._target_x = gx
        self._target_y = gy

    def reset_gaze(self):
        self._target_x = 0.0
        self._target_y = 0.0
        self._gaze_x = 0.0
        self._gaze_y = 0.0
        self._head_x = 0.0
        self._head_y = 0.0
        self.queue_draw()

    def _tick_anim(self):
        now = time.monotonic()
        dt = min(0.1, max(0.0, now - self._last_tick))
        self._last_tick = now
        if not self.get_mapped():
            return True
        if self._state != "idle" or self._override is not None:
            return True
        self._phase = (self._phase + dt) % 100.0
        # Eyes lead, the head follows a little later like a real character.
        ke = 1.0 - math.exp(-dt * 18.0)
        kh = 1.0 - math.exp(-dt * 6.5)
        before = (self._gaze_x, self._gaze_y, self._head_x, self._head_y)
        self._gaze_x += (self._target_x - self._gaze_x) * ke
        self._gaze_y += (self._target_y - self._gaze_y) * ke
        self._head_x += (self._target_x - self._head_x) * kh
        self._head_y += (self._target_y - self._head_y) * kh
        for attr, target in (("_gaze_x", "_target_x"), ("_gaze_y", "_target_y"),
                             ("_head_x", "_target_x"), ("_head_y", "_target_y")):
            if abs(getattr(self, attr) - getattr(self, target)) < 0.002:
                setattr(self, attr, getattr(self, target))
        moved = any(abs(a - b) > 0.0008 for a, b in zip(
            before, (self._gaze_x, self._gaze_y, self._head_x, self._head_y)))
        if moved or self._squash_started or (now - self._last_draw) >= 0.135:
            self._last_draw = now
            self.queue_draw()
        return True

    # ----------------------------------------------------------- drawing ----

    @staticmethod
    def _eye_path(cr, cx, cy, side):
        def P(u, v):
            return cx + side * u, cy + v
        cr.move_to(*P(-15.5, 2.0))
        cr.curve_to(*P(-7.0, -15.5), *P(7.0, -16.0), *P(16.5, 0.5))
        cr.curve_to(*P(8.5, 12.5), *P(-8.5, 13.5), *P(-15.5, 2.0))
        cr.close_path()

    def _draw_eyes(self, cr, gx, gy):
        for cx, cy, side in self.EYES:
            ix = cx + gx * 9.6
            iy = cy + gy * 4.2
            # Sclera with a soft shadow under the upper lid.
            cr.save()
            self._eye_path(cr, cx, cy, side)
            cr.set_source_rgb(0.99, 0.975, 0.95)
            cr.fill_preserve()
            cr.clip()
            grad = cairo.LinearGradient(0, cy - 14, 0, cy + 2)
            grad.add_color_stop_rgba(0.0, 0.45, 0.28, 0.16, 0.28)
            grad.add_color_stop_rgba(1.0, 0.45, 0.28, 0.16, 0.0)
            cr.set_source(grad)
            cr.paint()
            # Iris, pupil and highlights.
            cr.arc(ix, iy, 9.3, 0, 2 * math.pi)
            cr.set_source_rgb(0.36, 0.20, 0.075)
            cr.fill_preserve()
            cr.set_source_rgb(0.12, 0.055, 0.02)
            cr.set_line_width(1.9)
            cr.stroke()
            cr.arc(ix, iy, 4.9, 0, 2 * math.pi)
            cr.set_source_rgb(0.035, 0.025, 0.02)
            cr.fill()
            cr.arc(ix - 3.3, iy - 3.4, 2.35, 0, 2 * math.pi)
            cr.set_source_rgb(1, 1, 1)
            cr.fill()
            cr.arc(ix + 2.7, iy + 2.9, 1.0, 0, 2 * math.pi)
            cr.set_source_rgba(1, 1, 1, 0.55)
            cr.fill()
            cr.restore()

            # Lash line, outer wing, lower lid and eyelid crease.
            cr.save()
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.set_line_join(cairo.LINE_JOIN_ROUND)

            def P(u, v):
                return cx + side * u, cy + v
            cr.set_source_rgb(0.055, 0.035, 0.025)
            cr.set_line_width(4.3)
            cr.move_to(*P(-15.5, 2.0))
            cr.curve_to(*P(-7.0, -15.5), *P(7.0, -16.0), *P(16.5, 0.5))
            cr.stroke()
            cr.set_line_width(2.8)
            cr.move_to(*P(15.5, 0.8))
            cr.line_to(*P(20.0, -2.8))
            cr.stroke()
            cr.set_line_width(2.0)
            cr.set_source_rgb(0.09, 0.055, 0.035)
            cr.move_to(*P(16.0, 0.9))
            cr.curve_to(*P(8.5, 12.5), *P(-8.5, 13.5), *P(-15.5, 2.0))
            cr.stroke()
            cr.set_line_width(1.2)
            cr.set_source_rgba(0.55, 0.30, 0.16, 0.45)
            cr.move_to(*P(-8.0, -17.2))
            cr.curve_to(*P(-3.0, -19.4), *P(3.0, -19.4), *P(8.0, -17.6))
            cr.stroke()
            cr.restore()

    def _paint_frame(self, cr, pix, width, height):
        if pix is None:
            return
        scale = min(width / pix.get_width(), height / pix.get_height())
        pw, ph = pix.get_width() * scale, pix.get_height() * scale
        cr.save()
        cr.translate((width - pw) / 2.0, (height - ph) / 2.0)
        cr.scale(scale, scale)
        Gdk.cairo_set_source_pixbuf(cr, pix, 0, 0)
        cr.rectangle(0, 0, pix.get_width(), pix.get_height())
        cr.fill()
        cr.restore()

    def _draw(self, area, cr, width, height):
        cr.save()
        if self._squash_started:
            t = min(1.0, (time.monotonic() - self._squash_started) / self.SQUASH_SECONDS)
            sx, sy = self._squash_scale(t)
            cr.translate(width / 2.0, height * 0.78)
            cr.scale(sx, sy)
            cr.translate(-width / 2.0, -height * 0.78)

        if self._override is not None or self._state != "idle":
            frame = self._override or self.STATE_FACES.get(self._state, self.IDLE_FACE)
            self._paint_frame(cr, self._pixbuf(frame) or self._pixbuf(self.IDLE_FACE),
                              width, height)
            cr.restore()
            return

        # Idle: draw the blank-eyed face, then live eyes and a small head lean.
        base = self._pixbuf(self.IDLE_BASE)
        if base is None:
            self._paint_frame(cr, self._pixbuf(self.IDLE_FACE), width, height)
            cr.restore()
            return
        scale = min(width, height) / self.FRAME
        cr.translate((width - self.FRAME * scale) / 2.0,
                     (height - self.FRAME * scale) / 2.0)
        cr.scale(scale, scale)
        gx, gy = self._gaze_x, self._gaze_y
        hx, hy = self._head_x, self._head_y
        bob = math.sin(self._phase * 1.9) * 1.2
        sway = math.sin(self._phase * 0.85) * 0.016
        # Leave a little room around the art so the whole head can swing far
        # toward the cursor without clipping at the widget edge.
        cr.translate(128.0, 128.0)
        cr.scale(0.95, 0.95)
        cr.translate(-128.0, -128.0)
        cr.save()
        cr.translate(128.0, 136.0)
        cr.rotate(hx * 0.16 + sway)
        cr.translate(-128.0, -136.0)
        cr.translate(hx * 18.0, hy * 10.0 + bob - abs(hx) * 5.0)
        Gdk.cairo_set_source_pixbuf(cr, base, 0, 0)
        cr.rectangle(0, 0, int(self.FRAME), int(self.FRAME))
        cr.fill()
        self._draw_eyes(cr, gx, gy)
        cr.restore()
        cr.restore()

    @staticmethod
    def _squash_scale(t):
        keys = ((0.0, 1.0, 1.0), (0.18, 1.10, 0.86), (0.45, 0.95, 1.08),
                (0.72, 1.03, 0.97), (1.0, 1.0, 1.0))
        for (t0, x0, y0), (t1, x1, y1) in zip(keys, keys[1:]):
            if t <= t1:
                u = (t - t0) / (t1 - t0)
                u = u * u * (3.0 - 2.0 * u)
                return x0 + (x1 - x0) * u, y0 + (y1 - y0) * u
        return 1.0, 1.0

    # ------------------------------------------------------ reaction faces --

    def _clear_override(self):
        if self._override_source:
            try:
                GLib.source_remove(self._override_source)
            except Exception:
                pass
            self._override_source = 0
        self._override = None

    def _flash(self, frame, seconds, then=None):
        self._clear_override()
        self._override = frame
        self.queue_draw()

        def finish():
            self._override_source = 0
            if then is not None:
                then()
            else:
                self._override = None
                self.queue_draw()
            return False

        self._override_source = GLib.timeout_add(max(1, int(seconds * 1000)), finish)

    def _schedule_blink(self):
        if self._blink_source:
            try:
                GLib.source_remove(self._blink_source)
            except Exception:
                pass
        self._blink_source = GLib.timeout_add(random.randint(2800, 5200), self._blink)

    def _blink(self):
        self._blink_source = 0
        if (self._state == "idle" and self._override is None
                and self.get_mapped() and self.get_realized()):
            self._flash("brij-react-0.png", 0.16)
        self._schedule_blink()
        return False

    def boop(self):
        self._start_squash()
        now = time.monotonic()
        self._boop_count = self._boop_count + 1 if now - self._boop_at < 1.6 else 1
        self._boop_at = now
        if self._boop_count >= 4:
            self._boop_count = 0
            self._flash("brij-react-6.png", 1.1)
        else:
            payoff = self.PAYOFFS[(self._boop_count - 1) % len(self.PAYOFFS)]
            self._flash("brij-react-0.png", 0.12, lambda: self._flash(payoff, 0.46))

    def _start_squash(self):
        self._squash_started = time.monotonic()
        if not self._squash_source:
            self._squash_source = GLib.timeout_add(16, self._tick_squash)

    def _tick_squash(self):
        if self._squash_started and (time.monotonic() - self._squash_started) >= self.SQUASH_SECONDS:
            self._squash_started = 0.0
            self._squash_source = 0
            self.queue_draw()
            return False
        self.queue_draw()
        return True

class QiroIcon(Gtk.ApplicationWindow):
    def __init__(self, app: Gtk.Application, cli_state: dict):
        super().__init__(application=app)
        self.cli_state = cli_state
        self.state = "idle"  # idle, recording, working, done, error
        self.visible = False
        self._poll_source = 0
        self._hide_source = 0
        self._timer_started_at = 0.0
        self._timer_source = 0
        self._spinner = None
        self._icon = None
        self._pressed = False
        self._dragging = False
        self._press_x = 0.0
        self._press_y = 0.0
        self._drag_start_margin_x = 0
        self._drag_start_margin_y = 0
        # Async pipeline handles. Keeping the shell wrappers off GTK's main loop
        # is what makes a click feel instant.
        self._start_process = None
        self._start_source = 0
        self._cancel_on_start = False
        self._stop_process = None
        self._detected_at = 0.0
        self.error_text = ""
        self.preview_session = ""
        self.preview_sequence = 0
        self.preview_stopping = False
        self.preview_enabled = False
        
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
        
        self._global_cursor_ok = False
        self._hypr_sock = None
        self._cursor_source = 0
        self._build_ui()
        self._build_preview_panel(app)
        self._setup_socket()
        self._detect_monitor()
        self._cursor_source = GLib.timeout_add(33, self._tick_cursor)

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
            min-width: 104px;
            min-height: 104px;
            background: transparent;
            border: none;
            box-shadow: none;
            padding: 0;
            margin: 0;
        }
        .wf-window, .wf-window.background {
            background: transparent;
            background-color: transparent;
            background-image: none;
            border: none;
            box-shadow: none;
            padding: 0;
        }
        .wf-button:hover, .wf-button:active { background: transparent; border: none; box-shadow: none; }
        .wf-button.wf-expanded { min-height: 104px; }
        .wf-art { min-width: 100px; min-height: 100px; }
        .wf-caption { color: #fff; font: 500 15px sans-serif; text-shadow: 0 1px 3px rgba(0,0,0,0.9); }
        .wf-idle { color: #e6e6e6; }
        .wf-done { color: #34c759; }
        .wf-error { color: #ff9500; }
        .wf-timer { color: #f4c95d; font: 700 14px monospace; text-shadow: 0 1px 4px rgba(0,0,0,0.9); margin-bottom: 4px; }
        """)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        self.add_css_class("wf-window")

        self.button = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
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
        primary.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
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

        self.art = MascotView()
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._on_mascot_motion)
        motion.connect("leave", self._on_mascot_leave)
        self.button.add_controller(motion)

        self.timer_label = Gtk.Label(label="0.0 s")
        self.timer_label.add_css_class("wf-timer")
        self.timer_label.set_visible(False)
        self.timer_label.set_halign(Gtk.Align.CENTER)

        self.root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.root.set_halign(Gtk.Align.CENTER)
        self.root.set_valign(Gtk.Align.CENTER)
        self.root.append(self.timer_label)
        self.root.append(self.button)

        self._set_icon("idle")
        self.win = self
        self.win.set_child(self.root)
        self.win.connect("close-request", self._on_close)

    def _build_preview_panel(self, app: Gtk.Application) -> None:
        self.preview_window = Gtk.ApplicationWindow(application=app)
        Gtk4LayerShell.init_for_window(self.preview_window)
        Gtk4LayerShell.set_namespace(self.preview_window, "qiro-live-preview")
        Gtk4LayerShell.set_layer(self.preview_window, Gtk4LayerShell.Layer.TOP)
        for edge in (Gtk4LayerShell.Edge.RIGHT, Gtk4LayerShell.Edge.BOTTOM):
            Gtk4LayerShell.set_anchor(self.preview_window, edge, True)
        Gtk4LayerShell.set_anchor(self.preview_window, Gtk4LayerShell.Edge.TOP, False)
        Gtk4LayerShell.set_anchor(self.preview_window, Gtk4LayerShell.Edge.LEFT, False)
        Gtk4LayerShell.set_margin(self.preview_window, Gtk4LayerShell.Edge.RIGHT, 24)
        Gtk4LayerShell.set_margin(self.preview_window, Gtk4LayerShell.Edge.BOTTOM, 72)
        Gtk4LayerShell.set_exclusive_zone(self.preview_window, 0)
        Gtk4LayerShell.set_keyboard_mode(self.preview_window, Gtk4LayerShell.KeyboardMode.NONE)
        self.preview_window.set_default_size(360, -1)
        self.preview_window.set_resizable(False)
        self.preview_window.set_decorated(False)
        self.preview_window.set_focusable(False)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(14)
        box.set_margin_bottom(14)
        box.set_margin_start(16)
        box.set_margin_end(16)
        box.add_css_class("qiro-preview-card")
        title = Gtk.Label(label="LIVE PREVIEW · PROVISIONAL")
        title.set_xalign(0)
        title.add_css_class("qiro-preview-title")
        self.preview_status_label = Gtk.Label(label="Listening · preview is being prepared")
        self.preview_status_label.set_xalign(0)
        self.preview_status_label.set_wrap(True)
        self.preview_status_label.add_css_class("qiro-preview-status")
        self.preview_text_label = Gtk.Label(label="Waiting for speech…")
        self.preview_text_label.set_xalign(0)
        self.preview_text_label.set_yalign(0)
        self.preview_text_label.set_wrap(True)
        self.preview_text_label.set_max_width_chars(48)
        self.preview_text_label.set_selectable(False)
        box.append(title)
        box.append(self.preview_status_label)
        box.append(self.preview_text_label)
        self.preview_window.set_child(box)
        css = Gtk.CssProvider()
        css.load_from_string("""
        .qiro-preview-card { background: rgba(22, 25, 31, 0.96); border: 1px solid rgba(255,255,255,0.16); border-radius: 14px; }
        .qiro-preview-title { color: #f4c95d; font: 700 11px sans-serif; letter-spacing: 0.8px; }
        .qiro-preview-status { color: #b7c0cc; font: 11px sans-serif; }
        .qiro-preview-card label { color: #f5f6f7; }
        """)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def _clear_preview(self, hide: bool = True) -> None:
        self.preview_text_label.set_text("")
        self.preview_status_label.set_text("")
        if hide:
            self.preview_window.set_visible(False)

    def _handle_preview_event(self, event: dict) -> None:
        kind = event.get("event")
        session = event.get("session_id")
        if not isinstance(session, str):
            return
        if kind == "recording_start":
            self._clear_preview()
            self.preview_session = session
            self.preview_sequence = 0
            self.preview_stopping = False
            self.preview_enabled = bool(event.get("preview_enabled"))
            if self.preview_enabled:
                self.preview_status_label.set_text("Listening · preview is provisional; final output comes after recording")
                self.preview_text_label.set_text("Waiting for speech…")
                self.preview_window.present()
            return
        if session != self.preview_session:
            return
        if kind == "preview_stop":
            self.preview_stopping = True
            self.preview_text_label.set_text("")
            self.preview_status_label.set_text("Finalizing the full recording…")
            return
        if kind == "preview_final":
            self._clear_preview()
            self.preview_session = ""
            return
        if self.preview_stopping or not self.preview_enabled:
            return
        if kind == "preview_status":
            status = event.get("status")
            if status == "processing":
                self.preview_status_label.set_text("Transcribing live audio · provisional")
            elif status == "error":
                self.preview_status_label.set_text("Preview unavailable · recording continues")
                self.preview_text_label.set_text("")
            return
        if kind == "preview_update":
            ui_started_ns = time.monotonic_ns()
            accepted, sequence = accept_preview_event(self.preview_session, self.preview_sequence, event)
            if not accepted:
                return
            self.preview_sequence = sequence
            self.preview_text_label.set_text(event["text"])
            self.preview_status_label.set_text("Live preview · provisional text · final output still pending")
            self.preview_window.present()
            log_metric(
                self.preview_session, "preview_ui_present_call_completed_at",
                sequence=sequence,
                duration_ms=(time.monotonic_ns() - ui_started_ns) / 1e6,
            )

    def _icon_widget(self, name: str) -> Gtk.Widget:
        """Return the shared mascot canvas.

        Its frames are cached pixbufs, so a state change never loads a file
        or rasterises an SVG on the GTK main loop.
        """
        return self.art

    def _set_icon(self, state: str) -> None:
        for child in list(self.button):
            self.button.remove(child)
        self.button.remove_css_class("wf-recording")
        self.button.remove_css_class("wf-working")
        self.button.remove_css_class("wf-expanded")

        art = self._icon_widget("mascot")
        art.set_state(state)
        self._icon = art
        self._spinner = None

        if state in ("recording", "working"):
            self.button.add_css_class(f"wf-{state}")
            self.button.append(art)
            self.button.add_css_class("wf-expanded")
            self.button.set_size_request(-1, SIZE)

            label = Gtk.Label(label="Listening" if state == "recording" else "Wait")
            label.set_can_target(False)
            label.add_css_class("wf-caption")
            self.button.append(label)
        else:
            self.button.set_size_request(SIZE, SIZE)
            self.button.append(art)
            if state == "idle":
                self.timer_label.set_visible(False)
                self.timer_label.set_text("0.0 s")
                self._timer_started_at = 0.0
                self.state = state
                try:
                    STATE_FILE.write_text(state)
                except OSError:
                    logging.debug("could not write widget state", exc_info=True)
                self.button.set_sensitive(True)
                return

        self.state = state
        try:
            STATE_FILE.write_text(state)
        except OSError:
            logging.debug("could not write widget state", exc_info=True)
        try:
            self.button.set_sensitive(state not in ("working",))
        except Exception:
            pass

    # ------------------------------------------------- live stopwatch -------

    @staticmethod
    def _fmt_timer(seconds: float) -> str:
        total = int(seconds * 10)
        ms = total % 10
        sec = total // 10
        mins, secs = divmod(sec, 60)
        if mins:
            return f"{mins}:{secs:02d}.{ms}"
        return f"{secs}.{ms} s"

    def _start_timer(self) -> None:
        """Begin counting the stop→insert stopwatch live on the widget."""
        self._timer_started_at = time.monotonic()
        self.timer_label.set_text("0.0 s")
        self.timer_label.set_visible(True)
        if not self._timer_source:
            self._timer_source = GLib.timeout_add(100, self._tick_timer)

    def _tick_timer(self) -> bool:
        if self._timer_started_at:
            self.timer_label.set_text(self._fmt_timer(time.monotonic() - self._timer_started_at))
            if not self.timer_label.get_visible():
                self.timer_label.set_visible(True)
        return True

    def _stop_timer(self, freeze: bool = False) -> None:
        """Stop the live counter; freeze the final elapsed time if requested."""
        if self._timer_source:
            try:
                GLib.source_remove(self._timer_source)
            except Exception:
                pass
            self._timer_source = 0
        if freeze and self._timer_started_at:
            final = time.monotonic() - self._timer_started_at
            self.timer_label.set_text(f"{self._fmt_timer(final)}  ·  done")
        self._timer_started_at = 0.0

    # ------------------------------------------------- global cursor tracking -

    def _hypr_socket_path(self):
        base = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
        candidates = []
        sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
        if sig:
            candidates.append(Path(base) / "hypr" / sig / ".socket.sock")
        try:
            candidates += sorted(Path(base, "hypr").glob("*/.socket.sock"))
        except OSError:
            pass
        for path in candidates:
            if path.exists():
                return path
        return None

    def _query_hypr_cursor(self):
        """Read the real cursor position from the Hyprland IPC socket."""
        path = self._hypr_sock
        if path is None or not path.exists():
            path = self._hypr_socket_path()
            self._hypr_sock = path
            if path is None:
                return None
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(0.15)
        try:
            sock.connect(str(path))
            sock.sendall(b"j/cursorpos")
            chunks = []
            while True:
                data = sock.recv(4096)
                if not data:
                    break
                chunks.append(data)
        except OSError:
            self._hypr_sock = None
            return None
        finally:
            sock.close()
        try:
            point = json.loads(b"".join(chunks).decode())
            return float(point["x"]), float(point["y"])
        except (ValueError, KeyError, TypeError):
            return None

    def _aim_at(self, px, py, cx, cy, width):
        dx = px - cx
        dy = py - cy
        dist = math.hypot(dx, dy)
        dead = 16.0
        if dist <= dead:
            self.art.set_gaze(0.0, 0.0)
            return
        reach = 150.0
        mag = min(1.0, (dist - dead) / reach) ** 0.85
        self.art.set_gaze(dx / dist * mag, dy / dist * mag)

    def _tick_cursor(self):
        if not self.visible:
            return True
        point = self._query_hypr_cursor()
        if point is None:
            self._global_cursor_ok = False
            return True
        self._global_cursor_ok = True
        width = self.button.get_width() or SIZE
        height = self.button.get_height() or SIZE
        cx = self.monitor_x + self.reserved_left + self.margin_x + width / 2.0
        cy = self.monitor_y + self.reserved_top + self.margin_y + height / 2.0
        self._aim_at(point[0], point[1], cx, cy, width)
        return True

    def _on_mascot_motion(self, controller, x, y) -> None:
        if self._global_cursor_ok:
            return
        width = self.button.get_width() or SIZE
        height = self.button.get_height() or SIZE
        self._aim_at(x, y, width / 2.0, height / 2.0, width)

    def _on_mascot_leave(self, controller) -> None:
        if not self._global_cursor_ok:
            self.art.set_gaze(0.0, 0.0)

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
        self.art.boop()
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
        width = EXPANDED_WIDTH if self.state == "recording" else WAIT_WIDTH if self.state == "working" else SIZE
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
        # A start or a stop is already in flight: ignore the extra press instead
        # of launching a second recorder or stopping a take that has not begun.
        if self._start_process is not None or self._stop_process is not None:
            logging.info("ignored click while the pipeline is busy")
            return
        if self.state == "idle":
            self._start_recording()
        elif self.state == "recording":
            self._stop_recording()

    def _detect_monitor(self, force: bool = True) -> None:
        """Auto-detect monitor info for current compositor."""
        # Showing the icon used to spawn two compositor queries every time; a
        # short cache keeps repeated shortcut presses responsive.
        now = time.monotonic()
        if not force and self._detected_at and (now - self._detected_at) < 2.0:
            return
        self._detected_at = now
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
        width = max(SIZE, EXPANDED_WIDTH)
        self.margin_x = max(0, self.monitor_width - self.reserved_left - self.reserved_right - width - 16)
        self.margin_y = 16
        self.positioned = True
        self._apply_margins()

    def _apply_margins(self) -> None:
        Gtk4LayerShell.set_margin(self, Gtk4LayerShell.Edge.LEFT, self.margin_x)
        Gtk4LayerShell.set_margin(self, Gtk4LayerShell.Edge.TOP, self.margin_y)

    def _show(self) -> None:
        # Re-detect monitor in case it changed
        self._detect_monitor(force=False)
        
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
            self.button.set_size_request(-1, SIZE)
        
        self.win.present()
        self.visible = True

    def _hide(self) -> None:
        self._stop_drag()
        self._stop_timer()
        self._clear_preview()
        self.preview_stopping = True
        if self._start_process is not None:
            # The recorder is still starting; cancel it once it is up so it
            # cannot be left capturing with the icon hidden.
            self._cancel_on_start = True
        elif self.state == "recording":
            # Fire and forget: blocking on the cancel kept the icon on screen
            # until the shell wrapper had exited.
            self._launch_cancel()
        self._set_icon("idle")
        self.art.reset_gaze()
        self.win.set_visible(False)
        self.visible = False

    def _launch_cancel(self) -> None:
        try:
            subprocess.Popen(
                [str(QIRO), "cancel"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=CHILD_ENV,
            )
        except OSError:
            logging.debug("could not launch qiro cancel", exc_info=True)

    def _last_error_text(self) -> str:
        try:
            return LAST_ERROR.read_text().strip()
        except OSError:
            return ""

    def _show_error(self, message: str) -> None:
        self.error_text = message
        logging.error("widget error: %s", message)
        if not self.visible:
            return
        self._set_icon("error")
        self._schedule_hide(4000)

    def _start_recording(self) -> None:
        # Repaint first, then launch the recorder in the background. Waiting for
        # the shell wrapper before showing "Listening" was the click delay.
        LAST_ERROR.unlink(missing_ok=True)
        self.preview_session = ""
        self.preview_sequence = 0
        self.preview_stopping = False
        self.preview_enabled = False
        self._clear_preview()
        self._set_icon("recording")
        try:
            self._start_process = subprocess.Popen(
                [str(QIRO), "start"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=CHILD_ENV,
            )
        except OSError as exc:
            logging.error("could not launch qiro start: %s", exc)
            self._show_error("Could not start the microphone recorder")
            return
        self._start_source = GLib.timeout_add(50, self._poll_start)

    def _poll_start(self) -> bool:
        process = self._start_process
        if process is None:
            self._start_source = 0
            return False
        rc = process.poll()
        if rc is None:
            return True
        self._start_process = None
        self._start_source = 0
        if self._cancel_on_start:
            self._cancel_on_start = False
            self._launch_cancel()
            return False
        if rc != 0:
            self._show_error(
                self._last_error_text() or "Could not start the microphone recorder"
            )
        return False

    def _stop_recording(self) -> None:
        # Start the live stopwatch the moment the user presses Stop: it counts
        # until the text is actually inserted (stop→insert latency).
        self._start_timer()
        self._set_icon("working")
        # Transcription can take over a minute. Keep it off GTK's main loop so
        # click handling, socket commands and status polling continue working.
        try:
            self._stop_process = subprocess.Popen(
                [str(QIRO), "stop"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=CHILD_ENV,
            )
        except OSError as exc:
            logging.error("could not launch qiro stop: %s", exc)
            self._show_error("Could not run the transcription step")
            return
        if not self._poll_source:
            self._poll_source = GLib.timeout_add(50, self._poll_status)

    def _poll_status(self) -> bool:
        # The stop process exits only after the text has been typed, so its exit
        # status is the result. Polling `qiro status` spawned a shell every
        # 250 ms for nothing and could report idle mid-transcription.
        process = self._stop_process
        if process is None:
            self._poll_source = 0
            return False
        rc = process.poll()
        if rc is None:
            return True
        self._stop_process = None
        self._poll_source = 0
        if rc != 0:
            self._stop_timer()
            self._show_error(self._last_error_text() or "No text was inserted")
        elif self.visible:
            self._stop_timer(freeze=True)
            self._set_icon("done")
            self._schedule_hide(1300)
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
            data = conn.recv(65536).decode().strip()
            conn.close()
        except Exception:
            return True
        if not data:
            return True
        if data.startswith("{"):
            try:
                self._handle_preview_event(json.loads(data))
            except (ValueError, TypeError):
                logging.debug("ignored malformed preview event")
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
