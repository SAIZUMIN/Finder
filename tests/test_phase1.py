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


def test_fuzzy_typo_and_frequency_ranking(tmp_path: Path) -> None:
    from finder import history

    docs = tmp_path / "Docs"
    docs.mkdir()
    f1 = docs / "document_alpha.pdf"
    f2 = docs / "document_beta.pdf"
    f1.write_bytes(b"a")
    f2.write_bytes(b"b")

    conn = db.init_db(tmp_path / "rank.db")
    try:
        scanner.scan(conn, [str(docs)], [])
        # Typo 'documnt' should still match document files
        fuzzy = search.by_name(conn, "documnt")
        assert {h["name"] for h in fuzzy} == {"document_alpha.pdf", "document_beta.pdf"}

        # Opening f1 multiple times should rank f1 above f2
        history.record_open(conn, str(f1))
        history.record_open(conn, str(f1))
        ranked = search.by_name(conn, "document")
        assert ranked[0]["name"] == "document_alpha.pdf"
    finally:
        conn.close()


def test_exact_date_until_filter(tmp_path: Path) -> None:
    import os

    docs = tmp_path / "Docs"
    docs.mkdir()
    target = docs / "nov_note.txt"
    other = docs / "dec_note.txt"
    target.write_bytes(b"a")
    other.write_bytes(b"b")
    t_nov = datetime(2025, 11, 18, 14, 0).timestamp()
    t_dec = datetime(2025, 12, 1, 14, 0).timestamp()
    os.utime(target, (t_nov, t_nov))
    os.utime(other, (t_dec, t_dec))

    conn = db.init_db(tmp_path / "dates.db")
    try:
        scanner.scan(conn, [str(docs)], [])
        hits = search.by_name(
            conn,
            "",
            since=datetime(2025, 11, 18, 0, 0),
            until=datetime(2025, 11, 19, 0, 0),
        )
        assert [h["name"] for h in hits] == ["nov_note.txt"]
    finally:
        conn.close()
