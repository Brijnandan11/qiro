"""Windows global hotkeys through RegisterHotKey.

Qiro's interaction model is press-to-start / press-again-to-stop (not
hold-to-talk), so RegisterHotKey matches the existing behavior. Hotkey
registration failures (another app owns the combination) are reported, not
silently ignored.
"""
from __future__ import annotations

import ctypes
import os
import threading
from typing import Callable

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012

_MODIFIERS = {
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "alt": MOD_ALT,
    "shift": MOD_SHIFT,
    "win": MOD_WIN,
    "super": MOD_WIN,
}

_NAMED_KEYS = {
    "space": 0x20,
    "enter": 0x0D,
    "return": 0x0D,
    "tab": 0x09,
    "escape": 0x1B,
    "esc": 0x1B,
    "backspace": 0x08,
    "delete": 0x2E,
    "del": 0x2E,
    "insert": 0x2D,
    "ins": 0x2D,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "page_up": 0x21,
    "pagedown": 0x22,
    "page_down": 0x22,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "pause": 0x13,
    "printscreen": 0x2C,
    "prtsc": 0x2C,
}


def parse_hotkey(spec: str) -> tuple[int, int]:
    """Parse ``ctrl+alt+space`` into (modifier mask, virtual-key code)."""
    if not spec or not spec.strip():
        raise ValueError("hotkey is empty")
    parts = [part.strip().lower() for part in spec.split("+")]
    if any(not part for part in parts):
        raise ValueError(f"invalid hotkey '{spec}'")
    mods = 0
    key = ""
    for part in parts:
        if part in _MODIFIERS:
            mods |= _MODIFIERS[part]
        else:
            if key:
                raise ValueError(f"invalid hotkey '{spec}': more than one key")
            key = part
    if not key:
        raise ValueError(f"invalid hotkey '{spec}': missing key")
    if len(key) == 1 and key.isalnum():
        vk = ord(key.upper())
    elif key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        vk = 0x70 + int(key[1:]) - 1
    elif key in _NAMED_KEYS:
        vk = _NAMED_KEYS[key]
    else:
        raise ValueError(f"invalid hotkey '{spec}': unknown key '{key}'")
    return mods, vk


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", ctypes.c_void_p),
        ("message", ctypes.c_uint32),
        ("wParam", ctypes.c_size_t),
        ("lParam", ctypes.c_ssize_t),
        ("time", ctypes.c_uint32),
        ("pt_x", ctypes.c_int32),
        ("pt_y", ctypes.c_int32),
    ]


class _WinApi:
    def __init__(self):
        if os.name != "nt":
            raise RuntimeError("Windows hotkeys are only available on Windows")
        self.user32 = ctypes.windll.user32

    def RegisterHotKey(self, hwnd, ident: int, mods: int, vk: int) -> bool:
        return bool(self.user32.RegisterHotKey(None, ctypes.c_int(ident), ctypes.c_uint(mods), ctypes.c_uint(vk)))

    def UnregisterHotKey(self, hwnd, ident: int) -> bool:
        return bool(self.user32.UnregisterHotKey(None, ctypes.c_int(ident)))

    def GetCurrentThreadId(self) -> int:
        return int(ctypes.windll.kernel32.GetCurrentThreadId())

    def GetMessageW(self, msg_ptr, hwnd, min_filter: int, max_filter: int) -> int:
        return int(self.user32.GetMessageW(msg_ptr, None, 0, 0))

    def PostThreadMessageW(self, thread_id: int, message: int, wparam: int, lparam: int) -> bool:
        return bool(self.user32.PostThreadMessageW(ctypes.c_uint(thread_id), ctypes.c_uint(message), ctypes.c_size_t(wparam), ctypes.c_ssize_t(lparam)))


class GlobalHotkeys:
    """Register one or more global hotkeys on a dedicated message-loop thread."""

    def __init__(self, bindings: dict[str, str], handler: Callable[[str], None], api=None):
        self.bindings = dict(bindings)
        self.handler = handler
        self._api = api
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._thread_id = 0
        self._registered: list[int] = []
        self.errors: list[str] = []
        self._names: dict[int, str] = {}

    def start(self, timeout: float = 3.0) -> list[str]:
        """Start the hotkey thread, wait for registration, return error strings."""
        if self._thread is not None and self._thread.is_alive():
            return list(self.errors)
        self._ready.clear()
        self.errors = []
        self._registered = []
        self._names = {}
        self._thread = threading.Thread(target=self._run, name="qiro-hotkeys", daemon=True)
        self._thread.start()
        self._ready.wait(timeout)
        return list(self.errors)

    def _run(self) -> None:
        api = None
        try:
            api = self._api or _WinApi()
            self._api = api
            self._thread_id = api.GetCurrentThreadId()
            ident = 1
            for name, spec in self.bindings.items():
                if not spec or not str(spec).strip():
                    continue
                try:
                    mods, vk = parse_hotkey(str(spec))
                except ValueError as exc:
                    self.errors.append(str(exc))
                    continue
                if api.RegisterHotKey(None, ident, mods | MOD_NOREPEAT, vk):
                    self._registered.append(ident)
                    self._names[ident] = name
                else:
                    self.errors.append(
                        f"global hotkey '{spec}' for {name} is already in use by another application"
                    )
                ident += 1
        except Exception as exc:
            self.errors.append(f"could not register global hotkeys: {exc}")
        finally:
            self._ready.set()

        try:
            msg = MSG()
            while True:
                result = api.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if result <= 0:
                    break
                if msg.message == WM_QUIT:
                    break
                if msg.message == WM_HOTKEY:
                    name = self._names.get(int(msg.wParam))
                    if name:
                        try:
                            self.handler(name)
                        except Exception:
                            pass
        except Exception:
            pass
        finally:
            for ident in self._registered:
                try:
                    api.UnregisterHotKey(None, ident)
                except Exception:
                    pass
            self._registered = []

    def stop(self) -> None:
        api = self._api
        thread = self._thread
        if api is not None and self._thread_id:
            try:
                api.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            except Exception:
                pass
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        self._thread = None
