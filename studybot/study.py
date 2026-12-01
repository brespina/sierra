"""Study history: attempts, design sessions, review schedule, streaks and timezones.

Only what a member did is stored; due dates and streaks are computed on read.
Every `now` is an aware UTC datetime supplied by the caller.
"""

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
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


# added to the attempts table after v1; rows from before hold NULL in all of them
ADDED_COLUMNS = {
    "note": "TEXT",
    "approach": "TEXT",
    "time_complexity": "TEXT",
    "space_complexity": "TEXT",
    "explained_on": "TEXT",  # local date the explanation was first posted
    "explained_server": "INTEGER",
    "logged_at": "TEXT",  # UTC
}
TAP_WINDOW = timedelta(seconds=60)


def _missing_columns(db: sqlite3.Connection) -> list[str]:
    present = {row[1] for row in db.execute("PRAGMA table_info(attempts)")}
    return [name for name in ADDED_COLUMNS if present and name not in present]


def needs_upgrade(db: sqlite3.Connection) -> bool:
    """Whether opening a Study on this database would add columns to it."""
    return bool(_missing_columns(db))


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
class Level:
    """Where a problem stands on the review ladder."""

    step: int  # an index into INTERVALS
    due: date


@dataclass(frozen=True)
class Written:
    """What a member wrote about one attempt."""

    attempt: Attempt
    note: str | None
    approach: str | None
    time_complexity: str | None
    space_complexity: str | None


@dataclass(frozen=True)
class Streak:
    current: int
    longest: int


def advance(level: Level | None, attempt: Attempt) -> Level:
    """The problem's level after one more attempt; None means never attempted."""
    if level is None:
        step = FIRST_STEP[attempt.result]
    elif attempt.result is Result.FAILED:
        step = 0
    elif attempt.result is Result.STRUGGLED:
        step = max(level.step - 1, 1)
    elif attempt.local_date < level.due:
        return level  # an early solve changes neither step nor due date
    else:
        step = min(level.step + 1, len(INTERVALS) - 1)
    return Level(step, attempt.local_date + timedelta(days=INTERVALS[step]))


