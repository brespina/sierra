import json
import random
import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import pytest

from sierra import backup_before_upgrade, open_database
from studybot import backup
from studybot.path import Pattern, StudyPath
from studybot.problems import ProblemBank
from studybot.progress import Progress, Rank, rank
from studybot.reminders import Reminders
from studybot.study import Level, Result, Study, needs_upgrade

BANK = ProblemBank.load(Path("question_bank"))
PATH_FILE = Path("path_bank/path.json")
ME, SERVER = 7, 1
MONDAY = datetime(2026, 11, 2, 12, tzinfo=timezone.utc)
S, T, F = Result.SOLVED, Result.STRUGGLED, Result.FAILED

V1_SCHEMA = """
CREATE TABLE attempts (id INTEGER PRIMARY KEY AUTOINCREMENT, member_id INTEGER NOT NULL,
  server_id INTEGER, problem INTEGER NOT NULL, result TEXT NOT NULL,
  local_date TEXT NOT NULL);
INSERT INTO attempts VALUES (1, 7, 1, 1, 'solved', '2026-11-01');
"""


def make_study():
    return Study(sqlite3.connect(":memory:", isolation_level=None))


def make_progress(study, path=None):
    path = path or StudyPath.load(PATH_FILE)
    return Progress(study, path, BANK, random.Random(0))


def add(study, problem, result=S, day=0, member=ME, server=SERVER):
    now = MONDAY + timedelta(days=day)
    return study.log_attempt(member, server, problem, result, now)[0]


def test_every_path_problem_is_free_known_and_listed_once():
    seen = []
    for entry in json.loads(PATH_FILE.read_text(encoding="utf-8")):
        assert all(entry[key] for key in ("cue", "idea", "pitfalls", "problems"))
        for text in entry["problems"]:
            number, title = text.split(" ", 1)
            problem = BANK.find(int(number))
            assert (problem.title, problem.premium) == (title, False)
            assert problem.problem_set == "algorithms"
            seen.append(problem.number)
    assert len(seen) == len(set(seen)) == 102


# --- upgrading


def test_v1_database_is_upgraded_in_place_and_reopens(tmp_path):
    path = tmp_path / "sierra.db"
    db = open_database(path)
    db.executescript(V1_SCHEMA)
    assert needs_upgrade(db)

    backup_before_upgrade(db)
    Study(db)
    study = Study(db)

    assert not needs_upgrade(db)
    assert study.attempt(1).local_date == date(2026, 11, 1)
    assert study.set_note(ME, 1, "kept")
    [saved] = (tmp_path / "backups").glob("before-upgrade-*.db")
    copy = sqlite3.connect(saved)
    assert needs_upgrade(copy)
    assert copy.execute("SELECT COUNT(*) FROM attempts").fetchone() == (1,)
    copy.close()
    db.close()


def test_new_and_current_databases_need_no_upgrade(tmp_path):
    db = open_database(tmp_path / "sierra.db")
    backup_before_upgrade(db)
    Study(db)
    backup_before_upgrade(db)
    assert not (tmp_path / "backups").exists()
    db.close()


# --- taps


def tap(study, result, seconds=0, problem=1):
    now = MONDAY + timedelta(seconds=seconds)
    return study.tap(ME, SERVER, problem, result, now)


def test_repeated_tap_is_ignored():
    study = make_study()
    first, _, _ = tap(study, S)
    again, _, outcome = tap(study, S, 60)
    assert (again.id, outcome) == (first.id, "same")
    assert len(study.history(ME)) == 1


def test_different_tap_corrects_the_attempt():
    study = make_study()
    tap(study, F)
    attempt, due, outcome = tap(study, S, 30)
    assert (attempt.result, outcome) == (S, "changed")
    assert due == date(2026, 11, 9)
    assert [a.result for a in study.history(ME)] == [S]


def test_tap_after_the_window_is_a_new_attempt():
    study = make_study()
    tap(study, F)
    assert tap(study, S, 61)[2] == "new"


def test_tap_corrects_even_after_another_problem():
    study = make_study()
    tap(study, F)
    tap(study, F, problem=2)
    assert tap(study, S, 10)[2] == "changed"
    assert [a.result for a in study.history(ME)] == [S, F]


def test_explained_attempt_is_not_changed():
    study = make_study()
    attempt, _, _ = tap(study, S)
    study.save_explanation(ME, attempt.id, "a", "b", "c")
    assert tap(study, F, 10)[2] == "new"
    assert study.attempt(attempt.id).result is S


def test_v1_attempt_never_matches_a_tap():
    db = sqlite3.connect(":memory:", isolation_level=None)
    db.executescript(V1_SCHEMA)
    assert tap(Study(db), S)[2] == "new"


# --- notes and explanations


