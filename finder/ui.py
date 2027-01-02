import base64
import ctypes
import gc
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import threading
from typing import Any, Callable

from PIL import Image
import webview

from finder import config, dnd, extract, history, icons, images, parser, scanner, search, tools, voice


class _JsApi:
    """Bridge exposed to the pywebview HTML/CSS/JS frontend."""

    def __init__(self, popup: "FinderPopup") -> None:
        self._p = popup

    def search(self, text: str) -> dict[str, Any]:
        return self._p._run_search_payload(text)

    def open_folder(self, path: str) -> dict[str, Any]:
        items = search.by_folder_path(self._p.conn, path)
        self._p.results = items
        folders = [it for it in items if it["ext"] == "folder"][:6]
        return {"items": items, "folders": folders}

    def preview_data(self, path: str) -> str:
        low = path.lower()
        if low.endswith((".lnk", ".exe", ".url", ".appref-ms")):
            return dnd.extract_icon_data(path)
        if not low.endswith((".jpg", ".jpeg", ".png", ".webp")):
            return ""
        try:
            with Image.open(path) as img:
                img.thumbnail((220, 220))
                buf = io.BytesIO()
                img.save(buf, format="PNG")
                return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
        except OSError:
            return ""

    def preview_item(self, path: str) -> dict[str, str]:
        if not path or not os.path.isfile(path):
            return {"kind": "none", "data": ""}
        low = path.lower()
        if low.endswith((".jpg", ".jpeg", ".png", ".webp", ".lnk", ".exe", ".url", ".appref-ms")):
            img_data = self.preview_data(path)
            return {"kind": "image", "data": img_data} if img_data else {"kind": "none", "data": ""}
        if low.endswith(".pdf"):
            try:
                import pymupdf

                with pymupdf.open(path) as doc:
                    if len(doc) > 0:
                        pix = doc[0].get_pixmap(matrix=pymupdf.Matrix(1.1, 1.1))
                        b64 = base64.b64encode(pix.tobytes("png")).decode("ascii")
                        return {"kind": "image", "data": "data:image/png;base64," + b64}
            except Exception:
                pass
            txt = extract.get_text(path)[:1200].strip()
            return {"kind": "text", "data": txt} if txt else {"kind": "none", "data": ""}
        if low.endswith(".docx"):
            txt = extract.get_text(path)[:1200].strip()
            return {"kind": "text", "data": txt} if txt else {"kind": "none", "data": ""}
        text_exts = (
            ".txt", ".md", ".py", ".js", ".ts", ".jsx", ".tsx", ".html", ".css",
            ".json", ".yaml", ".yml", ".csv", ".log", ".ini", ".toml", ".xml", ".ps1", ".bat",
        )
        if low.endswith(text_exts):
            try:
                txt = Path(path).read_text(encoding="utf-8", errors="ignore")[:1200].strip()
                return {"kind": "text", "data": txt} if txt else {"kind": "none", "data": ""}
            except OSError:
                return {"kind": "none", "data": ""}
        return {"kind": "none", "data": ""}

    def open_file(self, path: str) -> None:
        if path and os.path.exists(path):
            history.record_open(self._p.conn, path)
            os.startfile(path)

    def get_stats(self) -> dict[str, Any]:
        return history.get_stats(self._p.conn)

    def reveal_file(self, path: str) -> None:
        if path and os.path.exists(path):
            subprocess.Popen(["explorer", f"/select,{path}"])

    def start_drag(self, path: str) -> bool:
        return self.start_drag_multi([path])

    def start_drag_multi(self, paths: list[str]) -> bool:
        win = self._p.window
        native = getattr(win, "native", None) if win is not None else None
        if os.name == "nt" and native is not None and getattr(native, "InvokeRequired", False):
            import System

            result = [False]

            def _run() -> None:
                result[0] = dnd.start_files_drag(paths)

            native.Invoke(System.Action(_run))
            return result[0]
        return dnd.start_files_drag(paths)

    def copy_files(self, paths: list[str]) -> bool:
        return dnd.copy_files_to_clipboard(paths)

    def copy_path(self, path: str) -> bool:
        return dnd.copy_text_to_clipboard(path)

    def get_pins(self) -> list[str]:
        return list(self._p.cfg.get("pins", []))

    def toggle_pin(self, query: str) -> list[str]:
        q = query.strip()
        pins = [p for p in self._p.cfg.get("pins", []) if isinstance(p, str)]
        if q:
            if q in pins:
                pins = [p for p in pins if p != q]
            else:
                pins.append(q)
            self._p.cfg["pins"] = pins
            config.save(self._p.cfg)
        return pins

    def open_with(self, path: str) -> bool:
        return tools.open_with_dialog(path)

    def rename_file(self, path: str, new_name: str) -> str:
        clean = os.path.basename(new_name.strip())
        if not path or not clean or not os.path.exists(path):
            return ""
        dst = os.path.join(os.path.dirname(path), clean)
        if dst == path:
            return path
        try:
            os.rename(path, dst)
        except OSError:
            return ""
        ext = "folder" if os.path.isdir(dst) else Path(dst).suffix.lstrip(".").lower()
        self._p.conn.execute(
            "UPDATE files SET path = ?, name = ?, ext = ? WHERE path = ?",
            (dst, clean, ext, path),
        )
        self._p.conn.commit()
        return dst

    def delete_file(self, path: str) -> bool:
        if not tools.recycle_file(path):
            return False
        self._p.conn.execute("DELETE FROM files WHERE path = ?", (path,))
        self._p.conn.commit()
        return True

    def toggle_pause_indexing(self) -> dict[str, Any]:
        if self._p.on_toggle_pause is not None:
            return self._p.on_toggle_pause()
        return self.get_index_status()

    def get_index_status(self) -> dict[str, Any]:
        if self._p.on_status is not None:
            return self._p.on_status()
        total = self._p.conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
        return {"total_files": total, "indexed_text": 0, "indexed_images": 0, "is_indexing": False}

    def reindex_now(self) -> dict[str, Any]:
        if self._p.on_reindex is not None:
            self._p.on_reindex()
        else:
            scanner.scan(self._p.conn, self._p.cfg.get("roots", []), self._p.cfg.get("excludes", []))
        return self.get_index_status()

    def get_settings(self) -> dict[str, Any]:
        return self._p.cfg

    def suggest_paths(self, query: str) -> list[str]:
        raw = os.path.expanduser(query.strip())
        if not raw:
            home = Path.home()
            candidates = [
                home / "Pictures",
                home / "OneDrive" / "Pictures",
                home / "Documents",
                home / "Desktop",
                home / "Downloads",
                home / "Videos",
                home / "Music",
            ]
            return [str(p) for p in candidates if p.is_dir()][:8]

        if len(raw) == 2 and raw[1] == ":" and raw[0].isalpha():
            raw += os.sep

        if raw.endswith(("\\", "/")) and os.path.isdir(raw):
            parent, prefix = Path(raw), ""
        else:
            p = Path(raw)
            parent, prefix = p.parent, p.name.lower()

        if not parent.is_dir():
            return []

        exact: list[str] = []
        partial: list[str] = []
        try:
            with os.scandir(parent) as it:
                for entry in it:
                    if not entry.is_dir(follow_symlinks=False):
                        continue
                    name = entry.name
                    if name.startswith(".") or name in ("$RECYCLE.BIN", "System Volume Information"):
                        continue
                    nl = name.lower()
                    if not prefix or nl.startswith(prefix):
                        exact.append(entry.path)
                    elif prefix in nl:
                        partial.append(entry.path)
        except OSError:
            return []

        exact.sort(key=str.lower)
        partial.sort(key=str.lower)
        return (exact + partial)[:8]

    def save_settings(self, data: dict[str, Any]) -> bool:
        self._p.cfg["hotkeys"]["text"] = str(data.get("text", "")).strip() or "ctrl+alt+t"
        self._p.cfg["hotkeys"]["voice"] = str(data.get("voice", "")).strip() or "ctrl+alt+v"
        raw_roots = data.get("roots", "")
        if isinstance(raw_roots, list):
            self._p.cfg["roots"] = [str(s).strip() for s in raw_roots if str(s).strip()]
        else:
            self._p.cfg["roots"] = [s.strip() for s in str(raw_roots).split(";") if s.strip()]
        raw_excl = data.get("excludes", "")
        if isinstance(raw_excl, list):
            self._p.cfg["excludes"] = [str(s).strip() for s in raw_excl if str(s).strip()]
        else:
            self._p.cfg["excludes"] = [s.strip() for s in str(raw_excl).split(",") if s.strip()]
        config.save(self._p.cfg)
        if self._p.on_settings_saved is not None:
            self._p.on_settings_saved(self._p.cfg)
        return True

    def resize(self, height: int) -> None:
        self._p._resize(self._p._w, height)

    def resize_to(self, width: int, height: int) -> None:
        self._p._resize(max(320, int(width)), max(46, int(height)))

    def hide(self) -> None:
        self._p.hide()

    def icon_data(self) -> str:
        _, png_path = icons.ensure_icons()
        return "data:image/png;base64," + base64.b64encode(png_path.read_bytes()).decode("ascii")

    def enter_bubble(self) -> None:
        self._p.enter_bubble()

    def exit_bubble(self) -> None:
        self._p.exit_bubble()


