from datetime import datetime
import os
from pathlib import Path
import sqlite3
import time
from typing import Any


def record_open(conn: sqlite3.Connection, path: str) -> None:
    """Record a file or app launch in the history table."""
    if not path:
        return
    p = Path(path)
    ext = "folder" if os.path.isdir(path) else p.suffix.lstrip(".").lower()
    conn.execute(
        "INSERT INTO history (path, name, ext, opened_at) VALUES (?, ?, ?, ?)",
        (path, p.name, ext, time.time()),
    )
    conn.commit()


def _fmt_time(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%b %d, %I:%M %p")


def _windows_recent(exts: list[str] | None = None) -> list[dict[str, Any]]:
    """Read Windows Recent shortcuts as a fallback for files opened outside Finder."""
    recent_dir = Path.home() / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Recent"
    items: list[dict[str, Any]] = []
    try:
        entries = list(os.scandir(recent_dir))
    except OSError:
        return items

    norm_exts = {e.lstrip(".").lower() for e in exts} if exts else None
    for entry in entries:
        if not entry.name.lower().endswith(".lnk"):
            continue
        target_name = entry.name[:-4]
        ext = Path(target_name).suffix.lstrip(".").lower()
        if norm_exts and ext not in norm_exts:
            continue
        try:
            mtime = entry.stat().st_mtime
        except OSError:
            continue
        items.append({
            "path": entry.path,
            "name": target_name,
            "ext": ext,
            "size": 0,
            "modified": mtime,
            "snippet": f"Windows Recent • {_fmt_time(mtime)}",
        })
    items.sort(key=lambda x: x["modified"], reverse=True)
    return items


def by_recent(
    conn: sqlite3.Connection,
    exts: list[str] | None = None,
    name_filter: str = "",
    limit: int = 20,
    include_os_recent: bool = True,
) -> list[dict[str, Any]]:
    """Return recently opened files/apps from Finder history and Windows Recent."""
    clauses: list[str] = []
    params: list[Any] = []
    if exts:
        norm = [e.lstrip(".").lower() for e in exts if e.strip()]
        if norm:
            clauses.append(f"ext IN ({','.join('?' for _ in norm)})")
            params.extend(norm)
    if name_filter.strip():
        clauses.append("name LIKE ?")
        params.append(f"%{name_filter.strip()}%")

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"SELECT path, name, ext, MAX(opened_at) AS opened_at FROM history {where} "
        "GROUP BY path ORDER BY opened_at DESC LIMIT ?",
        [*params, limit],
    ).fetchall()

    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for r in rows:
        seen.add(r["name"].lower())
        results.append({
            "path": r["path"],
            "name": r["name"],
            "ext": r["ext"],
            "size": 0,
            "modified": r["opened_at"],
            "snippet": f"Opened {_fmt_time(r['opened_at'])}",
        })

    if include_os_recent and len(results) < limit:
        tok = name_filter.strip().lower()
        for item in _windows_recent(exts):
            if tok and tok not in item["name"].lower():
                continue
            if item["name"].lower() not in seen:
                seen.add(item["name"].lower())
                results.append(item)
                if len(results) >= limit:
                    break
    return results[:limit]


def get_stats(conn: sqlite3.Connection) -> dict[str, Any]:
    """Return lightweight open-history counts, top items, and recent timestamps."""
    start_of_day = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    total = conn.execute("SELECT COUNT(*) FROM history").fetchone()[0]
    today = conn.execute("SELECT COUNT(*) FROM history WHERE opened_at >= ?", (start_of_day,)).fetchone()[0]
    top_rows = conn.execute(
        "SELECT name, path, ext, COUNT(*) AS cnt FROM history GROUP BY path ORDER BY cnt DESC LIMIT 6"
    ).fetchall()
    recent_rows = conn.execute(
        "SELECT name, path, ext, opened_at FROM history ORDER BY opened_at DESC LIMIT 8"
    ).fetchall()
    return {
        "total": total,
        "today": today,
        "top": [{"name": r["name"], "path": r["path"], "ext": r["ext"], "count": r["cnt"]} for r in top_rows],
        "recent": [
            {"name": r["name"], "path": r["path"], "ext": r["ext"], "time": _fmt_time(r["opened_at"])}
            for r in recent_rows
        ],
    }