def _replay(history: list[Attempt]) -> Level:
    """The level after one problem's non-empty history, given in id order."""
    level = None
    for attempt in history:
        level = advance(level, attempt)
    return level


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
        missing = _missing_columns(db)
        if missing:
            with self._transaction():
                for name in missing:
                    db.execute(
                        f"ALTER TABLE attempts ADD COLUMN {name} {ADDED_COLUMNS[name]}"
                    )

    def log_attempt(
        self,
        member_id: int,
        server_id: int | None,
        problem: int,
        result: Result,
        now: datetime,
        default_tz: str = "UTC",
        note: str | None = None,
    ) -> tuple[Attempt, date]:
        """Record an attempt; also returns the problem's due date after it."""
        with self._transaction():
            local_date = self._record_date(member_id, now, default_tz)
            cursor = self._db.execute(
                "INSERT INTO attempts"
                " (member_id, server_id, problem, result, local_date, note, logged_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    member_id,
                    server_id,
                    problem,
                    result.value,
                    local_date.isoformat(),
                    (note or "").strip() or None,
                    now.astimezone(timezone.utc).isoformat(),
                ),
            )
        attempt = Attempt(
            cursor.lastrowid, member_id, server_id, problem, result, local_date
        )
        return attempt, self._due_after(attempt)

    def tap(
        self,
        member_id: int,
        server_id: int | None,
        problem: int,
        result: Result,
        now: datetime,
        default_tz: str = "UTC",
    ) -> tuple[Attempt, date, str]:
        """Record a button press: "new", "same" (a repeat) or "changed".

        A press soon after the member's latest attempt at the problem corrects that
        attempt instead of adding one, unless it has been explained.
        """
        found = self._select(
            "WHERE member_id = ? AND problem = ? ORDER BY id DESC LIMIT 1",
            (member_id, problem),
        )
        if found:
            [latest] = found
            logged_at, explained = self._db.execute(
                "SELECT logged_at, COALESCE(explained_on, approach)"
                " FROM attempts WHERE id = ?",
                (latest.id,),
            ).fetchone()
            recent = (
                logged_at is not None
                and abs(now - datetime.fromisoformat(logged_at)) <= TAP_WINDOW
            )
            if recent and latest.result is result:
                return latest, self._due_after(latest), "same"
            if recent and not explained:
                self._db.execute(
                    "UPDATE attempts SET result = ? WHERE id = ?",
                    (result.value, latest.id),
                )
                latest = replace(latest, result=result)
                return latest, self._due_after(latest), "changed"
        attempt, due = self.log_attempt(
            member_id, server_id, problem, result, now, default_tz
        )
        return attempt, due, "new"

    def set_note(self, member_id: int, attempt_id: int, note: str) -> bool:
        """Replace an attempt's note; blank clears it. False if it isn't theirs."""
        updated = self._db.execute(
            "UPDATE attempts SET note = ? WHERE id = ? AND member_id = ?",
            (note.strip() or None, attempt_id, member_id),
        )
        return updated.rowcount == 1

    def note(self, attempt_id: int) -> str:
        row = self._db.execute(
            "SELECT note FROM attempts WHERE id = ?", (attempt_id,)
        ).fetchone()
        return (row and row[0]) or ""

    def save_explanation(
        self,
        member_id: int,
        attempt_id: int,
        approach: str,
        time_complexity: str,
        space_complexity: str,
    ) -> None:
        self._db.execute(
            "UPDATE attempts SET approach = ?, time_complexity = ?,"
            " space_complexity = ? WHERE id = ? AND member_id = ?",
            (approach, time_complexity, space_complexity, attempt_id, member_id),
        )

    def mark_explained(
        self, member_id: int, attempt_id: int, server_id: int, now: datetime
    ) -> None:
        """Record that the explanation was posted; only the first post counts."""
        self._db.execute(
            "UPDATE attempts SET explained_on = ?, explained_server = ?"
            " WHERE id = ? AND member_id = ? AND explained_on IS NULL",
            (self.today(member_id, now).isoformat(), server_id, attempt_id, member_id),
        )

    def written(
        self, member_id: int, problem: int, before: int | None = None
    ) -> list[Written]:
        """What the member wrote about a problem, newest first."""
        rows = self._db.execute(
            "SELECT id, note, approach, time_complexity, space_complexity"
            " FROM attempts WHERE member_id = ? AND problem = ?"
            " AND (? IS NULL OR id < ?)"
            " AND (note IS NOT NULL OR approach IS NOT NULL) ORDER BY id DESC",
            (member_id, problem, before, before),
        ).fetchall()
        return [Written(self.attempt(id), *texts) for id, *texts in rows]

    def history(self, member_id: int) -> list[Attempt]:
        """Every attempt, oldest first."""
        return self._select("WHERE member_id = ? ORDER BY id", (member_id,))

    def levels(self, member_id: int) -> dict[int, Level]:
        levels: dict[int, Level] = {}
        for attempt in self.history(member_id):
            levels[attempt.problem] = advance(levels.get(attempt.problem), attempt)
        return levels

    def studied_today(self, member_id: int, now: datetime) -> bool:
        day = self.today(member_id, now).isoformat()
        return (
            self._db.execute(
                "SELECT 1 FROM attempts WHERE member_id = ? AND local_date = ?"
                " UNION SELECT 1 FROM design_sessions"
                " WHERE member_id = ? AND local_date = ?",
                (member_id, day, member_id, day),
            ).fetchone()
            is not None
        )

    def ensure_member(self, member_id: int, default_tz: str) -> None:
        """Give a member who has no timezone yet the default one."""
        self._db.execute(
            "INSERT OR IGNORE INTO members (member_id, timezone) VALUES (?, ?)",
            (member_id, default_tz),
        )

    def server_members(self, server_id: int) -> list[int]:
        """Everyone with a record made in this server."""
        rows = self._db.execute(
            "SELECT member_id FROM attempts WHERE server_id = ? OR explained_server = ?"
            " UNION SELECT member_id FROM design_sessions WHERE server_id = ?",
            (server_id, server_id, server_id),
        )
        return [member_id for (member_id,) in rows]

    def design_days(self, member_id: int, server_id: int) -> set[date]:
        rows = self._db.execute(
            "SELECT local_date FROM design_sessions"
            " WHERE member_id = ? AND server_id = ?",
            (member_id, server_id),
        )
        return {date.fromisoformat(day) for (day,) in rows}

    def explained(self, member_id: int, server_id: int) -> list[tuple[int, date]]:
        """The problems explained in a server, and when, oldest first."""
        rows = self._db.execute(
            "SELECT problem, explained_on FROM attempts WHERE member_id = ?"
            " AND explained_server = ? ORDER BY explained_on",
            (member_id, server_id),
        )
        return [(problem, date.fromisoformat(day)) for problem, day in rows]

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
        today = self.today(member_id, now)
        return sorted(
            (d for d in self._schedule(member_id) if d.due <= today),
            key=lambda d: (d.due, d.problem),
        )

    def next_due(self, member_id: int, now: datetime) -> date | None:
        """The earliest due date after today, if there is one."""
        today = self.today(member_id, now)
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
        yesterday = self.today(member_id, now) - timedelta(days=1)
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
        self.ensure_member(member_id, default_tz)
        return self.today(member_id, now)

    def today(self, member_id: int, now: datetime) -> date:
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

    def _due_after(self, attempt: Attempt) -> date:
        history = self._select(
            "WHERE member_id = ? AND problem = ? ORDER BY id",
            (attempt.member_id, attempt.problem),
        )
        return _replay(history).due

    def _schedule(self, member_id: int) -> list[DueProblem]:
        levels = self.levels(member_id)
        return [DueProblem(problem, level.due) for problem, level in levels.items()]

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
