from pathlib import Path

from finder import config, db, hotkeys, scanner, ui


def test_config_defaults_and_save(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    cfg = config.load(cfg_path)
    assert cfg["hotkeys"]["text"] == "ctrl+alt+t"
    assert cfg["hotkeys"]["voice"] == "ctrl+alt+v"
    assert isinstance(cfg["excludes"], list)

    cfg["hotkeys"]["text"] = "ctrl+shift+f"
    config.save(cfg, cfg_path)
    reloaded = config.load(cfg_path)
    assert reloaded["hotkeys"]["text"] == "ctrl+shift+f"


def test_hotkey_formatting() -> None:
    assert hotkeys.to_pynput_combo("ctrl+alt+t") == "<ctrl>+<alt>+t"
    assert hotkeys.to_pynput_combo("ctrl+alt+v") == "<ctrl>+<alt>+v"
    assert hotkeys.parse_win32_combo("ctrl+alt+t") == (0x4003, ord("T"))
    assert hotkeys.parse_win32_combo("ctrl+alt+v") == (0x4003, ord("V"))


def test_popup_query_populates_listbox(tmp_path: Path) -> None:
    docs = tmp_path / "Docs"
    docs.mkdir()
    (docs / "system.pdf").write_bytes(b"pdf")

    conn = db.init_db(tmp_path / "ui.db")
    scanner.scan(conn, [str(docs)], [])
    popup = ui.FinderPopup(conn)
    try:
        popup.run_query("find system pdf")
        assert len(popup.results) == 1
        assert popup.results[0]["name"] == "system.pdf"
        popup.hide()
    finally:
        conn.close()