def test_written_is_newest_first_and_only_from_earlier_attempts():
    study = make_study()
    first, second, third = (add(study, 1, day=d) for d in range(3))
    study.set_note(ME, first.id, "  one ")
    study.save_explanation(ME, second.id, "map", "O(n)", "O(1)")
    study.set_note(ME, third.id, "three")

    assert [w.attempt.id for w in study.written(ME, 1)] == [3, 2, 1]
    earlier = study.written(ME, 1, before=third.id)
    assert [(w.note, w.approach) for w in earlier] == [(None, "map"), ("one", None)]
    assert study.written(ME + 1, 1) == []


def test_note_can_be_cleared_and_is_the_members_own():
    study = make_study()
    attempt = add(study, 1)
    assert not study.set_note(ME + 1, attempt.id, "mine now")
    assert study.set_note(ME, attempt.id, "x")
    assert study.set_note(ME, attempt.id, "  ")
    assert study.written(ME, 1) == []


def test_undo_removes_what_was_written():
    study = make_study()
    attempt = add(study, 1)
    study.set_note(ME, attempt.id, "x")
    study.undo(ME, attempt.id)
    assert study.written(ME, 1) == []
    assert not study.set_note(ME, attempt.id, "y")


def test_only_the_first_post_of_an_explanation_counts():
    study = make_study()
    attempt = add(study, 1)
    study.mark_explained(ME, attempt.id, SERVER, MONDAY)
    study.mark_explained(ME, attempt.id, 2, MONDAY + timedelta(days=8))
    assert study.explained(ME, SERVER) == [(1, date(2026, 11, 2))]
    assert study.explained(ME, 2) == []


# --- ranks


@pytest.mark.parametrize(
    "steps, expected",
    [
        ([], Rank.NEW),
        ([0], Rank.LEARNING),
        ([5] * 4, Rank.LEARNING),
        ([2] * 5, Rank.FAMILIAR),
        ([4] * 6 + [3] * 4, Rank.FAMILIAR),
        ([4] * 7, Rank.SOLID),
    ],
)
def test_rank_comes_from_the_review_ladder(steps, expected):
    pattern = Pattern("p", "P", "", "", "", tuple(range(1, 11)))
    levels = {n: Level(step, date.min) for n, step in enumerate(steps, 1)}
    assert rank(pattern, levels) is expected


# --- what next


def test_next_on_path_is_the_first_problem_never_attempted():
    study = make_study()
    progress = make_progress(study)
    assert progress.next_on_path(ME).number == 217
    add(study, 217, F)
    assert progress.next_on_path(ME).number == 242


def test_practice_prefers_due_then_weak_pattern_then_path():
    study = make_study()
    progress = make_progress(study)
    assert progress.practice_pick(ME, MONDAY).number == 217

    add(study, 217, S)
    add(study, 125, F)  # the weaker pattern
    assert progress.practice_pick(ME, MONDAY).number == 283
    tomorrow = MONDAY + timedelta(days=1)
    assert progress.practice_pick(ME, tomorrow).number == 125


def test_practice_leaves_the_path_when_it_is_finished():
    study = make_study()
    path = StudyPath([Pattern("p", "P", "", "", "", (1,))])
    add(study, 1)
    problem = make_progress(study, path).practice_pick(ME, MONDAY)
    assert problem.number != 1
    assert not problem.premium and problem.difficulty in (1, 2)


# --- reviews and badges


def test_only_due_reviews_count_toward_the_success_rate():
    study = make_study()
    add(study, 1, F)
    add(study, 1, S)  # same day, so not due
    add(study, 1, S, day=1)
    add(study, 1, F, day=4)
    reviews = make_progress(study).reviews(ME)
    assert (reviews.solved, reviews.total) == (1, 2)


def badges(study, path=None, day=0):
    return make_progress(study, path).badges(ME, MONDAY + timedelta(days=day))


def test_no_badges_without_history():
    assert badges(make_study()) == [False] * 5


def test_first_log_and_week_streak():
    study = make_study()
    for day in range(7):
        add(study, 1, day=day)
    assert badges(study, day=100)[:2] == [True, True]


def test_comeback_needs_a_later_day():
    study = make_study()
    add(study, 1, F)
    add(study, 1, S)
    assert not badges(study)[2]
    add(study, 1, S, day=1)
    assert badges(study)[2]


def test_long_memory_needs_thirty_days():
    study = make_study()
    add(study, 1)
    add(study, 1, day=29)
    assert not badges(study)[3]
    add(study, 1, day=59)
    assert badges(study)[3]


def test_solid_badge_survives_a_later_failure():
    study = make_study()
    path = StudyPath([Pattern("p", "P", "", "", "", (1,))])
    for day in (0, 7, 21):
        add(study, 1, day=day)
    assert badges(study, path)[4]
    add(study, 1, F, day=60)
    assert make_progress(study, path).ranks(ME)[0][1] is Rank.LEARNING
    assert badges(study, path)[4]


# --- quest


