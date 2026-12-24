"""Windows floating microphone widget and live preview panel (Tk).

Tk is used because it ships with the standard Windows Python build, needs no
extra runtime, and PyInstaller bundles it. The window is frameless, topmost,
transparent where Windows supports it, and marked WS_EX_NOACTIVATE so clicking
it never steals focus from the window that will receive the dictated text.

shortcut: the mic icon is drawn on a Tk canvas instead of rasterising the SVG
assets; swap in PNG assets if exact pixel parity with the GTK widget is needed.
"""
from __future__ import annotations

import ctypes
import json
import logging
import queue
import sys
import time
from pathlib import Path

from qiro.state import DictationState

log = logging.getLogger("qiro.widget")

TRANSPARENT = "#010203"
DRAG_THRESHOLD = 4
HIDE_AFTER_DONE_MS = 1300
ERROR_VISIBLE_MS = 4000


def clamp_to_screen(x: float, y: float, width: int, height: int, bounds: tuple[int, int, int, int]) -> tuple[int, int]:
    left, top, right, bottom = bounds
    max_x = max(left, right - width)
    max_y = max(top, bottom - height)
    return int(round(min(max(x, left), max_x))), int(round(min(max(y, top), max_y)))


def enable_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def ui_scale() -> float:
    if sys.platform != "win32":
        return 1.0
    try:
        dpi = int(ctypes.windll.user32.GetDpiForSystem())
        if dpi > 0:
            return max(1.0, min(3.0, dpi / 96.0))
    except Exception:
        pass
    return 1.0


def _root_hwnd(window) -> int:
    user32 = ctypes.windll.user32
    try:
        hwnd = int(user32.GetAncestor(window.winfo_id(), 2))
        if hwnd:
            return hwnd
    except Exception:
        pass
    return int(window.winfo_id())


def _apply_noactivate(window) -> None:
    if sys.platform != "win32":
        return
    try:
        user32 = ctypes.windll.user32
        hwnd = _root_hwnd(window)
        GWL_EXSTYLE = -20
        WS_EX_NOACTIVATE = 0x08000000
        WS_EX_TOOLWINDOW = 0x00000080
        getter = getattr(user32, "GetWindowLongPtrW", None) or user32.GetWindowLongW
        setter = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
        style = int(getter(hwnd, GWL_EXSTYLE))
        setter(hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
    except Exception:
        log.debug("could not set no-activate window styles", exc_info=True)


def _show_noactivate(window) -> None:
    if sys.platform != "win32":
        window.deiconify()
        return
    try:
        user32 = ctypes.windll.user32
        hwnd = _root_hwnd(window)
        SW_SHOWNOACTIVATE = 4
        HWND_TOPMOST = -1
        SWP_NOSIZE = 0x0001
        SWP_NOMOVE = 0x0002
        SWP_NOACTIVATE = 0x0010
        user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
        user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE)
    except Exception:
        window.deiconify()


def work_area(tk_root) -> tuple[int, int, int, int]:
    """Primary monitor work area (excludes the taskbar) in physical pixels."""
    if sys.platform == "win32":
        try:
            class RECT(ctypes.Structure):
                _fields_ = [
                    ("left", ctypes.c_int32),
                    ("top", ctypes.c_int32),
                    ("right", ctypes.c_int32),
                    ("bottom", ctypes.c_int32),
                ]

            rect = RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
                if rect.right > rect.left and rect.bottom > rect.top:
                    return int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)
        except Exception:
            pass
    return 0, 0, tk_root.winfo_screenwidth(), tk_root.winfo_screenheight()


def virtual_bounds(tk_root) -> tuple[int, int, int, int]:
    if sys.platform == "win32":
        try:
            user32 = ctypes.windll.user32
            left = int(user32.GetSystemMetrics(76))
            top = int(user32.GetSystemMetrics(77))
            width = int(user32.GetSystemMetrics(78))
            height = int(user32.GetSystemMetrics(79))
            if width > 0 and height > 0:
                return left, top, left + width, top + height
        except Exception:
            pass
    return work_area(tk_root)


