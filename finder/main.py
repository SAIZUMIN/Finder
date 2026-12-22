import argparse
import ctypes
import os
import subprocess
import sys
import threading
import time
from typing import Any

from PIL import Image, ImageDraw
import pystray

from finder import config, db, hotkeys, scanner, search, ui, watcher, worker


def _tray_image() -> Image.Image:
    """Create a minimal 64x64 tray icon image in memory."""
    img = Image.new("RGB", (64, 64), "#094771")
    draw = ImageDraw.Draw(img)
    draw.ellipse((14, 14, 42, 42), outline="#ffffff", width=5)
    draw.line((38, 38, 52, 52), fill="#ffffff", width=6)
    return img


def _start_tray(
    cfg: dict[str, Any],
    popup: ui.FinderPopup,
    on_quit: Any,
    on_restart: Any = None,
) -> pystray.Icon:
    """Start the system tray icon with Settings, Reindex now, Restart, and Quit."""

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

    menu = pystray.Menu(
        pystray.MenuItem("Open Search", lambda: popup.dispatch(popup.show), default=True),
        pystray.MenuItem("Settings", lambda: open_settings()),
        pystray.MenuItem("Reindex now", lambda: reindex()),
        pystray.MenuItem("Restart Finder", lambda: on_restart() if on_restart else None),
        pystray.MenuItem("Quit", lambda: on_quit()),
    )
    icon = pystray.Icon("Finder", _tray_image(), "Finder", menu)
    icon.run_detached()
    return icon


def _acquire_single_instance() -> Any:
    """Ensure only one Finder UI instance runs at a time on Windows."""
    if os.name != "nt":
        return True
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    handle = k32.CreateMutexW(None, False, "Local\\FinderSingleInstanceMutex")
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        return None
    return handle


def _run_ui(cfg: dict[str, Any]) -> None:
    """Launch popup UI, global hotkeys, filesystem watcher, and tray icon."""
    mutex = _acquire_single_instance()
    if not mutex:
        print("Finder is already running.")
        return
    conn = db.init_db(cfg["db_path"])
    watch_conn = db.init_db(cfg["db_path"])
    popup = ui.FinderPopup(conn, cfg=cfg)
    observer, _ = watcher.start_watcher(watch_conn, cfg["roots"], cfg["excludes"])
    bg = worker.BackgroundWorker(cfg["db_path"], idle_seconds=300.0)
    bg.start()
    hk = cfg["hotkeys"]
    listener = hotkeys.start_hotkeys({
        hk["text"]: lambda: popup.dispatch(popup.show),
        hk["voice"]: lambda: popup.dispatch(popup.start_voice_search),
    })
    state: dict[str, Any] = {"observer": observer, "listener": listener}
    reload_lock = threading.Lock()

    def reload_runtime(new_cfg: dict[str, Any]) -> None:
        with reload_lock:
            state["listener"].stop()
            new_hk = new_cfg["hotkeys"]
            state["listener"] = hotkeys.start_hotkeys({
                new_hk["text"]: lambda: popup.dispatch(popup.show),
                new_hk["voice"]: lambda: popup.dispatch(popup.start_voice_search),
            })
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

    tray = _start_tray(cfg, popup, quit_app, restart_app)
    try:
        popup.run()
    finally:
        bg.stop()
        state["observer"].stop()
        state["observer"].join(timeout=2)
        state["listener"].stop()
        watch_conn.close()
        conn.close()


def _run_cli(argv: list[str]) -> int:
    """Run CLI subcommands or launch the Finder UI."""
    ap = argparse.ArgumentParser(prog="finder")
    sub = ap.add_subparsers(dest="cmd")
    p_scan = sub.add_parser("scan", help="Index folders")
    p_scan.add_argument("roots", nargs="*")
    p_search = sub.add_parser("search", help="Search indexed files")
    p_search.add_argument("query", nargs="+")
    sub.add_parser("ui", help="Launch popup UI, hotkeys, watcher, and tray")

    args = ap.parse_args(argv)
    if not args.cmd:
        print("hello")
        return 0

    cfg = config.load()
    if args.cmd == "ui":
        _run_ui(cfg)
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
