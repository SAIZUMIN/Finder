import json
from pathlib import Path
from typing import Any


CONFIG_PATH = Path("config.json")
LOCAL_CONFIG_PATH = Path("config.local.json")

def _safe_exists(p: Path) -> bool:
    try:
        return p.exists()
    except OSError:
        return False


def _default_roots() -> list[str]:
    home = Path.home()
    candidates = [
        home / "Documents",
        home / "Desktop",
        home / "Downloads",
        home / "OneDrive" / "Documents",
        home / "OneDrive" / "Desktop",
        home / "OneDrive" / "Pictures",
        Path(r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs"),
        home / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs",
    ]
    return [str(p) for p in candidates if _safe_exists(p)] or [str(home / "Documents")]


DEFAULT_CONFIG: dict[str, Any] = {
    "db_path": "finder.db",
    "roots": _default_roots(),
    "excludes": [".git", "node_modules", "__pycache__", "venv", ".venv", "$RECYCLE.BIN"],
    "hotkeys": {
        "text": "ctrl+alt+t",
        "voice": "ctrl+alt+v",
    },
    "pins": [],
}


def load(path: Path | None = None) -> dict[str, Any]:
    """Load config.json merged with defaults and optional config.local.json."""
    cfg: dict[str, Any] = {
        **DEFAULT_CONFIG,
        "roots": list(DEFAULT_CONFIG["roots"]),
        "excludes": list(DEFAULT_CONFIG["excludes"]),
        "hotkeys": dict(DEFAULT_CONFIG["hotkeys"]),
        "pins": list(DEFAULT_CONFIG["pins"]),
    }
    target = path or CONFIG_PATH
    for candidate in (target, LOCAL_CONFIG_PATH if path is None else None):
        if candidate and candidate.exists():
            data = json.loads(candidate.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for key in ("db_path", "roots", "excludes", "pins"):
                    if key in data:
                        cfg[key] = data[key]
                if isinstance(data.get("hotkeys"), dict):
                    cfg["hotkeys"].update(data["hotkeys"])
    return cfg


def save(cfg: dict[str, Any], path: Path | None = None) -> None:
    """Persist configuration dictionary to config.json."""
    target = path or CONFIG_PATH
    target.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def open_settings(parent: Any, cfg: dict[str, Any]) -> Any:
    """Open a settings window to edit hotkeys, folders, and exclusions."""
    import tkinter as tk

    win = tk.Toplevel(parent)
    win.title("Finder Settings")
    win.geometry("460x260")
    fields = [
        ("Text hotkey:", tk.StringVar(value=cfg["hotkeys"]["text"])),
        ("Voice hotkey:", tk.StringVar(value=cfg["hotkeys"]["voice"])),
        ("Folders (;):", tk.StringVar(value="; ".join(cfg["roots"]))),
        ("Excludes (,):", tk.StringVar(value=", ".join(cfg["excludes"]))),
    ]
    for i, (label, var) in enumerate(fields):
        tk.Label(win, text=label).grid(row=i, column=0, sticky="w", padx=8, pady=6)
        tk.Entry(win, textvariable=var, width=44).grid(row=i, column=1, padx=8, pady=6)

    def _save() -> None:
        cfg["hotkeys"]["text"] = fields[0][1].get().strip() or "ctrl+alt+t"
        cfg["hotkeys"]["voice"] = fields[1][1].get().strip() or "ctrl+alt+v"
        cfg["roots"] = [s.strip() for s in fields[2][1].get().split(";") if s.strip()]
        cfg["excludes"] = [s.strip() for s in fields[3][1].get().split(",") if s.strip()]
        save(cfg)
        win.destroy()

    tk.Button(win, text="Save", command=_save).grid(row=4, column=1, sticky="e", padx=8, pady=12)
    return win
