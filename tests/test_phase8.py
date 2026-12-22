import time
from pathlib import Path
import pytest

from finder import config, db, ui, worker


def test_settings_window_opens_and_saves(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg_path = tmp_path / "config.json"
    monkeypatch.setattr(config, "CONFIG_PATH", cfg_path)
    conn = db.init_db(tmp_path / "s.db")
    cfg = config.load(cfg_path)
    popup = ui.FinderPopup(conn, cfg=cfg)
    api = ui._JsApi(popup)
    try:
        assert api.get_settings()["hotkeys"]["text"] == "ctrl+alt+t"
        assert api.save_settings({"text": "ctrl+alt+f", "voice": "ctrl+alt+v", "roots": "C:\\Docs", "excludes": ".git"})
        assert config.load(cfg_path)["hotkeys"]["text"] == "ctrl+alt+f"
    finally:
        conn.close()


def test_background_worker_idle_unload(tmp_path: Path) -> None:
    db_file = tmp_path / "w.db"
    db.init_db(db_file).close()
    bg = worker.BackgroundWorker(str(db_file), idle_seconds=0.05)
    bg.start()
    try:
        time.sleep(0.1)
        assert bg.check_idle() is True
        bg.touch()
        assert bg.check_idle() is False
    finally:
        bg.stop()


def test_background_worker_runs_image_indexing_and_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_file = tmp_path / "wi.db"
    conn = db.init_db(db_file)
    conn.execute(
        "INSERT INTO files (path, name, ext, size, modified) VALUES (?, ?, ?, ?, ?)",
        (str(tmp_path / "pic.png"), "pic.png", "png", 10, 1.0),
    )
    conn.commit()
    calls: list[int] = []
    monkeypatch.setattr(worker, "index_contents", lambda c, batch_size=20: 0)
    monkeypatch.setattr(worker, "index_images", lambda c, batch_size=5: calls.append(batch_size) or 0)
    bg = worker.BackgroundWorker(str(db_file), idle_seconds=10.0)
    bg.start()
    try:
        time.sleep(0.1)
        assert calls
        st = bg.get_status(conn)
        assert st["total_files"] == 1
        assert st["is_indexing"] is False
    finally:
        bg.stop()
        conn.close()
