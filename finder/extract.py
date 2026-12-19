from pathlib import Path


MAX_CHARS = 20_000


def get_text(path: str | Path) -> str:
    """Extract plain text from PDF, DOCX, or TXT files, capped at 20,000 chars."""
    p = Path(path)
    ext = p.suffix.lower()
    try:
        if ext == ".txt":
            return p.read_text(encoding="utf-8", errors="ignore")[:MAX_CHARS]
        if ext == ".pdf":
            import pymupdf

            chunks: list[str] = []
            total = 0
            with pymupdf.open(str(p)) as doc:
                for page in doc:
                    txt = page.get_text("text")
                    chunks.append(txt)
                    total += len(txt)
                    if total >= MAX_CHARS:
                        break
            return "".join(chunks)[:MAX_CHARS]
        if ext == ".docx":
            import docx

            doc = docx.Document(str(p))
            chunks = []
            total = 0
            for para in doc.paragraphs:
                if para.text:
                    chunks.append(para.text)
                    total += len(para.text) + 1
                    if total >= MAX_CHARS:
                        break
            return "\n".join(chunks)[:MAX_CHARS]
    except Exception:
        return ""
    return ""
