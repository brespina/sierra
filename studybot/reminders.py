"""Opt-in daily reminders about due problems.

Every `now` is an aware UTC datetime supplied by the caller.
"""

import logging
import sqlite3
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from studybot.study import Study

log = logging.getLogger(__name__)

WINDOW = timedelta(hours=2)  # a later start than this skips the day

SCHEMA = """
CREATE TABLE IF NOT EXISTS reminders (
    member_id INTEGER PRIMARY KEY,
    time TEXT,  -- NULL when off; the row stays so a day is never repeated
    last_date TEXT
);
"""


class Reminders:
    def __init__(self, db: sqlite3.Connection, study: Study):
        self._db = db
        self._study = study
        db.executescript(SCHEMA)

    def set(self, member_id: int, at: time) -> None:
        self._db.execute(
            "INSERT INTO reminders (member_id, time) VALUES (?, ?)"
            " ON CONFLICT (member_id) DO UPDATE SET time = excluded.time",
            (member_id, at.isoformat()),
        )

    def remove(self, member_id: int) -> bool:
        updated = self._db.execute(
            "UPDATE reminders SET time = NULL"
            " WHERE member_id = ? AND time IS NOT NULL",
            (member_id,),
        )
        return updated.rowcount == 1

    def claim(self, now: datetime) -> list[tuple[int, int]]:
        """Members to remind now, with how many problems are due.

        A member is claimed for the day before anything is sent, so a crash can lose
        a reminder but never repeat one.
        """
        claimed = []
        rows = self._db.execute(
            "SELECT member_id, time, last_date FROM reminders WHERE time IS NOT NULL"
        )
        for member_id, at, last_date in rows.fetchall():
            try:
                due = self._claim(member_id, time.fromisoformat(at), last_date, now)
            except Exception:  # such as a timezone this machine doesn't know
                log.exception("No reminder for member %s", member_id)
                continue
            if due:
                claimed.append((member_id, due))
        return claimed

    def _claim(
        self, member_id: int, at: time, last_date: str | None, now: datetime
    ) -> int:
        """How many problems to remind this member of now, marking the day if any."""
        local = now.astimezone(ZoneInfo(self._study.timezone(member_id)))
        today = local.date().isoformat()
        wall = local.replace(tzinfo=None)
        start = datetime.combine(local.date(), at)
        if last_date == today or not start <= wall < start + WINDOW:
            return 0
        due = len(self._study.due(member_id, now))
        if not due or self._study.studied_today(member_id, now):
            return 0
        self._db.execute(
            "UPDATE reminders SET last_date = ? WHERE member_id = ?",
            (today, member_id),
        )
        return due
