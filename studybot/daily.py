"""The Daily Problem: each server's settings and one claimed problem per local day.

Every `now` is an aware UTC datetime supplied by the caller.
"""

import logging
import random
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from studybot.problems import Problem, ProblemBank

SCHEMA = """
CREATE TABLE IF NOT EXISTS daily_settings (
    server_id INTEGER PRIMARY KEY,
    channel_id INTEGER NOT NULL,
    post_time TEXT NOT NULL,
    timezone TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS daily_posts (
    server_id INTEGER NOT NULL,
    day TEXT NOT NULL,
    problem INTEGER NOT NULL,
    channel_id INTEGER,  -- NULL, like message_id, until the post is sent
    message_id INTEGER,
    PRIMARY KEY (server_id, day)
);
"""

log = logging.getLogger(__name__)


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    # OSError: the name is a directory or otherwise not a readable zone file
    # RecursionError: a long name full of slashes
    except (ZoneInfoNotFoundError, ValueError, OSError, RecursionError) as error:
        raise ValueError(f"unknown timezone: {name!r}") from error


def _is_due(local: datetime, post_time: time, newest: date | None) -> bool:
    """Wall-clock times are compared, which covers skipped and repeated DST hours."""
    return local.time() >= post_time and (newest is None or newest < local.date())


@dataclass(frozen=True)
class Pending:
    server_id: int
    channel_id: int
    day: date
    problem: int


@dataclass(frozen=True)
class Posted:
    day: date
    problem: int
    channel_id: int
    message_id: int


class Daily:
    def __init__(self, db: sqlite3.Connection, bank: ProblemBank, rng: random.Random):
        self._db = db
        self._bank = bank
        self._rng = rng
        db.executescript(SCHEMA)

    def configure(
        self, server_id: int, channel_id: int, post_time: time, tz: str
    ) -> None:
        """Set where and when the server's daily problem posts.

        Raises ValueError for an unknown timezone name.
        """
        _zone(tz)
        self._db.execute(
            "INSERT INTO daily_settings (server_id, channel_id, post_time, timezone)"
            " VALUES (?, ?, ?, ?)"
            " ON CONFLICT (server_id) DO UPDATE SET"
            " channel_id = excluded.channel_id,"
            " post_time = excluded.post_time,"
            " timezone = excluded.timezone",
            (server_id, channel_id, post_time.isoformat(), tz),
        )

    def server_timezone(self, server_id: int) -> str | None:
        row = self._db.execute(
            "SELECT timezone FROM daily_settings WHERE server_id = ?", (server_id,)
        ).fetchone()
        return row[0] if row else None

    def local_day(self, server_id: int, now: datetime) -> date | None:
        """Today in the server's timezone, or None before it is set up."""
        tz = self.server_timezone(server_id)
        return now.astimezone(_zone(tz)).date() if tz else None

    def pending(self, now: datetime) -> list[Pending]:
        """The due, unsent daily problems, one per server at most."""
        rows = self._db.execute(
            "SELECT server_id, channel_id, post_time, timezone"
            " FROM daily_settings ORDER BY server_id"
        ).fetchall()
        found = []
        for server_id, channel_id, post_time, tz in rows:
            try:
                local = now.astimezone(_zone(tz))
            except ValueError as error:  # it resolved when it was configured
                log.error("No daily problem for server %s: %s", server_id, error)
                continue
            newest = self._newest_posted_day(server_id)
            if not _is_due(local, time.fromisoformat(post_time), newest):
                continue
            problem = self._claim(server_id, local.date())
            if problem is None:
                continue
            found.append(Pending(server_id, channel_id, local.date(), problem))
        return found

    def mark_posted(
        self, server_id: int, day: date, channel_id: int, message_id: int
    ) -> None:
        """Record that the claimed problem for `day` was sent."""
        self._db.execute(
            "UPDATE daily_posts SET channel_id = ?, message_id = ?"
            " WHERE server_id = ? AND day = ?",
            (channel_id, message_id, server_id, day.isoformat()),
        )

    def latest(self, server_id: int) -> Posted | None:
        """The posted daily problem with the newest day."""
        row = self._db.execute(
            "SELECT day, problem, channel_id, message_id FROM daily_posts"
            " WHERE server_id = ? AND message_id IS NOT NULL"
            " ORDER BY day DESC LIMIT 1",
            (server_id,),
        ).fetchone()
        if row is None:
            return None
        day, problem, channel_id, message_id = row
        return Posted(date.fromisoformat(day), problem, channel_id, message_id)

    def next_post(self, server_id: int, now: datetime) -> datetime | None:
        """When the next post is due, in the server's timezone; `now` if already."""
        row = self._db.execute(
            "SELECT post_time, timezone FROM daily_settings WHERE server_id = ?",
            (server_id,),
        ).fetchone()
        if row is None:
            return None
        post_time = time.fromisoformat(row[0])
        local = now.astimezone(_zone(row[1]))
        newest = self._newest_posted_day(server_id)
        if _is_due(local, post_time, newest):
            return local
        day = local.date()
        if newest is None or newest < day:
            # in a repeated hour, fold names the occurrence that is still ahead
            return datetime.combine(
                day, post_time.replace(fold=local.fold), local.tzinfo
            )
        return datetime.combine(newest + timedelta(days=1), post_time, local.tzinfo)

    def _claim(self, server_id: int, day: date) -> int | None:
        """The problem held for this server's day, picking one on the first call."""
        key = (server_id, day.isoformat())
        row = self._db.execute(
            "SELECT problem FROM daily_posts WHERE server_id = ? AND day = ?", key
        ).fetchone()
        if row:
            return row[0]
        posted = {
            problem
            for (problem,) in self._db.execute(
                "SELECT problem FROM daily_posts"
                " WHERE server_id = ? AND message_id IS NOT NULL",
                (server_id,),
            )
        }
        picked = self._pick(posted) or self._pick(set())
        if picked is None:
            return None
        self._db.execute(
            "INSERT INTO daily_posts (server_id, day, problem) VALUES (?, ?, ?)",
            (*key, picked.number),
        )
        return picked.number

    def _pick(self, exclude: set[int]) -> Problem | None:
        return self._bank.pick(
            self._rng,
            problem_set="algorithms",
            difficulties={1, 2},
            exclude=exclude,
        )

    def _newest_posted_day(self, server_id: int) -> date | None:
        posted = self.latest(server_id)
        return posted.day if posted else None
