import random
import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pytest

from sierra import open_database
from studybot.daily import Daily, Pending, Posted
from studybot.problems import Problem, ProblemBank

D = date(2026, 1, 10)
S = 1  # server
C = 100  # channel
NINE = time(9, 0)


def problem(number, difficulty=1, premium=False, problem_set="algorithms"):
    return Problem(
        number, f"P{number}", f"p{number}", problem_set, difficulty, premium
    )


BANK = ProblemBank(
    [
        problem(1),
        problem(2),
        problem(3),
        problem(4, difficulty=3),
        problem(5, premium=True),
    ]
)


def at(day, hour, minute=0):
    start = datetime(2026, 1, 10, hour, minute, tzinfo=timezone.utc)
    return start + timedelta(days=day)


def utc(month, day, hour, minute=0):
    return datetime(2026, month, day, hour, minute, tzinfo=timezone.utc)


def post(daily, now, message_id=1000):
    """Post the single pending item, as the bot would."""
    [item] = daily.pending(now)
    daily.mark_posted(item.server_id, item.day, item.channel_id, message_id)
    return item


@pytest.fixture
def db():
    connection = sqlite3.connect(":memory:", isolation_level=None)
    yield connection
    connection.close()


@pytest.fixture
def daily(db):
    return Daily(db, BANK, random.Random(0))


def test_not_before_time(daily):
    daily.configure(S, C, NINE, "UTC")
    assert daily.pending(at(0, 8, 59)) == []
    [item] = daily.pending(at(0, 9))
    assert item == Pending(S, C, D, item.problem)
    assert item.problem in {1, 2, 3}


def test_once_per_day(daily):
    daily.configure(S, C, NINE, "UTC")
    post(daily, at(0, 9))
    assert daily.pending(at(0, 23)) == []
    [item] = daily.pending(at(1, 9))
    assert item.day == D + timedelta(days=1)


def test_retry_same_problem(db, daily):
    daily.configure(S, C, NINE, "UTC")
    first = daily.pending(at(0, 9))
    assert [daily.pending(at(0, 9, minute)) for minute in range(1, 20)] == [first] * 19
    restarted = Daily(db, BANK, random.Random(1))
    assert restarted.pending(at(0, 23)) == first


def test_missed_day_skipped(daily):
    daily.configure(S, C, NINE, "UTC")
    daily.pending(at(0, 9))
    [item] = daily.pending(at(1, 9))
    assert item.day == D + timedelta(days=1)
    daily.mark_posted(S, item.day, C, 1000)
    assert daily.pending(at(1, 23)) == []


def test_reconfigure_unsent_uses_new_channel(daily):
    daily.configure(S, C, NINE, "UTC")
    [before] = daily.pending(at(0, 9))
    daily.configure(S, C + 1, NINE, "UTC")
    assert daily.pending(at(0, 10)) == [Pending(S, C + 1, D, before.problem)]


@pytest.mark.parametrize("seed", range(10))
def test_no_repeat_then_reset(db, seed):
    daily = Daily(db, BANK, random.Random(seed))
    daily.configure(S, C, NINE, "UTC")
    posted = [post(daily, at(day, 9), 1000 + day).problem for day in range(3)]
    assert sorted(posted) == [1, 2, 3]
    assert post(daily, at(3, 9), 1003).problem in {1, 2, 3}


def test_each_server_has_its_own_history(db):
    daily = Daily(db, ProblemBank([problem(1), problem(2)]), random.Random(0))
    daily.configure(S, C, NINE, "UTC")
    first = post(daily, at(0, 9)).problem
    daily.configure(S + 1, C + 1, NINE, "UTC")
    # left unsent, so the second server keeps no history of its own
    offered = set()
    for day in range(1, 21):
        [mine, theirs] = daily.pending(at(day, 9))
        assert mine.problem != first
        offered.add(theirs.problem)
    assert offered == {1, 2}


def test_unsent_claim_is_not_excluded(db):
    two = ProblemBank([problem(1), problem(2)])
    daily = Daily(db, two, random.Random(0))
    daily.configure(S, C, NINE, "UTC")
    first = post(daily, at(0, 9)).problem
    offered = [daily.pending(at(day, 9))[0].problem for day in range(1, 21)]
    assert offered == [3 - first] * 20


def test_picks_only_free_easy_or_medium_algorithms(db):
    bank = ProblemBank(
        [
            problem(1, difficulty=2),
            problem(2, difficulty=3),
            problem(3, premium=True),
            problem(4, problem_set="database"),
        ]
    )
    daily = Daily(db, bank, random.Random(0))
    daily.configure(S, C, NINE, "UTC")
    picked = [post(daily, at(day, 9), 1000 + day).problem for day in range(10)]
    assert picked == [1] * 10


def test_nothing_eligible_skips_server(db):
    daily = Daily(db, ProblemBank([problem(1, difficulty=3)]), random.Random(0))
    daily.configure(S, C, NINE, "UTC")
    assert daily.pending(at(0, 9)) == []
    # nothing was claimed, so a refreshed bank can still serve the same day
    refreshed = Daily(db, BANK, random.Random(0))
    assert [item.day for item in refreshed.pending(at(0, 10))] == [D]


def test_moving_west_no_repost(daily):
    daily.configure(S, C, NINE, "Pacific/Auckland")
    posted = post(daily, utc(1, 9, 21))  # 10 January, 10:00 in Auckland
    assert posted.day == D
    daily.configure(S, C, NINE, "America/Los_Angeles")
    assert daily.pending(utc(1, 9, 21)) == []  # 9 January, 13:00
    assert daily.pending(utc(1, 10, 18)) == []  # 10 January, 10:00
    [item] = daily.pending(utc(1, 11, 18))
    assert item.day == D + timedelta(days=1)


