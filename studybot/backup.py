"""Copies of the database, kept next to it in `backups/`."""

import os
import sqlite3
from datetime import datetime
from pathlib import Path

KEEP = 7


def database_path(db: sqlite3.Connection) -> Path | None:
    """The main database's file, or None for one in memory."""
    for _, name, file in db.execute("PRAGMA database_list"):
        if name == "main" and file:
            return Path(file)
    return None


def copy(source: Path, name: str) -> Path:
    """Copy the whole database to `backups/<name>`, replacing it only when complete.

    Opens its own connection, so it can run in another thread.
    """
    folder = source.parent / "backups"
    folder.mkdir(exist_ok=True)
    target = folder / name
    partial = folder / f"{name}.partial"
    partial.unlink(missing_ok=True)
    db = sqlite3.connect(source)
    out = sqlite3.connect(partial)
    try:
        db.backup(out)
    finally:
        out.close()
        db.close()
    os.replace(partial, target)
    return target


def daily(source: Path, now: datetime) -> Path | None:
    """Make today's copy if there isn't one, and drop all but the newest few."""
    name = f"sierra-{now:%Y-%m-%d}.db"
    if (source.parent / "backups" / name).exists():
        return None
    made = copy(source, name)
    pattern = "sierra-[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9].db"
    for old in sorted(made.parent.glob(pattern))[:-KEEP]:
        old.unlink()
    return made
