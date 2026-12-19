from pathlib import Path
import docx
import pymupdf

from finder import db, extract, parser, scanner, search, worker


def test_extract_and_fts5_content_search(tmp_path: Path) -> None:
    docs = tmp_path / "Docs"
    docs.mkdir()

    # Create a real PDF with PyMuPDF
    pdf_path = docs / "policy.pdf"
    pdf_doc = pymupdf.open()
    page = pdf_doc.new_page()
    page.insert_text((72, 72), "Annual accreditation report and compliance notes.")
    pdf_doc.save(str(pdf_path))
    pdf_doc.close()

    # Create a real DOCX with python-docx
    docx_path = docs / "notes.docx"
    d = docx.Document()
    d.add_paragraph("Project timeline and budget review.")
    d.save(str(docx_path))

    # Create a TXT file capped at 20,000 chars
    txt_path = docs / "long.txt"
    txt_path.write_text("x" * 25_000, encoding="utf-8")
    assert len(extract.get_text(txt_path)) == 20_000

    conn = db.init_db(tmp_path / "fts.db")
    try:
        scanner.scan(conn, [str(docs)], [])
        count1 = worker.index_contents(conn, batch_size=20)
        assert count1 == 3

        # Second run skips unchanged files
        assert worker.index_contents(conn, batch_size=20) == 0

        q = parser.parse("about accreditation")
        assert q.mode == "content"
        hits = search.by_content(conn, q.name)
        assert len(hits) == 1
        assert hits[0]["name"] == "policy.pdf"
        assert "accreditation" in hits[0]["snippet"].lower()
    finally:
        conn.close()
