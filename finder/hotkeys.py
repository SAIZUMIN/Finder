from typing import Callable

from pynput import keyboard


def to_pynput_combo(combo: str) -> str:
    """Convert 'ctrl+alt+t' into pynput format '<ctrl>+<alt>+t'."""
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    modifiers = {"ctrl", "alt", "shift", "cmd", "win", "super"}
    formatted = [f"<{p}>" if p in modifiers else p for p in parts]
    return "+".join(formatted)


def start_hotkeys(bindings: dict[str, Callable[[], None]]) -> keyboard.GlobalHotKeys:
    """Register global hotkeys in a background listener thread and return it."""
    mapping = {to_pynput_combo(combo): cb for combo, cb in bindings.items() if combo.strip()}
    listener = keyboard.GlobalHotKeys(mapping)
    listener.daemon = True
    listener.start()
    return listener
