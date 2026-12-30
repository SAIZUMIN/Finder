import ctypes
from ctypes import wintypes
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

_SPECIAL_VKS = {
    "space": 0x20,
    "enter": 0x0D,
    "return": 0x0D,
    "tab": 0x09,
    "esc": 0x1B,
    "escape": 0x1B,
}


def to_pynput_combo(combo: str) -> str:
    """Convert 'ctrl+alt+t' into pynput format '<ctrl>+<alt>+t'."""
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    modifiers = {"ctrl", "alt", "shift", "cmd", "win", "super"}
    formatted = [f"<{p}>" if p in modifiers else p for p in parts]
    return "+".join(formatted)


def parse_win32_combo(combo: str) -> tuple[int, int] | None:
    """Parse 'ctrl+alt+t' into (win32_modifiers, virtual_key_code)."""
    mods = MOD_NOREPEAT
    vk: int | None = None
    for raw in combo.split("+"):
        p = raw.strip().lower()
        if not p:
            continue
        if p in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif p == "alt":
            mods |= MOD_ALT
        elif p == "shift":
            mods |= MOD_SHIFT
        elif p in ("win", "cmd", "super"):
            mods |= MOD_WIN
        elif p in _SPECIAL_VKS:
            vk = _SPECIAL_VKS[p]
        elif len(p) == 1 and p.isalnum():
            vk = ord(p.upper())
        elif p.startswith("f") and p[1:].isdigit():
            n = int(p[1:])
            if 1 <= n <= 12:
                vk = 0x6F + n
    return (mods, vk) if vk is not None else None


class Win32HotKeyListener:
    """Zero-idle-CPU global hotkey listener backed by Win32 RegisterHotKey."""

    def __init__(self, bindings: dict[str, Callable[[], None]]) -> None:
        self._bindings = bindings
        self._tid: int | None = None
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()
        self._ready.wait(timeout=1.0)

    def stop(self) -> None:
        if self._tid is not None:
            ctypes.windll.user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
            self._thread.join(timeout=1.5)

    def _run(self) -> None:
        u32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32
        self._tid = int(k32.GetCurrentThreadId())

        # Ensure message queue exists before RegisterHotKey / PostThreadMessageW
        msg = wintypes.MSG()
        u32.PeekMessageW(ctypes.byref(msg), 0, 0, 0, 0)

        callbacks: dict[int, Callable[[], None]] = {}
        hk_id = 1
        for combo, cb in self._bindings.items():
            if not combo.strip():
                continue
            parsed = parse_win32_combo(combo)
            if parsed is None:
                continue
            mods, vk = parsed
            if u32.RegisterHotKey(0, hk_id, mods, vk):
                callbacks[hk_id] = cb
                hk_id += 1

        self._ready.set()
        try:
            while u32.GetMessageW(ctypes.byref(msg), 0, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    cb = callbacks.get(int(msg.wParam))
                    if cb is not None:
                        threading.Thread(target=cb, daemon=True).start()
        finally:
            for hid in callbacks:
                u32.UnregisterHotKey(0, hid)


def start_hotkeys(bindings: dict[str, Callable[[], None]]) -> object:
    """Register global hotkeys in a background listener thread and return it."""
    if os.name == "nt":
        listener = Win32HotKeyListener(bindings)
        listener.start()
        return listener

    from pynput import keyboard

    mapping = {to_pynput_combo(combo): cb for combo, cb in bindings.items() if combo.strip()}
    listener = keyboard.GlobalHotKeys(mapping)
    listener.daemon = True
    listener.start()
    return listener