def quest(study, day=0):
    when = MONDAY.date() + timedelta(days=day)
    return make_progress(study).quest(SERVER, when)


def test_quest_counts_days_due_reviews_and_explanations():
    study = make_study()
    add(study, 1, F, day=-1)  # last week
    attempt = add(study, 1, S)  # a study day and a due review
    study.mark_explained(ME, attempt.id, SERVER, MONDAY)
    found = quest(study)
    assert (found.points, found.contributors) == (3, 1)


def test_repeating_a_problem_earns_nothing_more():
    study = make_study()
    for _ in range(20):
        attempt = add(study, 1)
        study.mark_explained(ME, attempt.id, SERVER, MONDAY)
    assert quest(study).points == 2


def test_each_members_day_is_capped():
    study = make_study()
    for problem in range(1, 11):
        add(study, problem, F, day=-7)
        add(study, problem, S)
    assert quest(study).points == 5


def test_quest_ignores_other_servers_and_direct_messages():
    study = make_study()
    add(study, 1, server=2)
    add(study, 2, server=None)
    assert quest(study).points == 0


def test_quest_counts_design_days_and_ends_on_sunday():
    study = make_study()
    study.record_design(ME, SERVER, "x", set(), MONDAY + timedelta(days=6))
    assert quest(study).points == 1
    assert quest(study, day=7).points == 0


def test_target_grows_with_members_active_last_week():
    study = make_study()
    assert quest(study).target == 10
    for member in range(3):
        add(study, 1, day=-1, member=member)
    assert quest(study).target == 24


@pytest.mark.parametrize("members, shown", [(2, False), (3, True)])
def test_recap_needs_three_members(members, shown):
    study = make_study()
    for member in range(members):
        add(study, 1, member=member)
    text = make_progress(study).recap(SERVER, MONDAY.date() + timedelta(days=7))
    assert (text is not None) == shown
    if shown:
        assert "3/10" in text


# --- reminders


def reminders(at=time(19), due=True):
    study = make_study()
    if due:
        add(study, 1, F, day=-1)
    found = Reminders(study._db, study)
    found.set(ME, at)
    return found


def at(hour, minute=0, day=0):
    return MONDAY.replace(hour=hour, minute=minute) + timedelta(days=day)


def test_reminder_is_claimed_once_a_day():
    found = reminders()
    assert found.claim(at(18, 59)) == []
    assert found.claim(at(19)) == [(ME, 1)]
    assert found.claim(at(19, 1)) == []
    assert found.claim(at(19, day=1)) == [(ME, 1)]


def test_late_start_skips_the_day():
    assert reminders().claim(at(21)) == []


def test_nothing_due_means_no_reminder():
    assert reminders(due=False).claim(at(19)) == []


def test_studying_means_no_reminder():
    found = reminders()
    found._study.record_design(ME, None, "x", set(), at(8))
    assert found.claim(at(19)) == []


def test_reminder_follows_the_members_timezone():
    found = reminders()
    found._study.set_timezone(ME, "America/New_York")
    assert found.claim(at(19)) == []
    assert found.claim(at(0, 30, day=1)) == [(ME, 1)]


def test_turning_it_off_and_on_does_not_repeat_a_day():
    found = reminders()
    found.claim(at(19))
    found.remove(ME)
    found.set(ME, time(19, 30))
    assert found.claim(at(19, 45)) == []


def test_one_bad_timezone_leaves_the_other_reminders():
    found = reminders()
    add(found._study, 1, F, day=-1, member=8)
    found.set(8, time(19))
    found._db.execute("UPDATE members SET timezone = 'No/Where' WHERE member_id = 7")
    assert found.claim(at(19)) == [(8, 1)]


def test_reminder_can_be_removed():
    found = reminders()
    assert found.remove(ME)
    assert not found.remove(ME)
    assert found.claim(at(19)) == []


# --- backups


def test_daily_backup_is_made_once_and_old_ones_are_dropped(tmp_path):
    db = open_database(tmp_path / "sierra.db")
    db.execute("CREATE TABLE t (x)")
    folder = tmp_path / "backups"
    folder.mkdir()
    (folder / "manual.db").write_text("keep me")
    for day in range(9):
        assert backup.daily(tmp_path / "sierra.db", MONDAY + timedelta(days=day))
        assert backup.daily(tmp_path / "sierra.db", MONDAY + timedelta(days=day)) is None
    names = sorted(p.name for p in folder.iterdir())
    assert names[0] == "manual.db"
    assert names[1:] == [f"sierra-2026-11-{d:02}.db" for d in range(4, 11)]
    db.close()


def test_database_in_memory_has_no_backup():
    assert backup.database_path(sqlite3.connect(":memory:")) is None


def test_links_find_the_first_known_problem():
    text = "x https://leetcode.com/problems/nope/ leetcode.com/problems/3sum/solutions?a"
    assert BANK.in_text(text).number == 15
    assert BANK.in_text("no link") is None