def test_dst_gap(daily):
    daily.configure(S, C, time(2, 30), "America/Chicago")
    assert daily.pending(utc(3, 8, 7, 59)) == []  # 01:59 CST
    [item] = daily.pending(utc(3, 8, 8))  # 03:00 CDT
    assert item.day == date(2026, 3, 8)


def test_dst_repeat(daily):
    daily.configure(S, C, time(1, 30), "America/Chicago")
    posted = post(daily, utc(11, 1, 6, 30))  # 01:30 CDT
    assert posted.day == date(2026, 11, 1)
    assert daily.pending(utc(11, 1, 7, 30)) == []  # 01:30 CST


def test_latest_and_next_post(daily):
    daily.configure(S, C, NINE, "UTC")
    assert daily.latest(S) is None
    assert daily.next_post(S, at(0, 8)) == at(0, 9)
    assert daily.next_post(S, at(0, 10)) == at(0, 10)  # due now
    item = post(daily, at(0, 10), 1000)
    assert daily.latest(S) == Posted(D, item.problem, C, 1000)
    assert daily.next_post(S, at(0, 8)) == at(1, 9)
    assert daily.next_post(S, at(0, 11)) == at(1, 9)


def test_latest_is_the_newest_posted_day(daily):
    daily.configure(S, C, NINE, "UTC")
    post(daily, at(0, 9), 1000)
    second = post(daily, at(1, 9), 1001)
    daily.configure(S, C + 1, NINE, "UTC")
    daily.pending(at(2, 9))  # claimed, never sent
    assert daily.latest(S) == Posted(second.day, second.problem, C, 1001)
    assert daily.latest(S + 1) is None
    assert daily.next_post(S, at(2, 10)) == at(2, 10)
    # a day missed while offline is not caught up
    assert daily.next_post(S, at(3, 8)) == at(3, 9)


def test_next_post_is_in_server_timezone(daily):
    zone = ZoneInfo("Pacific/Auckland")
    daily.configure(S, C, NINE, "Pacific/Auckland")
    upcoming = daily.next_post(S, utc(1, 9, 12))  # 10 January, 01:00
    assert upcoming == utc(1, 9, 20)
    assert upcoming.tzinfo == zone
    due = daily.next_post(S, utc(1, 9, 21))
    assert due == utc(1, 9, 21)
    assert due.tzinfo == zone


def test_next_post_after_moving_west(daily):
    daily.configure(S, C, NINE, "Pacific/Auckland")
    post(daily, utc(1, 9, 21))
    daily.configure(S, C, NINE, "America/Los_Angeles")
    # 9 January locally, but the 10th is already posted
    assert daily.next_post(S, utc(1, 9, 15)) == utc(1, 11, 17)


@pytest.mark.parametrize(
    "now",
    [
        utc(11, 1, 5, 15),  # 00:15 CDT, before the repeated hour
        utc(11, 1, 6, 15),  # 01:15 CDT, first pass
        utc(11, 1, 7, 15),  # 01:15 CST, second pass
    ],
)
def test_next_post_in_repeated_hour_is_ahead(daily, now):
    daily.configure(S, C, time(1, 30), "America/Chicago")
    first, second = utc(11, 1, 6, 30), utc(11, 1, 7, 30)
    # == between zones is always False for an ambiguous time, so convert first
    upcoming = daily.next_post(S, now).astimezone(timezone.utc)
    assert upcoming == (first if now < first else second)


# "Europe" is a directory in the timezone data, which fails differently by platform
@pytest.mark.parametrize(
    "name",
    [
        "Mars/Base",
        "../etc",
        "",
        "Europe",
        pytest.param("Mars/Base" * 500, id="long-slashes"),  # recurses in ZoneInfo
    ],
)
def test_bad_timezone(daily, name):
    with pytest.raises(ValueError):
        daily.configure(S, C, NINE, name)
    assert daily.server_timezone(S) is None
    daily.configure(S, C, NINE, "Pacific/Auckland")
    with pytest.raises(ValueError):
        daily.configure(S, C + 1, time(10, 0), name)
    assert daily.server_timezone(S) == "Pacific/Auckland"
    [item] = daily.pending(utc(1, 9, 21))
    assert item.channel_id == C


def test_unresolvable_zone_skips_only_that_server(daily, monkeypatch, caplog):
    daily.configure(S, C, NINE, "Europe/London")
    daily.configure(S + 1, C + 1, NINE, "UTC")

    def resolve(name):  # as if the timezone data had lost the first zone
        if name == "Europe/London":
            raise ZoneInfoNotFoundError(name)
        return ZoneInfo(name)

    monkeypatch.setattr("studybot.daily.ZoneInfo", resolve)

    assert [item.server_id for item in daily.pending(at(0, 9))] == [S + 1]
    assert f"server {S}" in caplog.text
    assert "Europe/London" in caplog.text


def test_unconfigured_server(daily):
    assert daily.server_timezone(S) is None
    assert daily.latest(S) is None
    assert daily.next_post(S, at(0, 9)) is None
    assert daily.pending(at(0, 9)) == []


def test_survives_reopen(tmp_path):
    path = tmp_path / "daily.db"
    db = open_database(path)
    daily = Daily(db, BANK, random.Random(0))
    daily.configure(S, C, NINE, "UTC")
    post(daily, at(0, 9))
    unsent = daily.pending(at(1, 9))
    posted = daily.latest(S)
    db.close()
    db = open_database(path)
    try:
        daily = Daily(db, BANK, random.Random(1))
        assert daily.server_timezone(S) == "UTC"
        assert daily.latest(S) == posted
        assert daily.pending(at(1, 10)) == unsent
    finally:
        db.close()
