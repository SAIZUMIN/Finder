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
