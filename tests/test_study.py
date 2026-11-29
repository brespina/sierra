import sqlite3
from datetime import date, datetime, timedelta, timezone

import pytest

from sierra import open_database
from studybot.study import Result, Streak, Study

D = date(2026, 1, 1)
M = 1


def at(day, hour=12):
    return datetime(2026, 1, 1, hour, tzinfo=timezone.utc) + timedelta(days=day)


def after(days):
    return D + timedelta(days=days)


def log(s, day, result, problem=1):
    return s.log_attempt(M, 10, problem, result, at(day))[1]


@pytest.fixture
def study():
    db = sqlite3.connect(":memory:", isolation_level=None)
    yield Study(db)
    db.close()


def test_first_attempt(study):
    assert log(study, 0, Result.SOLVED, problem=1) == after(7)
    assert log(study, 0, Result.STRUGGLED, problem=2) == after(3)
    assert log(study, 0, Result.FAILED, problem=3) == after(1)


def test_ladder_caps_at_60(study):
    dues = [log(study, day, Result.SOLVED) for day in (0, 7, 21, 51, 111, 171)]
    assert dues == [after(n) for n in (7, 21, 51, 111, 171, 231)]


def test_struggle_after_failure(study):
    log(study, 0, Result.FAILED)
    assert log(study, 1, Result.STRUGGLED) == after(4)


def test_struggle_steps_down(study):
    log(study, 0, Result.SOLVED)
    log(study, 7, Result.SOLVED)
    assert log(study, 21, Result.STRUGGLED) == after(28)


def test_struggle_floor(study):
    log(study, 0, Result.STRUGGLED)
    assert log(study, 3, Result.STRUGGLED) == after(6)


def test_fail_resets(study):
    log(study, 0, Result.SOLVED)
    assert log(study, 7, Result.FAILED) == after(8)


def test_early_solve_ignored(study):
    assert log(study, 0, Result.SOLVED) == after(7)
    assert log(study, 2, Result.SOLVED) == after(7)


def test_early_fail_applies(study):
    log(study, 0, Result.SOLVED)
    assert log(study, 2, Result.FAILED) == after(3)


def test_due_order(study):
    log(study, 1, Result.FAILED, problem=1)
    log(study, 0, Result.FAILED, problem=2)
    assert [d.problem for d in study.due(M, at(5))] == [2, 1]
    assert study.due(M, at(0)) == []
    assert study.next_due(M, at(0)) == after(1)


def test_undo_latest_only(study):
    first, _ = study.log_attempt(M, 10, 1, Result.SOLVED, at(0))
    second, _ = study.log_attempt(M, 10, 1, Result.FAILED, at(2))
    other, _ = study.log_attempt(2, 10, 1, Result.SOLVED, at(2))
    assert study.undo(M, first.id) is False
    assert study.undo(M, other.id) is False
    assert study.undo(2, second.id) is False
    assert study.next_due(M, at(0)) == after(3)
    assert study.undo(M, second.id) is True
    assert study.next_due(M, at(0)) == after(7)
    assert study.last_attempt(M) == first
    assert study.last_attempt(2) == other


def test_undo_ignored_early_solve(study):
    log(study, 0, Result.SOLVED)
    second, _ = study.log_attempt(M, 10, 1, Result.SOLVED, at(2))
    assert study.undo(M, second.id)
    assert study.due(M, at(7))[0].due == after(7)


def test_undone_id_not_reused(study):
    first, _ = study.log_attempt(M, 10, 1, Result.SOLVED, at(0))
    assert study.attempt(first.id) == first
    study.undo(M, first.id)
    second, _ = study.log_attempt(M, 10, 2, Result.SOLVED, at(0))
    assert study.attempt(first.id) is None
    assert second.id != first.id


def test_history_follows_member(study):
    study.log_attempt(M, 10, 1, Result.FAILED, at(0))
    study.log_attempt(M, 20, 2, Result.FAILED, at(0))
    assert [d.problem for d in study.due(M, at(1))] == [1, 2]


def test_default_timezone_sticks(study):
    first, _ = study.log_attempt(
        M, 10, 1, Result.SOLVED, at(0, 20), default_tz="Pacific/Auckland"
    )
    later, _ = study.log_attempt(M, 20, 2, Result.SOLVED, at(1, 20), default_tz="UTC")
    assert first.local_date == after(1)
    assert later.local_date == after(2)
    assert study.timezone(M) == "Pacific/Auckland"
    assert study.timezone(2) == "UTC"


def test_due_uses_member_timezone(study):
    study.log_attempt(
        M, 10, 1, Result.FAILED, at(0, 20), default_tz="Pacific/Auckland"
    )  # local D+1, so due D+2, which starts at 11:00 UTC on D+1
    assert study.due(M, at(1, 10)) == []
    assert study.next_due(M, at(1, 10)) == after(2)
    assert [d.problem for d in study.due(M, at(1, 12))] == [1]
    assert study.next_due(M, at(1, 12)) is None