def run_setup_dialog() -> bool:
    """First-run prompt for the Gemini API key; returns True when one was saved."""
    import tkinter as tk

    from qiro import config as config_mod

    saved = {"ok": False}
    root = tk.Tk()
    root.title("Qiro setup")
    root.attributes("-topmost", True)
    root.resizable(False, False)
    frame = tk.Frame(root, padx=18, pady=14)
    frame.pack(fill="both", expand=True)
    tk.Label(
        frame,
        text="Qiro needs a Gemini API key",
        font=("Segoe UI", 12, "bold"),
    ).pack(anchor="w")
    tk.Label(
        frame,
        text=(
            "Create a free key at https://aistudio.google.com/apikey\n"
            "then paste it below and click Save."
        ),
        justify="left",
    ).pack(anchor="w", pady=(4, 10))
    key_var = tk.StringVar()
    entry = tk.Entry(frame, textvariable=key_var, width=48, show="*")
    entry.pack(fill="x")
    entry.focus_set()
    message = tk.Label(frame, text="", fg="#b00020")
    message.pack(anchor="w", pady=(4, 8))

    def save() -> None:
        key = key_var.get().strip()
        if not key:
            message.configure(text="Paste your key first.")
            return
        try:
            config_mod.save_key("GEMINI_API_KEY", key)
        except OSError as exc:
            message.configure(text=f"Could not save the key: {exc}")
            return
        saved["ok"] = True
        root.destroy()

    buttons = tk.Frame(frame)
    buttons.pack(anchor="e")
    tk.Button(buttons, text="Quit", command=root.destroy).pack(side="right")
    tk.Button(buttons, text="Save", command=save).pack(side="right", padx=(0, 8))
    root.bind("<Return>", lambda _event: save())
    root.mainloop()
    return saved["ok"]


