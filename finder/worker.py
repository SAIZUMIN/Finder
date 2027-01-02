import gc
import os
import sqlite3
import subprocess
import sys
import threading
import time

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
    try:
        vecs = images.embed_images_batch(paths)
        pairs = list(zip(pending, vecs))
    except Exception:
        pairs = []
        for row in pending:
            try:
                vec = images.embed_image(row["path"])
                pairs.append((row, vec))
            except Exception:
                conn.execute(
                    """
                    INSERT INTO image_vecs (path, modified, vec) VALUES (?, ?, ?)
                    ON CONFLICT(path) DO UPDATE SET modified = excluded.modified, vec = excluded.vec
                    """,
                    (row["path"], row["modified"], b""),
                )
    count = 0
    import numpy as np

    for row, vec in pairs:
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


_ORIG_INDEX_CONTENTS = index_contents
_ORIG_INDEX_IMAGES = index_images


def _has_pending_work(conn: sqlite3.Connection) -> bool:
    """Return True if any text documents or images need indexing."""
    has_text = conn.execute(
        """
        SELECT 1 FROM files f
        LEFT JOIN file_text_meta m ON m.path = f.path
        WHERE f.ext IN ('pdf', 'docx', 'txt')
          AND (m.path IS NULL OR m.modified != f.modified OR m.size != f.size)
        LIMIT 1
        """
    ).fetchone()
    if has_text is not None:
        return True
    has_img = conn.execute(
        """
        SELECT 1 FROM files f
        LEFT JOIN image_vecs v ON v.path = f.path
        WHERE f.ext IN ('jpg', 'jpeg', 'png', 'webp', 'heic')
          AND (v.path IS NULL OR v.modified != f.modified)
        LIMIT 1
        """
    ).fetchone()
    return has_img is not None


def run_subprocess_batch(db_path: str) -> tuple[int, int]:
    """Run one text + image indexing batch in a short-lived subprocess to keep main RAM low."""
    code = (
        "import sys; from finder import db, worker; "
        "c = db.init_db(sys.argv[1]); "
        "t = worker.index_contents(c, 20); "
        "i = worker.index_images(c, 5); "
        "c.close(); print(f'{t},{i}')"
    )
    flags = 0x08000000 if os.name == "nt" else 0
    proc = subprocess.run(
        [sys.executable, "-c", code, db_path],
        capture_output=True,
        text=True,
        creationflags=flags,
        timeout=120,
    )
    if proc.returncode == 0 and "," in proc.stdout:
        t_s, i_s = proc.stdout.strip().splitlines()[-1].split(",", 1)
        return int(t_s), int(i_s)
    return 0, 0


class BackgroundWorker:
    """Background indexer that releases memory after idle_seconds (default 5 min)."""

    def __init__(self, db_path: str, idle_seconds: float = 300.0, use_subprocess: bool = True) -> None:
        self.db_path = db_path
        self.idle_seconds = idle_seconds
        self.use_subprocess = use_subprocess
        self.last_active = time.monotonic()
        self.is_indexing = False
        self.paused = False
        self.last_indexed_at: float | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def set_paused(self, paused: bool) -> None:
        """Pause or resume background indexing."""
        self.paused = bool(paused)

    def get_status(self, conn: sqlite3.Connection) -> dict[str, object]:
        """Return current file, text, and image index counts and worker state."""
        total = conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
        text_cnt = conn.execute("SELECT COUNT(*) FROM file_text_meta").fetchone()[0]
        img_cnt = conn.execute("SELECT COUNT(*) FROM image_vecs").fetchone()[0]
        return {
            "total_files": total,
            "indexed_text": text_cnt,
            "indexed_images": img_cnt,
            "is_indexing": self.is_indexing,
            "paused": self.paused,
            "last_indexed_at": self.last_indexed_at,
        }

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
                if self.paused:
                    self._stop.wait(2.0)
                    continue
                self.is_indexing = True
                did_text = False
                did_img = False
                try:
                    if (
                        self.use_subprocess
                        and index_contents is _ORIG_INDEX_CONTENTS
                        and index_images is _ORIG_INDEX_IMAGES
                    ):
                        if _has_pending_work(conn):
                            t_cnt, i_cnt = run_subprocess_batch(self.db_path)
                            did_text = t_cnt > 0
                            did_img = i_cnt > 0
                    else:
                        did_text = index_contents(conn, batch_size=20) > 0
                        did_img = index_images(conn, batch_size=5) > 0
                except Exception:
                    pass
                finally:
                    self.is_indexing = False
                if did_text or did_img:
                    self.last_indexed_at = time.time()
                    self.touch()
                else:
                    self.check_idle()
                self._stop.wait(10.0)
        finally:
            conn.close()
