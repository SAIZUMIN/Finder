from pathlib import Path

from finder import db, history, parser, ui


def test_parse_recent_and_stat() -> None:
    q1 = parser.parse("last opened pdf")
    assert q1.mode == "recent"
    assert q1.exts == ["pdf"]

    q2 = parser.parse("last open apps")
    assert q2.mode == "recent"
    assert q2.exts == ["lnk", "exe", "url", "appref-ms"]

    q3 = parser.parse("/stat")
    assert q3.mode == "stat"


def test_history_record_recent_and_stats(tmp_path: Path) -> None:
    f1 = tmp_path / "resume.pdf"
    f2 = tmp_path / "notes.docx"
    app = tmp_path / "Antigravity.lnk"
    for f in (f1, f2, app):
        f.write_bytes(b"x")

    conn = db.init_db(tmp_path / "hist.db")
    try:
        history.record_open(conn, str(f1))
        history.record_open(conn, str(f2))
        history.record_open(conn, str(f1))
        history.record_open(conn, str(app))

        pdfs = history.by_recent(conn, exts=["pdf"], include_os_recent=False)
        assert len(pdfs) == 1
        assert pdfs[0]["name"] == "resume.pdf"
        assert "Opened " in pdfs[0]["snippet"]

        apps = history.by_recent(conn, exts=["lnk", "exe", "url", "appref-ms"], include_os_recent=False)
        assert len(apps) == 1
        assert apps[0]["name"] == "Antigravity.lnk"

        st = history.get_stats(conn)
        assert st["total"] == 4
        assert st["today"] == 4
        assert st["top"][0]["name"] == "resume.pdf"
        assert st["top"][0]["count"] == 2
        assert len(st["recent"]) == 4

        api = ui._JsApi(ui.FinderPopup(conn))
        assert api.get_stats()["total"] == 4
    finally:
        conn.close()
