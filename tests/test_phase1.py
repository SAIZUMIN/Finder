from datetime import datetime, timedelta
from pathlib import Path

from finder import db, scanner, search


def test_phase1_scan_and_search(tmp_path: Path) -> None:
    docs = tmp_path / "Docs"
    docs.mkdir()
    sub = docs / "sub"
    sub.mkdir()
    ignored = docs / "node_modules"
    ignored.mkdir()

    (docs / "system.pdf").write_bytes(b"pdf1")
    (sub / "report_system.docx").write_bytes(b"doc1")
    (ignored / "system_ignored.pdf").write_bytes(b"nope")

    conn = db.init_db(tmp_path / "test.db")
    try:
        count = scanner.scan(conn, [str(docs)], ["node_modules"])
        assert count == 3

        hits = search.by_name(conn, "system.pdf")
        assert len(hits) == 1
        assert set(hits[0].keys()) == {"path", "name", "ext", "size", "modified"}
        assert hits[0]["name"] == "system.pdf"
        assert hits[0]["ext"] == "pdf"

        pdf_hits = search.by_name(conn, "system", exts=["pdf"])
        assert len(pdf_hits) == 1

        folder_hits = search.by_name(conn, "system", folder="sub")
        assert len(folder_hits) == 1
        assert folder_hits[0]["name"] == "report_system.docx"

        future = datetime.now() + timedelta(days=1)
        assert search.by_name(conn, "system", since=future) == []
    finally:
        conn.close()