class QiroWidget:
    def __init__(self, cfg, controller, state_dir, hotkeys, server, preview_module=None):
        import tkinter as tk

        self.tk = tk
        self.cfg = cfg
        self.controller = controller
        self.state_dir = Path(state_dir)
        self.hotkeys = hotkeys
        self.server = server
        self.preview = preview_module
        self.scale = ui_scale()
        self.size = int(round(104 * self.scale))
        self.expanded_width = int(round(168 * self.scale))
        self.panel_width = int(round(360 * self.scale))
        self.queue: "queue.Queue[tuple[str, object]]" = queue.Queue()
        self.state = "idle"
        self.visible = False
        self.position = [0, 0]
        self.preview_session = ""
        self.preview_sequence = 0
        self.preview_stopping = False
        self.preview_enabled = False
        self._preview_visible = False
        self._preview_status = ""
        self._preview_text = ""
        self._pressed = False
        self._dragging = False
        self._press_x = 0
        self._press_y = 0
        self._drag_start = (0, 0)
        self._timer_started_at = 0.0
        self._timer_frozen = ""
        self._timer_text = ""
        self._timer_item = None
        self._hide_job = None
        self._poll_job = None
        self._quitting = False
        self._avatar_poses = {}
        self._avatar_item = None
        self._avatar_direction = (2, 2)

        self.root = tk.Tk()
        self.root.withdraw()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.configure(bg=TRANSPARENT)
        try:
            self.root.wm_attributes("-transparentcolor", TRANSPARENT)
        except Exception:
            pass
        self.canvas = tk.Canvas(
            self.root,
            width=self.size,
            height=self.size,
            bg=TRANSPARENT,
            highlightthickness=0,
            bd=0,
        )
        self.canvas.pack()
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<ButtonPress-3>", self._on_right_click)
        self.canvas.configure(cursor="hand2")
        self._load_avatar_poses()
        self.root.protocol("WM_DELETE_WINDOW", lambda: None)
        self.root.update_idletasks()
        _apply_noactivate(self.root)

        self.preview_window = tk.Toplevel(self.root)
        self.preview_window.withdraw()
        self.preview_window.overrideredirect(True)
        self.preview_window.attributes("-topmost", True)
        self.preview_window.configure(bg=TRANSPARENT)
        try:
            self.preview_window.wm_attributes("-transparentcolor", TRANSPARENT)
        except Exception:
            pass
        self.preview_canvas = tk.Canvas(
            self.preview_window,
            width=self.panel_width,
            height=int(90 * self.scale),
            bg=TRANSPARENT,
            highlightthickness=0,
            bd=0,
        )
        self.preview_canvas.pack()
        self.preview_window.update_idletasks()
        _apply_noactivate(self.preview_window)

        self._default_position()
        self._set_icon("idle")
        self._poll_job = self.root.after(50, self._poll)

    # ----------------------------------------------------------- geometry ---

    def _default_position(self) -> None:
        left, top, right, bottom = work_area(self.root)
        x = right - self.expanded_width - int(16 * self.scale)
        y = top + int(16 * self.scale)
        self.position = list(
            clamp_to_screen(x, y, self.expanded_width, self.size, virtual_bounds(self.root))
        )

    def _place(self, width: int | None = None, height: int | None = None) -> None:
        width = width or self.canvas_width
        height = height or self.canvas_height
        self.position = list(
            clamp_to_screen(self.position[0], self.position[1], width, height, virtual_bounds(self.root))
        )
        self.root.geometry(f"{width}x{height}+{self.position[0]}+{self.position[1]}")

    def _save_position(self) -> None:
        try:
            self.state_dir.mkdir(parents=True, exist_ok=True)
            (self.state_dir / "widget.json").write_text(
                json.dumps({"x": self.position[0], "y": self.position[1]}), encoding="utf-8"
            )
        except OSError:
            pass

    # ------------------------------------------------------------ drawing ---

    def _load_avatar_poses(self) -> None:
        """Load the pre-rendered avatar angles without a runtime image library."""
        base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[3])) / "assets" / "widget" / "poses"
        try:
            self._avatar_poses = {
                (row, col): self.tk.PhotoImage(file=str(base / f"pose-{row}-{col}.png"))
                for row in range(5)
                for col in range(5)
            }
        except Exception:
            log.warning("could not load avatar cursor poses", exc_info=True)
            self._avatar_poses = {}

    def _update_avatar_pose(self) -> None:
        if not self.visible or not self._avatar_poses or self.state not in ("idle", "done", "error"):
            return
        try:
            if sys.platform == "win32":
                class POINT(ctypes.Structure):
                    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

                point = POINT()
                if not ctypes.windll.user32.GetCursorPos(ctypes.byref(point)):
                    return
                pointer_x, pointer_y = point.x, point.y
            else:
                pointer_x, pointer_y = self.root.winfo_pointerx(), self.root.winfo_pointery()
            center_x = self.position[0] + self.size / 2
            center_y = self.position[1] + self.size / 2
            # A compact dead zone keeps the face calm when the pointer is nearby.
            dx = max(-1.0, min(1.0, (pointer_x - center_x) / (self.size * 1.25)))
            dy = max(-1.0, min(1.0, (pointer_y - center_y) / (self.size * 1.25)))
            col = max(0, min(4, round(2 + dx * 2)))
            row = max(0, min(4, round(2 + dy * 2)))
            direction = (row, col)
            if direction == self._avatar_direction:
                return
            self._avatar_direction = direction
            if self._avatar_item is not None:
                self.canvas.itemconfigure(self._avatar_item, image=self._avatar_poses[direction])
        except Exception:
            log.debug("could not update avatar cursor pose", exc_info=True)

    def _draw_icon(self, state: str) -> None:
        tk = self.tk
        s = self.scale
        expanded = state in ("recording", "working")
        width = self.expanded_width if expanded else self.size
        height = self.size
        self.canvas_width = width
        self.canvas_height = height
        self.canvas.configure(width=width, height=height)
        self.canvas.delete("all")
        self._timer_item = None
        self._avatar_item = None

        if state in ("idle", "done", "error") and self._avatar_poses:
            self._avatar_item = self.canvas.create_image(
                width // 2, height // 2, image=self._avatar_poses[self._avatar_direction]
            )
            self._place(width, height)
            return

        cx = int(self.size * 0.5) if expanded else int(width * 0.5)
        cy = int(height * 0.55) if self._timer_text else int(height * 0.5)
        radius = int(self.size * 0.42)
        if state == "done":
            outer, inner = "#34c759", "#1f9e45"
        elif state == "error":
            outer, inner = "#ff9500", "#c86a00"
        elif state == "recording":
            outer, inner = "#f0282e", "#e62429"
        elif state == "working":
            outer, inner = "#c8161d", "#8a0b10"
        else:
            outer, inner = "#8a0b10", "#c8161d"
        self.canvas.create_oval(cx - radius, cy - radius, cx + radius, cy + radius, fill=outer, outline="")
        self.canvas.create_oval(
            cx - radius + int(5 * s), cy - radius + int(5 * s),
            cx + radius - int(5 * s), cy + radius - int(5 * s),
            fill=inner, outline="",
        )
        if state == "done":
            self.canvas.create_line(
                cx - int(12 * s), cy, cx - int(3 * s), cy + int(10 * s),
                cx + int(14 * s), cy - int(12 * s), fill="#ffffff", width=max(3, int(4 * s)),
                capstyle="round", joinstyle="round",
            )
        elif state == "error":
            self.canvas.create_text(cx, cy, text="!", fill="#ffffff", font=("Segoe UI", max(12, int(22 * s)), "bold"))
        else:
            # Microphone glyph: capsule, cradle arc, stand.
            cap_w = int(11 * s)
            cap_top = cy - int(20 * s)
            cap_bottom = cy + int(5 * s)
            self.canvas.create_oval(
                cx - cap_w, cap_top, cx + cap_w, cap_top + cap_w * 2,
                fill="#ffffff", outline="",
            )
            self.canvas.create_rectangle(
                cx - cap_w, cap_top + cap_w, cx + cap_w, cap_bottom,
                fill="#ffffff", outline="",
            )
            self.canvas.create_arc(
                cx - int(17 * s), cy - int(12 * s), cx + int(17 * s), cy + int(15 * s),
                start=180, extent=180, style="arc", outline="#ffffff", width=max(2, int(3 * s)),
            )
            self.canvas.create_line(
                cx, cy + int(15 * s), cx, cy + int(23 * s), fill="#ffffff", width=max(2, int(3 * s))
            )
            self.canvas.create_line(
                cx - int(8 * s), cy + int(23 * s), cx + int(8 * s), cy + int(23 * s),
                fill="#ffffff", width=max(2, int(3 * s)),
            )
            if state == "recording":
                self.canvas.create_text(
                    self.size + int(6 * s), cy, text="Listening", anchor="w",
                    fill="#ffffff", font=("Segoe UI", max(9, int(12 * s)), "bold"),
                )
            elif state == "working":
                self.canvas.create_text(
                    self.size + int(6 * s), cy, text="Wait", anchor="w",
                    fill="#ffffff", font=("Segoe UI", max(9, int(12 * s)), "bold"),
                )
        if self._timer_text:
            self._timer_item = self.canvas.create_text(
                cx, int(14 * s), text=self._timer_text, fill="#f4c95d",
                font=("Consolas", max(8, int(10 * s)), "bold"),
            )
        self._place(width, height)

    def _set_icon(self, state: str) -> None:
        self.state = state
        self._draw_icon(state)

    def _start_timer(self) -> None:
        self._timer_started_at = time.monotonic()
        self._timer_frozen = ""
        self._timer_text = "0.0 s"
        if self.state in ("recording", "working"):
            self._draw_icon(self.state)

    def _stop_timer(self, freeze: bool = False) -> None:
        if freeze and self._timer_started_at:
            self._timer_frozen = self._fmt_timer(time.monotonic() - self._timer_started_at)
        self._timer_started_at = 0.0
        if not freeze:
            self._timer_text = ""
            self._timer_frozen = ""

    @staticmethod
    def _fmt_timer(seconds: float) -> str:
        total = int(seconds * 10)
        ms = total % 10
        sec = total // 10
        mins, secs = divmod(sec, 60)
        if mins:
            return f"{mins}:{secs:02d}.{ms}"
        return f"{secs}.{ms} s"

    def _update_timer(self) -> None:
        if self._timer_started_at:
            text = self._fmt_timer(time.monotonic() - self._timer_started_at)
        elif self._timer_frozen:
            text = f"{self._timer_frozen}  ·  done"
        else:
            text = ""
        if text == self._timer_text:
            return
        self._timer_text = text
        if self._timer_item is not None:
            try:
                self.canvas.itemconfigure(self._timer_item, text=text)
            except Exception:
                self._draw_icon(self.state)
        elif text and self.state in ("working", "done"):
            self._draw_icon(self.state)

    # ------------------------------------------------------------ show/hide --

    def _show(self) -> None:
        if self._hide_job is not None:
            try:
                self.root.after_cancel(self._hide_job)
            except Exception:
                pass
            self._hide_job = None
        if self.state in ("done", "error"):
            self._set_icon("idle")
        self._place()
        if self.visible:
            return
        self.root.deiconify()
        _show_noactivate(self.root)
        self.visible = True

    def _hide(self) -> None:
        if self.state == "recording":
            self.controller.cancel()
        self._clear_preview()
        self._stop_timer()
        self._set_icon("idle")
        self.root.withdraw()
        self.visible = False

    def _clear_preview(self) -> None:
        self._preview_status = ""
        self._preview_text = ""
        self._preview_visible = False
        try:
            self.preview_window.withdraw()
        except Exception:
            pass

    def _render_preview(self) -> None:
        tk = self.tk
        s = self.scale
        c = self.preview_canvas
        c.delete("all")
        pad = int(14 * s)
        width = self.panel_width
        c.create_text(pad, pad, text="QIRO LIVE PREVIEW", anchor="nw", fill="#f4c95d",
                      font=("Segoe UI", max(8, int(9 * s)), "bold"))
        c.create_text(pad, pad + int(16 * s), text=self._preview_status, anchor="nw",
                      fill="#b7c0cc", font=("Segoe UI", max(8, int(9 * s))))
        text_item = c.create_text(
            pad, pad + int(34 * s), text=self._preview_text, anchor="nw",
            fill="#f5f6f7", width=width - 2 * pad,
            font=("Segoe UI", max(9, int(10 * s))),
        )
        bbox = c.bbox(text_item)
        bottom = (bbox[3] if bbox else pad + int(34 * s)) + pad
        height = max(int(80 * s), bottom)
        c.configure(width=width, height=height)
        left, top, right, bottom_edge = work_area(self.root)
        x = right - width - int(24 * s)
        y = bottom_edge - height - int(72 * s)
        x, y = clamp_to_screen(x, y, width, height, virtual_bounds(self.root))
        self.preview_window.geometry(f"{width}x{height}+{x}+{y}")
        if not self._preview_visible:
            self._preview_visible = True
            self.preview_window.deiconify()
            _show_noactivate(self.preview_window)

    # ------------------------------------------------------- preview events --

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
                self._preview_status = "Listening · preview is provisional; final output comes after recording"
                self._preview_text = "Waiting for speech…"
                self._render_preview()
            return
        if session != self.preview_session:
            return
        if kind == "preview_stop":
            self.preview_stopping = True
            self._preview_text = ""
            self._preview_status = "Finalizing the full recording…"
            if self._preview_visible:
                self._render_preview()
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
                self._preview_status = "Transcribing live audio · provisional"
            elif status == "error":
                self._preview_status = "Preview unavailable · recording continues"
                self._preview_text = ""
            else:
                return
            if self._preview_visible:
                self._render_preview()
            return
        if kind == "preview_update":
            if self.preview is None:
                return
            accepted, sequence = self.preview.accept_preview_event(
                self.preview_session, self.preview_sequence, event
            )
            if not accepted:
                return
            self.preview_sequence = sequence
            self._preview_text = event["text"]
            self._preview_status = "Live preview · provisional text · final output still pending"
            self._render_preview()

    # ------------------------------------------------------ mouse / actions --

    def _on_press(self, event) -> None:
        if self.state == "working":
            return
        self._pressed = True
        self._dragging = False
        self._press_x = event.x_root
        self._press_y = event.y_root
        self._drag_start = (self.position[0], self.position[1])

    def _on_drag(self, event) -> None:
        if not self._pressed:
            return
        dx = event.x_root - self._press_x
        dy = event.y_root - self._press_y
        if not self._dragging and abs(dx) + abs(dy) < DRAG_THRESHOLD:
            return
        self._dragging = True
        self.position = [self._drag_start[0] + dx, self._drag_start[1] + dy]
        self._place()

    def _on_release(self, event) -> None:
        if not self._pressed:
            return
        self._pressed = False
        if self._dragging:
            self._dragging = False
            self._save_position()
            return
        self._click_action()

    def _on_right_click(self, event) -> None:
        self._hide()

    def _click_action(self) -> None:
        if self.state == "recording":
            self._stop_recording()
        elif self.state in ("idle", "done", "error"):
            self._start_recording()

    def _start_recording(self) -> None:
        self._clear_preview()
        self.preview_session = ""
        self.preview_sequence = 0
        self.preview_stopping = False
        self.preview_enabled = False
        self._stop_timer()
        self._show()
        self.controller.start()

    def _stop_recording(self) -> None:
        if self.state != "recording":
            return
        self._start_timer()
        self._set_icon("working")
        self.controller.stop()

    def _toggle(self) -> None:
        if not self.visible:
            self._show()
        elif self.state == "recording":
            self._stop_recording()
        elif self.state in ("idle", "done", "error"):
            self._start_recording()
        elif self.state == "working":
            log.info("ignored toggle while the pipeline is busy")

    # ------------------------------------------------------- controller/ipc --

    def on_controller_state(self, state: DictationState) -> None:
        self.queue.put(("state", state))

    def _handle_controller_state(self, state: DictationState) -> None:
        if state == DictationState.RECORDING:
            self._set_icon("recording")
            self._show()
        elif state in (
            DictationState.STARTING,
            DictationState.STOPPING,
            DictationState.AUDIO_READY,
            DictationState.PROCESSING,
        ):
            if self.state != "working":
                self._set_icon("working")
            if state == DictationState.PROCESSING and not self._timer_started_at and not self._timer_frozen:
                self._start_timer()
        elif state == DictationState.COMPLETED:
            self._stop_timer(freeze=True)
            self._set_icon("done")
            self._schedule_after_done()
        elif state == DictationState.ERROR:
            self._stop_timer()
            self._show()
            self._set_icon("error")
            self._schedule_after_error()
        elif state == DictationState.CANCELLED and self.state != "idle":
            self._clear_preview()
            self._stop_timer()
            self._set_icon("idle")

    def _schedule_after_done(self) -> None:
        if self._hide_job is not None:
            try:
                self.root.after_cancel(self._hide_job)
            except Exception:
                pass
        self._hide_job = self.root.after(HIDE_AFTER_DONE_MS, self._after_done)

    def _after_done(self) -> None:
        self._hide_job = None
        self._timer_frozen = ""
        self._timer_text = ""
        self._set_icon("idle")

    def _schedule_after_error(self) -> None:
        if self._hide_job is not None:
            try:
                self.root.after_cancel(self._hide_job)
            except Exception:
                pass
        self._hide_job = self.root.after(ERROR_VISIBLE_MS, self._after_done)

    def handle_command(self, command: str) -> str | None:
        """Called from the IPC thread; reply immediately for status only."""
        cmd = command.strip().lower()
        if cmd == "status":
            return self.controller.status_text()
        self.queue.put(("command", cmd))
        return None

    def handle_hotkey(self, name: str) -> None:
        self.queue.put(("hotkey", name))

    def _handle_command_ui(self, cmd: str) -> None:
        if cmd == "show":
            self._show()
        elif cmd == "hide":
            self._hide()
        elif cmd == "toggle":
            self._toggle()
        elif cmd == "start":
            self._show()
            if self.state not in ("recording", "working"):
                self._start_recording()
        elif cmd == "stop":
            self._stop_recording()
        elif cmd == "cancel":
            self._hide()
        elif cmd == "quit":
            self.quit()
        else:
            log.warning("unknown widget command: %s", cmd)

    def _poll(self) -> None:
        if self._quitting:
            return
        try:
            while True:
                kind, payload = self.queue.get_nowait()
                if kind == "state":
                    self._handle_controller_state(payload)  # type: ignore[arg-type]
                elif kind == "preview":
                    self._handle_preview_event(payload)  # type: ignore[arg-type]
                elif kind == "command":
                    self._handle_command_ui(str(payload))
                elif kind == "hotkey":
                    name = str(payload)
                    if name == "cancel":
                        self._hide()
                    else:
                        self._toggle()
        except queue.Empty:
            pass
        except Exception:
            log.exception("widget queue handling failed")
        self._update_timer()
        self._update_avatar_pose()
        if not self._quitting:
            self._poll_job = self.root.after(50, self._poll)

    def quit(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        try:
            self.controller.cancel()
        except Exception:
            pass
        try:
            self.hotkeys.stop()
        except Exception:
            pass
        try:
            self.server.stop()
        except Exception:
            pass
        if self._poll_job is not None:
            try:
                self.root.after_cancel(self._poll_job)
            except Exception:
                pass
        try:
            self.root.destroy()
        except Exception:
            pass

    def run(self) -> None:
        try:
            self.root.mainloop()
        finally:
            self._quitting = True
