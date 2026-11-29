"""Study history: attempts, design sessions, review schedule, streaks and timezones.

Only what a member did is stored; due dates and streaks are computed on read.
Every `now` is an aware UTC datetime supplied by the caller.
"""

import json
import sqlite3
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import Enum
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

INTERVALS = (1, 3, 7, 14, 30, 60)  # days, indexed by step

SCHEMA = """
CREATE TABLE IF NOT EXISTS attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    member_id INTEGER NOT NULL,
    server_id INTEGER,
    problem INTEGER NOT NULL,
    result TEXT NOT NULL,
    local_date TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS members (
    member_id INTEGER PRIMARY KEY,
    timezone TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS design_sessions (
    member_id INTEGER NOT NULL,
    server_id INTEGER,
    prompt_id TEXT NOT NULL,
    local_date TEXT NOT NULL,
    covered TEXT NOT NULL,  -- JSON list of checklist point indexes
    PRIMARY KEY (member_id, prompt_id, local_date)
);
"""


class Result(str, Enum):
    SOLVED = "solved"
    STRUGGLED = "struggled"
    FAILED = "failed"


FIRST_STEP = {Result.SOLVED: 2, Result.STRUGGLED: 1, Result.FAILED: 0}


@dataclass(frozen=True)
class Attempt:
    id: int
    member_id: int
    server_id: int | None
    problem: int
    result: Result
    local_date: date


@dataclass(frozen=True)
class DueProblem:
    problem: int
    due: date


@dataclass(frozen=True)
class Streak:
    current: int
    longest: int


def _replay(history: list[Attempt]) -> date:
    """The due date after one problem's non-empty history, given in id order."""
    step = due = None
    for attempt in history:
        if step is None:
            step = FIRST_STEP[attempt.result]
        elif attempt.result is Result.FAILED:
            step = 0
        elif attempt.result is Result.STRUGGLED:
            step = max(step - 1, 1)
        elif attempt.local_date < due:
            continue  # an early solve changes neither step nor due date
        else:
            step = min(step + 1, len(INTERVALS) - 1)
        due = attempt.local_date + timedelta(days=INTERVALS[step])
    return due


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    # OSError: the name is a directory or otherwise not a readable zone file
    # RecursionError: a long name full of slashes
    except (ZoneInfoNotFoundError, ValueError, OSError, RecursionError) as error:
        raise ValueError(f"unknown timezone: {name!r}") from error


