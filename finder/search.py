from datetime import datetime
from difflib import SequenceMatcher
import os
import sqlite3
from typing import Any


RESULT_COLS = ("path", "name", "ext", "size", "modified")


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    """Convert a SQLite row into the fixed Finder result dictionary."""
    return {col: row[col] for col in RESULT_COLS}


def _fuzzy_score(tokens: list[str], name: str) -> float:
    """Return best fuzzy similarity ratio (0..1) of tokens against filename/stem."""
    stem, ext = os.path.splitext(name)
    stem_l = stem.lower()
    nl = name.lower()
    total = 0.0
    for tok in tokens:
        tl = tok.lower()
        if tl in nl:
            total += 1.0
            continue
        if "." in tl:
            return 0.0
        best = max(
            SequenceMatcher(None, tl, nl).ratio(),
            SequenceMatcher(None, tl, stem_l).ratio(),
        )
        for part in stem_l.replace("-", " ").replace("_", " ").split():
            best = max(best, SequenceMatcher(None, tl, part).ratio())
        if best < 0.65:
            return 0.0
        total += best
    return total / len(tokens)


def by_name(
    conn: sqlite3.Connection,
    text: str,
    exts: list[str] | None = None,
    since: datetime | float | None = None,
    folder: str | None = None,
    limit: int = 20,
    until: datetime | float | None = None,
) -> list[dict[str, Any]]:
    """Search indexed files by name (with typo fallback), ranked by open frequency and recency."""
    base_clauses: list[str] = []
    base_params: list[Any] = []

    if exts:
        norm_exts = [e.lstrip(".").lower() for e in exts if e.strip()]
        if norm_exts:
            placeholders = ",".join("?" for _ in norm_exts)
            base_clauses.append(f"files.ext IN ({placeholders})")
            base_params.extend(norm_exts)

    if since is not None:
        ts = since.timestamp() if isinstance(since, datetime) else float(since)
        base_clauses.append("files.modified >= ?")
        base_params.append(ts)

    if until is not None:
        ts_u = until.timestamp() if isinstance(until, datetime) else float(until)
        base_clauses.append("files.modified < ?")
        base_params.append(ts_u)

    if folder:
        base_clauses.append("files.path LIKE ?")
        base_params.append(f"%{folder}%")

    tokens = [tok.strip() for tok in text.split() if tok.strip()]
    clauses = list(base_clauses)
    params = list(base_params)
    for tok in tokens:
        clauses.append("files.name LIKE ?")
        params.append(f"%{tok}%")

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = (
        "SELECT files.path, files.name, files.ext, files.size, files.modified, "
        "COALESCE(h.open_count, 0) AS open_count "
        "FROM files "
        "LEFT JOIN (SELECT path, COUNT(*) AS open_count FROM history GROUP BY path) h "
        "ON h.path = files.path "
        f"{where} ORDER BY (files.ext = 'folder') DESC, open_count DESC, files.modified DESC LIMIT ?"
    )
    rows = conn.execute(sql, [*params, limit]).fetchall()
    results = [_row_to_dict(r) for r in rows]

    if tokens and not results:
        seen = {r["path"] for r in results}
        base_where = f"WHERE {' AND '.join(base_clauses)}" if base_clauses else ""
        cand_sql = (
            "SELECT files.path, files.name, files.ext, files.size, files.modified, "
            "COALESCE(h.open_count, 0) AS open_count "
            "FROM files "
            "LEFT JOIN (SELECT path, COUNT(*) AS open_count FROM history GROUP BY path) h "
            "ON h.path = files.path "
            f"{base_where} ORDER BY open_count DESC, files.modified DESC LIMIT 1500"
        )
        scored: list[tuple[float, dict[str, Any]]] = []
        for r in conn.execute(cand_sql, base_params).fetchall():
            if r["path"] in seen:
                continue
            sc = _fuzzy_score(tokens, r["name"])
            if sc > 0:
                scored.append((sc + min(r["open_count"], 10) * 0.02, _row_to_dict(r)))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        for _, item in scored[: limit - len(results)]:
            results.append(item)

    return results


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
    import numpy as np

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
