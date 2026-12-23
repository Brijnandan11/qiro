"""Windows text insertion through SendInput (Unicode) and the clipboard.

No shell execution is used. Text is sent as keyboard input events to the
window that currently has focus; the widget never activates itself.
"""
from __future__ import annotations

import ctypes
import os
import time

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

VK_TAB = 0x09
VK_RETURN = 0x0D

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002


class TextInjectionError(Exception):
    """Sending text or clipboard data failed."""


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_uint16),
        ("wScan", ctypes.c_uint16),
        ("dwFlags", ctypes.c_uint32),
        ("time", ctypes.c_uint32),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_int32),
        ("dy", ctypes.c_int32),
        ("mouseData", ctypes.c_uint32),
        ("dwFlags", ctypes.c_uint32),
        ("time", ctypes.c_uint32),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", ctypes.c_uint32), ("u", _INPUTUNION)]


def _user32():
    if os.name != "nt":
        raise TextInjectionError("Windows text injection is only available on Windows")
    return ctypes.windll.user32


def _kernel32():
    if os.name != "nt":
        raise TextInjectionError("Windows clipboard access is only available on Windows")
    return ctypes.windll.kernel32


def key_events(text: str) -> list[tuple[int, int, int]]:
    """Return (virtual_key, scan/unicode, flags) pairs for the given text."""
    events: list[tuple[int, int, int]] = []
    for ch in text:
        if ch == "\r":
            continue
        if ch == "\n":
            events.append((VK_RETURN, 0, 0))
            events.append((VK_RETURN, 0, KEYEVENTF_KEYUP))
            continue
        if ch == "\t":
            events.append((VK_TAB, 0, 0))
            events.append((VK_TAB, 0, KEYEVENTF_KEYUP))
            continue
        units = ch.encode("utf-16-le")
        for index in range(0, len(units), 2):
            unit = int.from_bytes(units[index:index + 2], "little")
            events.append((0, unit, KEYEVENTF_UNICODE))
            events.append((0, unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
    return events


def _make_inputs(events: list[tuple[int, int, int]]):
    array_type = INPUT * len(events)
    inputs = array_type()
    for index, (vk, scan, flags) in enumerate(events):
        item = inputs[index]
        item.type = INPUT_KEYBOARD
        item.ki.wVk = vk
        item.ki.wScan = scan
        item.ki.dwFlags = flags
        item.ki.time = 0
        item.ki.dwExtraInfo = 0
    return inputs


def _default_send_input(inputs, count: int) -> int:
    user32 = _user32()
    sent = user32.SendInput(
        ctypes.c_uint(count), ctypes.byref(inputs), ctypes.c_uint(ctypes.sizeof(INPUT))
    )
    return int(sent)


def type_text(text: str, send_input=None, chunk_size: int = 64) -> bool:
    """Type Unicode text into the focused window using SendInput."""
    if not text:
        return True
    events = key_events(text)
    if not events:
        return True
    sender = send_input or _default_send_input
    for start in range(0, len(events), chunk_size):
        chunk = events[start:start + chunk_size]
        inputs = _make_inputs(chunk)
        sent = sender(inputs, len(chunk))
        if sent != len(chunk):
            raise TextInjectionError(
                f"SendInput sent {sent} of {len(chunk)} keyboard events"
            )
    # Let the target application drain its message queue for long paragraphs.
    time.sleep(0.01)
    return True


def _default_set_clipboard(text: str) -> bool:
    user32 = _user32()
    kernel32 = _kernel32()
    data = text.encode("utf-16-le") + b"\x00\x00"
    opened = False
    for _ in range(10):
        if user32.OpenClipboard(None):
            opened = True
            break
        time.sleep(0.01)
    if not opened:
        raise TextInjectionError("could not open the Windows clipboard")
    try:
        if not user32.EmptyClipboard():
            raise TextInjectionError("could not clear the Windows clipboard")
        handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, ctypes.c_size_t(len(data)))
        if not handle:
            raise TextInjectionError("could not allocate clipboard memory")
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            kernel32.GlobalFree(handle)
            raise TextInjectionError("could not lock clipboard memory")
        try:
            ctypes.memmove(pointer, data, len(data))
        finally:
            kernel32.GlobalUnlock(handle)
        if not user32.SetClipboardData(CF_UNICODETEXT, handle):
            kernel32.GlobalFree(handle)
            raise TextInjectionError("could not place text on the Windows clipboard")
        return True
    finally:
        user32.CloseClipboard()


def copy_text(text: str, set_clipboard=None) -> bool:
    """Put Unicode text on the clipboard (used for OUTPUT=clipboard/both/fallback)."""
    setter = set_clipboard or _default_set_clipboard
    return bool(setter(text))
