import os
from pathlib import Path
import sqlite3


UPSERT_SQL = """
INSERT INTO files (path, name, ext, size, modified)
VALUES (?, ?, ?, ?, ?)
ON CONFLICT(path) DO UPDATE SET
    name = excluded.name,
    ext = excluded.ext,
    size = excluded.size,
    modified = excluded.modified
"""


def _is_excluded(entry_path: str, name: str, exclude_set: set[str]) -> bool:
    """Return True if folder/file name or full path matches excludes."""
    lowered_name = name.lower()
    if lowered_name in exclude_set:
        return True
    lowered_path = entry_path.lower()
    return any(ex in lowered_path for ex in exclude_set if os.sep in ex or "/" in ex)


def _walk(
    directory: str,
    exclude_set: set[str],
    batch: list[tuple[str, str, str, int, float]],
    conn: sqlite3.Connection,
) -> int:
    """Recursively scan a directory using os.scandir and upsert file metadata."""
    count = 0
    try:
        with os.scandir(directory) as it:
            for entry in it:
                if _is_excluded(entry.path, entry.name, exclude_set):
                    continue
                try:
                    if entry.is_dir(follow_symlinks=False):
                        stat = entry.stat(follow_symlinks=False)
                        batch.append((entry.path, entry.name, "folder", 0, stat.st_mtime))
                        count += 1
                        if len(batch) >= 500:
                            conn.executemany(UPSERT_SQL, batch)
                            batch.clear()
                        count += _walk(entry.path, exclude_set, batch, conn)
                    elif entry.is_file(follow_symlinks=False):
                        stat = entry.stat(follow_symlinks=False)
                        ext = Path(entry.name).suffix.lstrip(".").lower()
                        batch.append((entry.path, entry.name, ext, stat.st_size, stat.st_mtime))
                        count += 1
                        if len(batch) >= 500:
                            conn.executemany(UPSERT_SQL, batch)
                            batch.clear()
                except (PermissionError, OSError):
                    continue
    except (PermissionError, OSError):
        return count
    return count


def scan(conn: sqlite3.Connection, roots: list[str], excludes: list[str]) -> int:
    """Scan root directories and index all non-excluded files into SQLite."""
    exclude_set = {ex.lower().strip() for ex in excludes if ex and ex.strip()}
    batch: list[tuple[str, str, str, int, float]] = []
    total = 0
    for root in roots:
        if os.path.isdir(root):
            total += _walk(os.path.abspath(root), exclude_set, batch, conn)
    if batch:
        conn.executemany(UPSERT_SQL, batch)
    conn.commit()
    return total
