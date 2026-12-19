import gc
import sqlite3
import threading
import time

import numpy as np

from finder import db, extract, images


TEXT_EXTS = ("pdf", "docx", "txt")
IMAGE_EXTS = ("jpg", "jpeg", "png", "webp", "heic")


def index_contents(conn: sqlite3.Connection, batch_size: int = 20) -> int:
    """Index up to batch_size unindexed or modified text/PDF/DOCX files into FTS5."""
    sql = """
    SELECT f.path, f.modified, f.size
    FROM files f
    LEFT JOIN file_text_meta m ON m.path = f.path
    WHERE f.ext IN ('pdf', 'docx', 'txt')
      AND (m.path IS NULL OR m.modified != f.modified OR m.size != f.size)
    LIMIT ?
    """
    pending = conn.execute(sql, (batch_size,)).fetchall()
    if not pending:
        return 0

    indexed = 0
    for row in pending:
        path = row["path"]
        content = extract.get_text(path)
        conn.execute("DELETE FROM file_text WHERE path = ?", (path,))
        conn.execute("INSERT INTO file_text (path, content) VALUES (?, ?)", (path, content))
        conn.execute(
            """
            INSERT INTO file_text_meta (path, modified, size) VALUES (?, ?, ?)
            ON CONFLICT(path) DO UPDATE SET modified = excluded.modified, size = excluded.size
            """,
            (path, row["modified"], row["size"]),
        )
        indexed += 1
    conn.commit()
    return indexed


def index_images(conn: sqlite3.Connection, batch_size: int = 10) -> int:
    """Embed up to batch_size unindexed or modified images into image_vecs."""
    sql = """
    SELECT f.path, f.modified
    FROM files f
    LEFT JOIN image_vecs v ON v.path = f.path
    WHERE f.ext IN ('jpg', 'jpeg', 'png', 'webp', 'heic')
      AND (v.path IS NULL OR v.modified != f.modified)
    LIMIT ?
    """
    pending = conn.execute(sql, (batch_size,)).fetchall()
    if not pending:
        return 0

    paths = [row["path"] for row in pending]
    vecs = images.embed_images_batch(paths)
    count = 0
    for row, vec in zip(pending, vecs):
        arr = np.asarray(vec, dtype=np.float32)
        norm = np.linalg.norm(arr)
        if norm > 0:
            arr = arr / norm
        conn.execute(
            """
            INSERT INTO image_vecs (path, modified, vec) VALUES (?, ?, ?)
            ON CONFLICT(path) DO UPDATE SET modified = excluded.modified, vec = excluded.vec
            """,
            (row["path"], row["modified"], arr.tobytes()),
        )
        count += 1
    conn.commit()
    return count


class BackgroundWorker:
    """Background indexer that releases memory after idle_seconds (default 5 min)."""

    def __init__(self, db_path: str, idle_seconds: float = 300.0) -> None:
        self.db_path = db_path
        self.idle_seconds = idle_seconds
        self.last_active = time.monotonic()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def touch(self) -> None:
        """Record activity so idle timer resets."""
        self.last_active = time.monotonic()

    def check_idle(self) -> bool:
        """Release cached memory if idle_seconds have elapsed."""
        if time.monotonic() - self.last_active >= self.idle_seconds:
            gc.collect()
            return True
        return False

    def start(self) -> None:
        """Start the background indexing and idle-cleanup loop."""
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Signal the worker thread to stop."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)

    def _loop(self) -> None:
        conn = db.init_db(self.db_path)
        try:
            while not self._stop.is_set():
                did_work = index_contents(conn, batch_size=20) > 0
                if did_work:
                    self.touch()
                else:
                    self.check_idle()
                self._stop.wait(10.0)
        finally:
            conn.close()