class FinderPopup:
    """Modern pywebview Spotlight-style search popup."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        on_search: Callable[[str], list[dict[str, Any]]] | None = None,
        cfg: dict[str, Any] | None = None,
        on_settings_saved: Callable[[dict[str, Any]], None] | None = None,
        on_status: Callable[[], dict[str, Any]] | None = None,
        on_reindex: Callable[[], None] | None = None,
        on_toggle_pause: Callable[[], dict[str, Any]] | None = None,
        clipboard_history: tools.ClipboardHistory | None = None,
    ) -> None:
        self.conn = conn
        self.cfg = cfg if cfg is not None else config.load()
        self.on_search = on_search or self._default_search
        self.on_settings_saved = on_settings_saved
        self.on_status = on_status
        self.on_reindex = on_reindex
        self.on_toggle_pause = on_toggle_pause
        self.clipboard_history = clipboard_history or tools.ClipboardHistory()
        self.results: list[dict[str, Any]] = []
        self.window: webview.Window | None = None
        self._w = 700
        self._h = 46
        self._pre_bubble = (700, 46)
        self._in_bubble = False

    def dispatch(self, fn: Callable[[], None]) -> None:
        """Execute a UI callback (pywebview window methods are thread-safe)."""
        fn()

    def _screen_x(self) -> int:
        return max(0, (ctypes.windll.user32.GetSystemMetrics(0) - 700) // 2) if os.name == "nt" else 200

    def _resize(self, width: int, height: int) -> None:
        self._w = width
        self._h = height
        if self.window is None:
            return
        if os.name == "nt" and getattr(self.window, "native", None):
            try:
                hwnd = int(self.window.native.Handle.ToInt64())
                u32 = ctypes.windll.user32
                dpi = u32.GetDpiForWindow(hwnd) or 96
                pw = int(round(width * dpi / 96.0))
                ph = int(round(height * dpi / 96.0))
                # SWP_NOMOVE (0x2) | SWP_NOZORDER (0x4) | SWP_NOACTIVATE (0x10)
                u32.SetWindowPos(hwnd, 0, 0, 0, pw, ph, 0x0002 | 0x0004 | 0x0010)
                return
            except Exception:
                pass
        self.window.resize(width, height)

    def _apply_round_region(self, rounded: bool, width: int = 48, height: int = 48) -> None:
        if os.name != "nt" or self.window is None or not getattr(self.window, "native", None):
            return
        try:
            hwnd = int(self.window.native.Handle.ToInt64())
            u32 = ctypes.windll.user32
            if not rounded:
                u32.SetWindowRgn(hwnd, 0, True)
                return
            dpi = u32.GetDpiForWindow(hwnd) or 96
            pw = int(round(width * dpi / 96.0))
            ph = int(round(height * dpi / 96.0))
            rad = int(round(14 * dpi / 96.0))
            rgn = ctypes.windll.gdi32.CreateRoundRectRgn(0, 0, pw + 1, ph + 1, rad, rad)
            if rgn:
                u32.SetWindowRgn(hwnd, rgn, True)
        except Exception:
            pass

    def enter_bubble(self) -> None:
        """Shrink the popup into a 48x48 square floating icon."""
        if not self._in_bubble:
            self._pre_bubble = (self._w, self._h)
        self._in_bubble = True
        self._apply_round_region(False)
        self._resize(48, 48)

    def exit_bubble(self) -> None:
        """Restore the popup from floating icon mode to its previous size."""
        self._in_bubble = False
        self._apply_round_region(False)
        w, h = self._pre_bubble
        self._resize(w, h)

    def show(self, initial_text: str = "") -> None:
        """Show compact search bar (output box stays hidden until Enter)."""
        if self.window is not None:
            self._in_bubble = False
            self._apply_round_region(False)
            self.window.show()
            self.window.evaluate_js(f"collapseBar({json.dumps(initial_text)})")

    def hide(self) -> None:
        """Hide the popup window and trim inactive working-set RAM."""
        if self.window is not None:
            self.window.hide()
        self._trim_working_set()

    def _trim_working_set(self) -> None:
        gc.collect()
        if os.name == "nt":
            try:
                k32 = ctypes.windll.kernel32
                k32.SetProcessWorkingSetSize.argtypes = [
                    ctypes.c_void_p,
                    ctypes.c_size_t,
                    ctypes.c_size_t,
                ]
                k32.SetProcessWorkingSetSize(k32.GetCurrentProcess(), ctypes.c_size_t(-1), ctypes.c_size_t(-1))
            except Exception:
                pass

    def start_voice_search(self) -> None:
        """Show Listening state, transcribe voice in background, and run query."""
        self.show("Listening...")

        def _worker() -> None:
            text = voice.record_and_transcribe()
            if self.window is not None:
                self.window.evaluate_js(f"qEl.value = {json.dumps(text)}")
            if text:
                payload = self._run_search_payload(text)
                if self.window is not None:
                    self.window.evaluate_js(f"renderResults({json.dumps(payload)})")

        threading.Thread(target=_worker, daemon=True).start()

    def _default_search(self, text: str) -> list[dict[str, Any]]:
        low = text.strip().lower()
        if low == "/scan":
            count = scanner.scan(self.conn, self.cfg["roots"], self.cfg["excludes"])
            return [{"path": "", "name": f"Reindexed {count} files & apps", "ext": "info", "size": 0, "modified": 0}]
        if low == "/clip" or low.startswith("/clip "):
            filt = low[5:].strip()
            self.clipboard_history.poll_once()
            out: list[dict[str, Any]] = []
            for it in self.clipboard_history.items:
                if filt and filt not in it["text"].lower():
                    continue
                preview = it["text"].replace("\r", " ").replace("\n", " ")[:90]
                out.append({"path": it["text"], "name": preview, "ext": "clip", "size": len(it["text"]), "modified": it["time"], "snippet": "Clipboard • Click or Enter to copy"})
            return out
        calc_res = tools.eval_calc(text)
        if calc_res is not None:
            return [{"path": calc_res, "name": f"= {calc_res}", "ext": "calc", "size": 0, "modified": 0, "snippet": "Calculator • Click or Enter to copy"}]
        conv_res = tools.eval_convert(text)
        if conv_res is not None:
            return [{"path": conv_res, "name": f"= {conv_res}", "ext": "calc", "size": 0, "modified": 0, "snippet": "Unit Converter • Click or Enter to copy"}]
        q = parser.parse(text)
        if q.mode == "content":
            return search.by_content(self.conn, q.name)
        if q.mode == "image":
            return search.by_image(self.conn, images.embed_text(q.name))
        if q.mode == "recent":
            return history.by_recent(self.conn, exts=q.exts, name_filter=q.name)
        if q.mode == "stat":
            return [{"path": "", "name": "__STAT__", "ext": "stat", "size": 0, "modified": 0}]
        return search.by_name(self.conn, q.name, exts=q.exts, since=q.since, folder=q.folder, until=q.until)

    def _run_search_payload(self, text: str) -> dict[str, Any]:
        items = self.on_search(text)
        for it in items:
            if it["ext"] in ("lnk", "exe", "url", "appref-ms"):
                it["icon"] = dnd.extract_icon_data(it["path"])
        self.results = items
        folders = [it for it in items if it["ext"] == "folder"][:6]
        return {"items": items, "folders": folders}

    def run_query(self, text: str) -> None:
        """Execute search and update results (also callable in tests)."""
        payload = self._run_search_payload(text)
        if self.window is not None:
            self.window.evaluate_js(f"renderResults({json.dumps(payload)})")

    def open_folder_contents(self, folder_path: str) -> None:
        """Load files inside folder_path into results."""
        self.results = search.by_folder_path(self.conn, folder_path)

    def open_settings_view(self) -> None:
        """Open the modern HTML/CSS settings view."""
        if self.window is not None:
            self.window.show()
            self.window.evaluate_js("openSettingsView()")

    def run(self, start_hidden: bool = False) -> None:
        """Create and start the pywebview window loop."""
        if os.name == "nt":
            try:
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SAIZUMIN.Finder.App")
            except Exception:
                pass
        ico_path, _ = icons.ensure_icons()
        html_path = Path(__file__).with_name("ui.html")
        self.window = webview.create_window(
            "Finder", html=html_path.read_text(encoding="utf-8"), js_api=_JsApi(self),
            width=700, height=46, min_size=(48, 48), x=self._screen_x(), y=90,
            frameless=True, easy_drag=False, on_top=True, background_color="#0b0c10", hidden=True,
        )

        def _on_start() -> None:
            if os.name == "nt" and self.window is not None and getattr(self.window, "native", None):
                try:
                    import System.Drawing

                    self.window.native.Icon = System.Drawing.Icon(str(ico_path))
                    hwnd = int(self.window.native.Handle.ToInt64())
                    u32 = ctypes.windll.user32
                    h_sm = u32.LoadImageW(0, str(ico_path), 1, 16, 16, 0x0010)
                    h_lg = u32.LoadImageW(0, str(ico_path), 1, 32, 32, 0x0010)
                    if h_sm:
                        u32.SendMessageW(hwnd, 0x0080, 0, h_sm)
                    if h_lg:
                        u32.SendMessageW(hwnd, 0x0080, 1, h_lg)
                except Exception:
                    pass
            if not start_hidden:
                self.show()
            else:
                self._trim_working_set()

        webview.start(_on_start, icon=str(ico_path))

    def quit(self) -> None:
        """Close the pywebview window."""
        if self.window is not None:
            self.window.destroy()
