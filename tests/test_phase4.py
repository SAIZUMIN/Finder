from pathlib import Path
import time
from watchdog.observers.polling import PollingObserver

from finder import db, search, watcher
from finder.main import _tray_image


def test_watcher_created_moved_deleted_debounced(tmp_path: Path) -> None:
    docs = tmp_path / "Docs"
    docs.mkdir()
    conn = db.init_db(tmp_path / "watch.db")
    observer, _ = watcher.start_watcher(
        conn,
        [str(docs)],
        ["node_modules"],
        delay=0.1,
        observer_cls=lambda: PollingObserver(timeout=0.05),
    )
    try:
        time.sleep(0.2)
        # Bulk create 20 files quickly; debounce should batch them cleanly.
        for i in range(20):
            (docs / f"note_{i}.txt").write_text("hi", encoding="utf-8")
        for _ in range(30):
            if len(search.by_name(conn, "note_", limit=50)) == 20:
                break
            time.sleep(0.1)
        assert len(search.by_name(conn, "note_", limit=50)) == 20

        # Move/rename one file.
        src = docs / "note_0.txt"
        dst = docs / "renamed_note.txt"
        src.rename(dst)
        for _ in range(30):
            if len(search.by_name(conn, "renamed_note.txt")) == 1:
                break
            time.sleep(0.1)
        assert len(search.by_name(conn, "renamed_note.txt")) == 1
        assert search.by_name(conn, "note_0.txt") == []

        # Delete renamed file.
        dst.unlink()
        for _ in range(30):
            if search.by_name(conn, "renamed_note.txt") == []:
                break
            time.sleep(0.1)
        assert search.by_name(conn, "renamed_note.txt") == []
    finally:
        observer.stop()
        observer.join(timeout=2)
        conn.close()


def test_tray_image_generation() -> None:
    img = _tray_image()
    assert img.size == (64, 64)
