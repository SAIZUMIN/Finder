import ctypes
from pathlib import Path
from PIL import Image

from finder import db, dnd, scanner, ui


def test_folder_search_buttons_and_output_hidden_until_enter(tmp_path: Path) -> None:
    docs = tmp_path / "Desktop"
    docs.mkdir()
    mem1 = docs / "Memories"
    mem1.mkdir()
    Image.new("RGB", (64, 64), "#3399ff").save(mem1 / "beach.jpg")
    sub = docs / "Other" / "Memories"
    sub.mkdir(parents=True)
    (sub / "trip.png").write_bytes(b"img2")

    conn = db.init_db(tmp_path / "folders.db")
    scanner.scan(conn, [str(docs)], [])
    popup = ui.FinderPopup(conn)
    api = ui._JsApi(popup)
    try:
        res = api.search("Memories")
        assert len(res["folders"]) == 2

        folder_res = api.open_folder(str(mem1))
        assert len(folder_res["items"]) == 1
        assert folder_res["items"][0]["name"] == "beach.jpg"
        assert api.preview_data(str(mem1 / "beach.jpg")).startswith("data:image/png;base64,")
    finally:
        conn.close()


def test_dnd_shell_data_object_and_missing_file(tmp_path: Path) -> None:
    sample = tmp_path / "pic.png"
    sample.write_bytes(b"png")
    p_do = dnd._shell_data_object(str(sample))
    assert p_do is not None and p_do.value
    vtbl_ptr = ctypes.cast(p_do, ctypes.POINTER(ctypes.c_void_p))[0]
    rel_addr = ctypes.cast(vtbl_ptr, ctypes.POINTER(ctypes.c_void_p))[2]
    ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(rel_addr)(p_do)
    assert dnd.start_file_drag(str(tmp_path / "missing.png")) is False


def test_nested_folder_immediate_children_and_settings_reload(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "Root"
    nested = root / "SubA" / "SubB"
    nested.mkdir(parents=True)
    (root / "top.txt").write_text("top", encoding="utf-8")
    (root / "SubA" / "mid.txt").write_text("mid", encoding="utf-8")
    (nested / "deep.txt").write_text("deep", encoding="utf-8")

    conn = db.init_db(tmp_path / "nested.db")
    scanner.scan(conn, [str(root)], [])
    reloaded: list[dict] = []
    monkeypatch.setattr("finder.config.save", lambda cfg: None)
    popup = ui.FinderPopup(conn, on_settings_saved=lambda cfg: reloaded.append(cfg))
    api = ui._JsApi(popup)
    try:
        top_res = api.open_folder(str(root))
        assert {it["name"] for it in top_res["items"]} == {"SubA", "top.txt"}
        assert [f["name"] for f in top_res["folders"]] == ["SubA"]

        sub_res = api.open_folder(str(root / "SubA"))
        assert {it["name"] for it in sub_res["items"]} == {"SubB", "mid.txt"}
        assert [f["name"] for f in sub_res["folders"]] == ["SubB"]

        assert api.save_settings({"text": "ctrl+alt+t", "voice": "ctrl+alt+v", "roots": str(root), "excludes": ""})
        assert len(reloaded) == 1

        suggestions = api.suggest_paths(str(root / "Sub"))
        assert str(root / "SubA") in suggestions

        assert api.save_settings({"text": "ctrl+alt+t", "voice": "ctrl+alt+v", "roots": [str(root), str(nested)], "excludes": ""})
        assert popup.cfg["roots"] == [str(root), str(nested)]
    finally:
        conn.close()


def test_multi_dnd_hdrop_and_clipboard(tmp_path: Path) -> None:
    f1 = tmp_path / "one.txt"
    f2 = tmp_path / "two.txt"
    f1.write_text("1", encoding="utf-8")
    f2.write_text("2", encoding="utf-8")

    h_mem = dnd._build_hdrop_hglobal([str(f1), str(f2)])
    assert h_mem is not None
    ctypes.windll.kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    ctypes.windll.kernel32.GlobalFree(h_mem)

    built = dnd._hdrop_data_object([str(f1), str(f2)])
    assert built is not None
    assert dnd.start_files_drag([str(tmp_path / "missing.txt")]) is False
    assert dnd.copy_files_to_clipboard([]) is False
    assert dnd.copy_text_to_clipboard("") is False
    assert isinstance(dnd.copy_files_to_clipboard([str(f1), str(f2)]), bool)
    assert isinstance(dnd.copy_text_to_clipboard(str(f1)), bool)


def test_preview_item_pins_and_index_status(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("finder.config.save", lambda cfg: None)
    docs = tmp_path / "Docs"
    docs.mkdir()
    note = docs / "hello.txt"
    note.write_text("Hello preview world", encoding="utf-8")
    pic = docs / "pic.png"
    Image.new("RGB", (32, 32), "#ff0000").save(pic)

    conn = db.init_db(tmp_path / "ui_extra.db")
    cfg = {"db_path": str(tmp_path / "ui_extra.db"), "roots": [str(docs)], "excludes": [], "hotkeys": {"text": "ctrl+alt+t", "voice": "ctrl+alt+v"}, "pins": []}
    popup = ui.FinderPopup(conn, cfg=cfg)
    api = ui._JsApi(popup)
    try:
        st = api.reindex_now()
        assert st["total_files"] == 2
        assert api.preview_item(str(note)) == {"kind": "text", "data": "Hello preview world"}
        img_prev = api.preview_item(str(pic))
        assert img_prev["kind"] == "image" and img_prev["data"].startswith("data:image/png;base64,")
        assert api.toggle_pin("picture") == ["picture"]
        assert api.toggle_pin("picture") == []
    finally:
        conn.close()