def test_timezone_change_keeps_history(study):
    logged, _ = study.log_attempt(M, 10, 1, Result.SOLVED, at(0, 20))
    study.set_timezone(M, "Pacific/Auckland")
    assert study.timezone(M) == "Pacific/Auckland"
    assert study.attempt(logged.id).local_date == D


def test_timezone_set_before_first_record_wins(study):
    study.set_timezone(M, "Pacific/Auckland")
    logged, _ = study.log_attempt(M, 10, 1, Result.SOLVED, at(0, 20), default_tz="UTC")
    assert logged.local_date == after(1)


# "Europe" is a directory in the timezone data, which fails differently by platform
BAD_ZONES = [
    "Mars/Base",
    "../etc",
    "",
    "Europe",
    pytest.param("Mars/Base" * 500, id="long-slashes"),  # recurses in ZoneInfo
]


@pytest.mark.parametrize("name", BAD_ZONES)
def test_bad_timezone(study, name):
    study.set_timezone(M, "Pacific/Auckland")
    with pytest.raises(ValueError):
        study.set_timezone(M, name)
    assert study.timezone(M) == "Pacific/Auckland"


@pytest.mark.parametrize("name", BAD_ZONES)
def test_bad_default_timezone_records_nothing(study, name):
    with pytest.raises(ValueError):
        study.log_attempt(M, 10, 1, Result.SOLVED, at(0), default_tz=name)
    assert study.last_attempt(M) is None
    assert study.timezone(M) == "UTC"
    assert log(study, 0, Result.SOLVED) == after(7)


def test_streak(study):
    assert study.streak(M, at(0)) == Streak(0, 0)
    log(study, 0, Result.SOLVED, problem=1)
    log(study, 1, Result.FAILED, problem=2)
    log(study, 2, Result.SOLVED, problem=3)
    log(study, 2, Result.SOLVED, problem=4)
    assert study.streak(M, at(2)) == Streak(3, 3)
    assert study.streak(M, at(3)) == Streak(3, 3)
    assert study.streak(M, at(4)) == Streak(0, 3)
    log(study, 6, Result.SOLVED, problem=5)
    assert study.streak(M, at(6)) == Streak(1, 3)


def test_streak_after_moving_west(study):
    study.log_attempt(
        M, 10, 1, Result.SOLVED, at(0, 20), default_tz="Pacific/Auckland"
    )
    study.set_timezone(M, "America/Los_Angeles")
    assert study.streak(M, at(0, 21)).current == 1


def test_design_replaces_same_day(study):
    study.record_design(M, 10, "url-shortener", {0}, at(0))
    study.record_design(M, 20, "url-shortener", {0, 1}, at(0, 18))
    assert study.design_covered(M, "url-shortener") == [{0, 1}]
    study.record_design(M, 10, "url-shortener", set(), at(1))
    assert study.design_covered(M, "url-shortener") == [{0, 1}, set()]


def test_designs_are_kept_per_member_and_prompt(study):
    study.record_design(M, 10, "url-shortener", {0}, at(0))
    study.record_design(M, None, "chat", {1}, at(0))
    study.record_design(2, 10, "url-shortener", {2}, at(0))
    assert study.designs_done(M) == {"url-shortener", "chat"}
    assert study.designs_done(3) == set()
    assert study.design_covered(M, "url-shortener") == [{0}]
    assert study.design_covered(M, "chat") == [{1}]


def test_design_default_timezone(study):
    with pytest.raises(ValueError):
        study.record_design(M, 10, "chat", {0}, at(0), default_tz="Mars/Base")
    assert study.designs_done(M) == set()
    study.record_design(M, 10, "chat", {0}, at(0, 20), default_tz="Pacific/Auckland")
    assert study.timezone(M) == "Pacific/Auckland"
    # same local day in Auckland (D+1), although the UTC date has moved on
    study.record_design(M, 10, "chat", {1}, at(1, 5))
    assert study.design_covered(M, "chat") == [{1}]


def test_streak_counts_design_sessions(study):
    study.record_design(M, 10, "chat", set(), at(0))
    assert study.streak(M, at(0)) == Streak(1, 1)
    log(study, 1, Result.SOLVED)
    study.record_design(M, 10, "chat", set(), at(1))
    study.record_design(M, 10, "chat", set(), at(2))
    assert study.streak(M, at(2)) == Streak(3, 3)


def test_survives_reopen(tmp_path):
    path = tmp_path / "study.db"
    db = open_database(path)
    logged, _ = Study(db).log_attempt(M, 10, 1, Result.SOLVED, at(0))
    db.close()
    db = open_database(path)
    try:
        assert Study(db).last_attempt(M) == logged
    finally:
        db.close()
