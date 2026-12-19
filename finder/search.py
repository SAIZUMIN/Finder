from datetime import datetime
import os
import sqlite3
from typing import Any

import numpy as np


RESULT_COLS = ("path", "name", "ext", "size", "modified")


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    """Convert a SQLite row into the fixed Finder result dictionary."""
    return {col: row[col] for col in RESULT_COLS}


def by_name(
    conn: sqlite3.Connection,
    text: str,
    exts: list[str] | None = None,
    since: datetime | float | None = None,
    folder: str | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Search indexed files by name tokens, extensions, modified date, and folder."""
    clauses: list[str] = []
    params: list[Any] = []

    tokens = [tok.strip() for tok in text.split() if tok.strip()]
    for tok in tokens:
        clauses.append("name LIKE ?")
        params.append(f"%{tok}%")

    if exts:
        norm_exts = [e.lstrip(".").lower() for e in exts if e.strip()]
        if norm_exts:
            placeholders = ",".join("?" for _ in norm_exts)
            clauses.append(f"ext IN ({placeholders})")
            params.extend(norm_exts)

    if since is not None:
        ts = since.timestamp() if isinstance(since, datetime) else float(since)
        clauses.append("modified >= ?")
        params.append(ts)

    if folder:
        clauses.append("path LIKE ?")
        params.append(f"%{folder}%")

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = (
        "SELECT path, name, ext, size, modified FROM files "
        f"{where} ORDER BY (ext = 'folder') DESC, modified DESC LIMIT ?"
    )
    params.append(limit)
    rows = conn.execute(sql, params).fetchall()
    return [_row_to_dict(r) for r in rows]


def by_folder_path(
    conn: sqlite3.Connection,
    folder_path: str,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """List immediate files and subfolders inside an exact folder path."""
    prefix = folder_path.rstrip("\\/") + os.sep
    sql = (
        "SELECT path, name, ext, size, modified FROM files "
        "WHERE path LIKE ? AND path NOT LIKE ? "
        "ORDER BY (ext = 'folder') DESC, modified DESC LIMIT ?"
    )
    rows = conn.execute(sql, (f"{prefix}%", f"{prefix}%{os.sep}%", limit)).fetchall()
    return [_row_to_dict(r) for r in rows]


def by_content(
    conn: sqlite3.Connection,
    text: str,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Search extracted file contents using FTS5 BM25 ranking and snippets."""
    tokens = [t.strip() for t in text.split() if t.strip()]
    if not tokens:
        return []
    fts_query = " ".join('"' + t.replace('"', '""') + '"' for t in tokens)
    sql = """
    SELECT f.path, f.name, f.ext, f.size, f.modified,
           snippet(file_text, 1, '[', ']', '...', 12) AS snippet
    FROM file_text
    JOIN files f ON f.path = file_text.path
    WHERE file_text MATCH ?
    ORDER BY bm25(file_text)
    LIMIT ?
    """
    rows = conn.execute(sql, (fts_query, limit)).fetchall()
    results: list[dict[str, Any]] = []
    for r in rows:
        item = _row_to_dict(r)
        item["snippet"] = r["snippet"]
        results.append(item)
    return results


def by_image(
    conn: sqlite3.Connection,
    query_vec: list[float],
    limit: int = 10,
) -> list[dict[str, Any]]:
    """Rank indexed images by cosine similarity (dot product on normalized vectors)."""
    if not query_vec:
        return []
    q = np.asarray(query_vec, dtype=np.float32)
    q_norm = np.linalg.norm(q)
    if q_norm == 0:
        return []
    q = q / q_norm

    rows = conn.execute(
        """
        SELECT f.path, f.name, f.ext, f.size, f.modified, v.vec
        FROM image_vecs v
        JOIN files f ON f.path = v.path
        """
    ).fetchall()
    scored: list[tuple[float, dict[str, Any]]] = []
    for r in rows:
        v = np.frombuffer(r["vec"], dtype=np.float32)
        if v.shape != q.shape:
            continue
        v_norm = np.linalg.norm(v)
        if v_norm == 0:
            continue
        score = float(np.dot(q, v / v_norm))
        item = _row_to_dict(r)
        item["score"] = score
        scored.append((score, item))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in scored[:limit]]
