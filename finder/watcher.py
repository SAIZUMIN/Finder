import os
from pathlib import Path
import sqlite3
import threading
from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from finder.scanner import UPSERT_SQL


class DebouncedHandler(FileSystemEventHandler):
    """Batch filesystem events and flush them to SQLite after a short delay."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        excludes: list[str],
        delay: float = 0.5,
    ) -> None:
        self.conn = conn
        self.excludes = {ex.lower().strip() for ex in excludes if ex.strip()}
        self.delay = delay
        self._lock = threading.Lock()
        self._upserts: set[str] = set()
        self._deletes: set[str] = set()
        self._timer: threading.Timer | None = None

    def _skip(self, path: str) -> bool:
        parts = {p.lower() for p in Path(path).parts}
        return bool(parts & self.excludes)

    def _schedule(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
        self._timer = threading.Timer(self.delay, self.flush)
        self._timer.daemon = True
        self._timer.start()

    def on_created(self, event: FileSystemEvent) -> None:
        if not self._skip(event.src_path):
            with self._lock:
                self._deletes.discard(event.src_path)
                self._upserts.add(event.src_path)
                self._schedule()

    def on_modified(self, event: FileSystemEvent) -> None:
        if not event.is_directory and not self._skip(event.src_path):
            with self._lock:
                self._upserts.add(event.src_path)
                self._schedule()

    def on_deleted(self, event: FileSystemEvent) -> None:
        if not self._skip(event.src_path):
            with self._lock:
                self._upserts.discard(event.src_path)
                self._deletes.add(event.src_path)
                self._schedule()

    def on_moved(self, event: FileSystemEvent) -> None:
        with self._lock:
            if not self._skip(event.src_path):
                self._upserts.discard(event.src_path)
                self._deletes.add(event.src_path)
            if not self._skip(event.dest_path):
                self._deletes.discard(event.dest_path)
                self._upserts.add(event.dest_path)
            self._schedule()

    def flush(self) -> None:
        """Apply pending upserts and deletes to SQLite in one transaction."""
        with self._lock:
            upserts = list(self._upserts)
            deletes = list(self._deletes)
            self._upserts.clear()
            self._deletes.clear()
            self._timer = None

        rows: list[tuple[str, str, str, int, float]] = []
        for path in upserts:
            try:
                st = os.stat(path)
                p = Path(path)
                is_dir = os.path.isdir(path)
                ext = "folder" if is_dir else p.suffix.lstrip(".").lower()
                size = 0 if is_dir else st.st_size
                rows.append((path, p.name, ext, size, st.st_mtime))
            except OSError:
                continue

        try:
            if rows:
                self.conn.executemany(UPSERT_SQL, rows)
            if deletes:
                self.conn.executemany("DELETE FROM files WHERE path = ?", [(d,) for d in deletes])
            if rows or deletes:
                self.conn.commit()
        except sqlite3.ProgrammingError:
            return


def start_watcher(
    conn: sqlite3.Connection,
    roots: list[str],
    excludes: list[str],
    delay: float = 0.5,
    observer_cls: type[Observer] = Observer,
) -> tuple[Observer, DebouncedHandler]:
    """Start a recursive watchdog observer for all existing root folders."""
    handler = DebouncedHandler(conn, excludes, delay=delay)
    observer = observer_cls()
    for root in roots:
        if os.path.isdir(root):
            observer.schedule(handler, os.path.abspath(root), recursive=True)
    observer.daemon = True
    observer.start()
    return observer, handler
