import argparse
import ctypes
import logging
from logging.handlers import RotatingFileHandler
import os
import subprocess
import sys
import threading
import time
from typing import Any

from PIL import Image
import pystray

from finder import config, db, hotkeys, icons, scanner, search, tools, ui, watcher, worker


def _setup_logging() -> None:
    """Configure rotating file logging in finder.log for background error diagnostics."""
    root = logging.getLogger("finder")
    if root.handlers:
        return
    root.setLevel(logging.INFO)
    handler = RotatingFileHandler("finder.log", maxBytes=512 * 1024, backupCount=2, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    root.addHandler(handler)
    sys.excepthook = lambda t, v, tb: root.exception("Unhandled exception", exc_info=(t, v, tb))
    threading.excepthook = lambda args: root.exception("Thread exception", exc_info=(args.exc_type, args.exc_value, args.exc_traceback))


def _tray_image() -> Image.Image:
    """Create the 64x64 Finder magnifying-glass tray icon."""
    return icons.render_icon(64)


def _start_tray(
    cfg: dict[str, Any],
    popup: ui.FinderPopup,
    on_quit: Any,
    on_restart: Any = None,
    bg: worker.BackgroundWorker | None = None,
) -> pystray.Icon:
    """Start the system tray icon with Settings, Reindex now, Pause, Restart, and Quit."""

    def reindex() -> None:
        def _job() -> None:
            c = db.init_db(cfg["db_path"])
            try:
                scanner.scan(c, cfg["roots"], cfg["excludes"])
            finally:
                c.close()

        threading.Thread(target=_job, daemon=True).start()

    def open_settings() -> None:
        popup.dispatch(popup.open_settings_view)

    def toggle_pause() -> None:
        if bg is not None:
            bg.set_paused(not bg.paused)

    menu = pystray.Menu(
        pystray.MenuItem("Open Search", lambda: popup.dispatch(popup.show), default=True),
        pystray.MenuItem("Settings", lambda: open_settings()),
        pystray.MenuItem("Reindex now", lambda: reindex()),
        pystray.MenuItem(
            "Pause Indexing",
            lambda: toggle_pause(),
            checked=lambda _item: bool(bg and bg.paused),
        ),
        pystray.MenuItem("Restart Finder", lambda: on_restart() if on_restart else None),
        pystray.MenuItem("Quit", lambda: on_quit()),
    )
    icon = pystray.Icon("Finder", _tray_image(), "Finder", menu)
    icon.run_detached()
    return icon


def _acquire_single_instance() -> Any:
    """Ensure only one Finder UI instance runs at a time on Windows; wake existing if found."""
    if os.name != "nt":
        return True
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    handle = k32.CreateMutexW(None, False, "Local\\FinderSingleInstanceMutex")
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        k32.OpenEventW.restype = ctypes.c_void_p
        ev = k32.OpenEventW(0x0002, False, "Local\\FinderShowEvent")
        if ev:
            k32.SetEvent(ev)
            k32.CloseHandle(ev)
        return None
    return handle


def _watch_wake_event(popup: ui.FinderPopup, stop_ev: threading.Event) -> None:
    """Listen for secondary-launch wake events on Windows and show the existing popup."""
    if os.name != "nt":
        return
    k32 = ctypes.WinDLL("kernel32")
    k32.CreateEventW.restype = ctypes.c_void_p
    ev = k32.CreateEventW(None, False, False, "Local\\FinderShowEvent")
    if not ev:
        return
    try:
        while not stop_ev.is_set():
            if k32.WaitForSingleObject(ev, 500) == 0:
                popup.dispatch(popup.show)
    finally:
        k32.CloseHandle(ev)


def _run_ui(cfg: dict[str, Any], start_hidden: bool = False) -> None:
    """Launch popup UI, global hotkeys, filesystem watcher, and tray icon."""
    _setup_logging()
    mutex = _acquire_single_instance()
    if not mutex:
        print("Finder is already running.")
        return
    conn = db.init_db(cfg["db_path"])
    watch_conn = db.init_db(cfg["db_path"])
    clip = tools.ClipboardHistory()
    clip.start()
    popup = ui.FinderPopup(conn, cfg=cfg, clipboard_history=clip)
    stop_wake = threading.Event()
    threading.Thread(target=_watch_wake_event, args=(popup, stop_wake), daemon=True).start()
    bg = worker.BackgroundWorker(cfg["db_path"], idle_seconds=300.0)
    hk = cfg["hotkeys"]
    listener = hotkeys.start_hotkeys({
        hk["text"]: lambda: popup.dispatch(popup.show),
        hk["voice"]: lambda: popup.dispatch(popup.start_voice_search),
    })
    state: dict[str, Any] = {"observer": None, "listener": listener}
    reload_lock = threading.Lock()

    def _start_bg() -> None:
        with reload_lock:
            if stop_wake.is_set():
                return
            if state["observer"] is None:
                state["observer"], _ = watcher.start_watcher(watch_conn, cfg["roots"], cfg["excludes"])
            bg.start()

    bg_timer = threading.Timer(2.0, _start_bg)
    bg_timer.daemon = True
    bg_timer.start()

    def reload_runtime(new_cfg: dict[str, Any]) -> None:
        with reload_lock:
            state["listener"].stop()
            new_hk = new_cfg["hotkeys"]
            state["listener"] = hotkeys.start_hotkeys({
                new_hk["text"]: lambda: popup.dispatch(popup.show),
                new_hk["voice"]: lambda: popup.dispatch(popup.start_voice_search),
            })
            if state["observer"] is not None:
                state["observer"].stop()
                state["observer"].join(timeout=2)
            state["observer"], _ = watcher.start_watcher(
                watch_conn, new_cfg["roots"], new_cfg["excludes"],
            )

    popup.on_settings_saved = reload_runtime
    popup.on_status = lambda: bg.get_status(conn)

    def trigger_reindex() -> None:
        def _job() -> None:
            c = db.init_db(cfg["db_path"])
            try:
                scanner.scan(c, cfg["roots"], cfg["excludes"])
            finally:
                c.close()

        threading.Thread(target=_job, daemon=True).start()

    popup.on_reindex = trigger_reindex
    popup.on_toggle_pause = lambda: (bg.set_paused(not bg.paused), bg.get_status(conn))[1]

    tray: pystray.Icon | None = None

    def quit_app() -> None:
        if tray is not None:
            tray.stop()
        popup.dispatch(popup.quit)

    def restart_app() -> None:
        if os.name == "nt" and mutex:
            k32 = ctypes.WinDLL("kernel32")
            k32.CloseHandle.argtypes = [ctypes.c_void_p]
            k32.CloseHandle(mutex)
        subprocess.Popen([sys.executable, "-m", "finder.main", "ui"], cwd=os.getcwd())
        quit_app()

    tray = _start_tray(cfg, popup, quit_app, restart_app, bg=bg)
    try:
        popup.run(start_hidden=start_hidden)
    finally:
        bg_timer.cancel()
        stop_wake.set()
        clip.stop()
        bg.stop()
        if state["observer"] is not None:
            state["observer"].stop()
            state["observer"].join(timeout=2)
        state["listener"].stop()
        watch_conn.close()
        conn.close()


def _run_cli(argv: list[str]) -> int:
    """Run CLI subcommands or launch the Finder UI."""
    ap = argparse.ArgumentParser(prog="finder")
    ap.add_argument("--hidden", action="store_true", help="Start UI silently in tray")
    sub = ap.add_subparsers(dest="cmd")
    p_scan = sub.add_parser("scan", help="Index folders")
    p_scan.add_argument("roots", nargs="*")
    p_search = sub.add_parser("search", help="Search indexed files")
    p_search.add_argument("query", nargs="+")
    p_ui = sub.add_parser("ui", help="Launch popup UI, hotkeys, watcher, and tray")
    p_ui.add_argument("--hidden", action="store_true", help="Start silently in tray")

    args = ap.parse_args(argv)
    if not args.cmd:
        args.cmd = "ui"

    cfg = config.load()
    if args.cmd == "ui":
        _run_ui(cfg, start_hidden=bool(getattr(args, "hidden", False)))
        return 0

    conn = db.init_db(cfg["db_path"])
    try:
        if args.cmd == "scan":
            t0 = time.perf_counter()
            count = scanner.scan(conn, args.roots or cfg["roots"], cfg["excludes"])
            print(f"Indexed {count} files in {time.perf_counter() - t0:.2f}s")
        elif args.cmd == "search":
            t0 = time.perf_counter()
            hits = search.by_name(conn, " ".join(args.query))
            dt = (time.perf_counter() - t0) * 1000
            for hit in hits:
                print(hit["path"])
            print(f"({len(hits)} results in {dt:.1f}ms)")
    finally:
        conn.close()
    return 0


def main() -> None:
    """Entry point for Finder."""
    raise SystemExit(_run_cli(sys.argv[1:]))


if __name__ == "__main__":
    main()