class Study:
    def __init__(self, db: sqlite3.Connection):
        self._db = db
        db.executescript(SCHEMA)

    def log_attempt(
        self,
        member_id: int,
        server_id: int | None,
        problem: int,
        result: Result,
        now: datetime,
        default_tz: str = "UTC",
    ) -> tuple[Attempt, date]:
        """Record an attempt; also returns the problem's due date after it."""
        with self._transaction():
            local_date = self._record_date(member_id, now, default_tz)
            cursor = self._db.execute(
                "INSERT INTO attempts"
                " (member_id, server_id, problem, result, local_date)"
                " VALUES (?, ?, ?, ?, ?)",
                (member_id, server_id, problem, result.value, local_date.isoformat()),
            )
        attempt = Attempt(
            cursor.lastrowid, member_id, server_id, problem, result, local_date
        )
        history = self._select(
            "WHERE member_id = ? AND problem = ? ORDER BY id", (member_id, problem)
        )
        return attempt, _replay(history)

    def attempt(self, attempt_id: int) -> Attempt | None:
        found = self._select("WHERE id = ?", (attempt_id,))
        return found[0] if found else None

    def last_attempt(self, member_id: int) -> Attempt | None:
        found = self._select(
            "WHERE member_id = ? ORDER BY id DESC LIMIT 1", (member_id,)
        )
        return found[0] if found else None

    def undo(self, member_id: int, attempt_id: int) -> bool:
        """Delete the attempt, only if it is the member's latest."""
        deleted = self._db.execute(
            "DELETE FROM attempts WHERE id = ?"
            " AND id = (SELECT MAX(id) FROM attempts WHERE member_id = ?)",
            (attempt_id, member_id),
        )
        return deleted.rowcount == 1

    def due(self, member_id: int, now: datetime) -> list[DueProblem]:
        """Problems due today or earlier, most overdue first."""
        today = self._today(member_id, now)
        return sorted(
            (d for d in self._schedule(member_id) if d.due <= today),
            key=lambda d: (d.due, d.problem),
        )

    def next_due(self, member_id: int, now: datetime) -> date | None:
        """The earliest due date after today, if there is one."""
        today = self._today(member_id, now)
        return min(
            (d.due for d in self._schedule(member_id) if d.due > today), default=None
        )

    def record_design(
        self,
        member_id: int,
        server_id: int | None,
        prompt_id: str,
        covered: set[int],
        now: datetime,
        default_tz: str = "UTC",
    ) -> None:
        """Save a design session, replacing that day's one for the same prompt."""
        with self._transaction():
            local_date = self._record_date(member_id, now, default_tz)
            self._db.execute(
                "INSERT OR REPLACE INTO design_sessions"
                " (member_id, server_id, prompt_id, local_date, covered)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    member_id,
                    server_id,
                    prompt_id,
                    local_date.isoformat(),
                    json.dumps(sorted(covered)),
                ),
            )

    def designs_done(self, member_id: int) -> set[str]:
        rows = self._db.execute(
            "SELECT prompt_id FROM design_sessions WHERE member_id = ?", (member_id,)
        )
        return {prompt_id for (prompt_id,) in rows}

    def design_covered(self, member_id: int, prompt_id: str) -> list[set[int]]:
        """The points covered in each session on a prompt, oldest first."""
        rows = self._db.execute(
            "SELECT covered FROM design_sessions"
            " WHERE member_id = ? AND prompt_id = ? ORDER BY local_date",
            (member_id, prompt_id),
        )
        return [set(json.loads(covered)) for (covered,) in rows]

    def streak(self, member_id: int, now: datetime) -> Streak:
        """Consecutive study days; the current run survives until a day is missed."""
        rows = self._db.execute(
            "SELECT local_date FROM attempts WHERE member_id = ?"
            " UNION SELECT local_date FROM design_sessions WHERE member_id = ?"
            " ORDER BY local_date",
            (member_id, member_id),
        )
        run = longest = 0
        latest = None
        for (text,) in rows:
            day = date.fromisoformat(text)
            run = run + 1 if latest and day - latest == timedelta(days=1) else 1
            longest = max(longest, run)
            latest = day
        yesterday = self._today(member_id, now) - timedelta(days=1)
        return Streak(run if latest and latest >= yesterday else 0, longest)

    def timezone(self, member_id: int) -> str:
        row = self._db.execute(
            "SELECT timezone FROM members WHERE member_id = ?", (member_id,)
        ).fetchone()
        return row[0] if row else "UTC"

    def set_timezone(self, member_id: int, tz: str) -> None:
        """Raises ValueError for an unknown timezone name."""
        _zone(tz)
        self._db.execute(
            "INSERT INTO members (member_id, timezone) VALUES (?, ?)"
            " ON CONFLICT (member_id) DO UPDATE SET timezone = excluded.timezone",
            (member_id, tz),
        )

    def _record_date(self, member_id: int, now: datetime, default_tz: str) -> date:
        """The member's local date for a new record; the first one fixes their zone."""
        self._db.execute(
            "INSERT OR IGNORE INTO members (member_id, timezone) VALUES (?, ?)",
            (member_id, default_tz),
        )
        return self._today(member_id, now)

    def _today(self, member_id: int, now: datetime) -> date:
        return now.astimezone(_zone(self.timezone(member_id))).date()

    @contextmanager
    def _transaction(self):
        self._db.execute("BEGIN")
        try:
            yield
            self._db.execute("COMMIT")
        except BaseException:
            if self._db.in_transaction:  # SQLite may have rolled back already
                self._db.execute("ROLLBACK")
            raise

    def _schedule(self, member_id: int) -> list[DueProblem]:
        histories = defaultdict(list)
        for attempt in self._select("WHERE member_id = ? ORDER BY id", (member_id,)):
            histories[attempt.problem].append(attempt)
        return [DueProblem(p, _replay(history)) for p, history in histories.items()]

    def _select(self, clause: str, params: tuple) -> list[Attempt]:
        rows = self._db.execute(
            "SELECT id, member_id, server_id, problem, result, local_date"
            f" FROM attempts {clause}",
            params,
        )
        return [
            Attempt(
                id, member, server, problem, Result(result), date.fromisoformat(day)
            )
            for id, member, server, problem, result, day in rows
        ]
