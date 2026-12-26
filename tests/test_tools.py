from pathlib import Path

from finder import tools


def test_eval_calc_and_convert() -> None:
    assert tools.eval_calc("= 245 * 18") == "4410"
    assert tools.eval_calc("= sqrt(144) + 5") == "17"
    assert tools.eval_calc("12 + 8") == "20"
    assert tools.eval_calc("2 + 3 * 4") == "14"
    assert tools.eval_calc("2 + 3 x 4 - 1") == "13"
    assert tools.eval_calc("= (10 + 5) ÷ 3") == "5"
    assert tools.eval_calc("hello world") is None

    assert tools.eval_convert("5 km to miles") == "3.10686 miles"
    assert tools.eval_convert("100 c to f") == "212 F"
    assert tools.eval_convert("2 gb to mb") == "2048 mb"
    assert tools.eval_convert("not a unit") is None


def test_clipboard_history_and_recycle_missing(tmp_path: Path) -> None:
    ch = tools.ClipboardHistory(max_items=3)
    ch.add("first")
    ch.add("second")
    ch.add("first")
    assert [i["text"] for i in ch.items] == ["first", "second"]
    assert tools.recycle_file(str(tmp_path / "missing.txt")) is False
    assert tools.open_with_dialog(str(tmp_path / "missing.txt")) is False


def test_ui_calc_clip_rename_and_delete(tmp_path: Path, monkeypatch) -> None:
    from finder import db, scanner, ui

    docs = tmp_path / "Docs"
    docs.mkdir()
    sample = docs / "old.txt"
    sample.write_text("hi", encoding="utf-8")

    conn = db.init_db(tmp_path / "tools.db")
    scanner.scan(conn, [str(docs)], [])
    ch = tools.ClipboardHistory()
    ch.add("copied snippet")
    popup = ui.FinderPopup(conn, clipboard_history=ch)
    api = ui._JsApi(popup)
    try:
        calc = api.search("= 6 * 7")["items"]
        assert calc and calc[0]["ext"] == "calc" and calc[0]["path"] == "42"

        clip = api.search("/clip")["items"]
        assert clip and clip[0]["ext"] == "clip" and clip[0]["path"] == "copied snippet"

        new_path = api.rename_file(str(sample), "new.txt")
        assert new_path.endswith("new.txt") and Path(new_path).exists()

        monkeypatch.setattr(tools, "recycle_file", lambda p: Path(p).unlink() or True)
        assert api.delete_file(new_path) is True
        assert not Path(new_path).exists()

        assert api.icon_data().startswith("data:image/png;base64,")
        api.enter_bubble()
        assert popup._in_bubble is True and popup._w == 48 and popup._h == 48
        api.exit_bubble()
        assert popup._in_bubble is False and popup._w == 700 and popup._h == 46
    finally:
        conn.close()
