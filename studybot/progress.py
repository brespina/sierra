"""Ranks, badges, quests and what to do next, all computed from study history."""

import random
from collections import Counter
from collections.abc import Container, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import Enum

from studybot.path import Pattern, StudyPath
from studybot.problems import Problem, ProblemBank
from studybot.study import Level, Result, Study, advance

DAILY_POINT_CAP = 5
TARGET_PER_MEMBER = 8
MIN_TARGET = 10
MIN_RECAP_MEMBERS = 3  # fewer would give away each other's share


class Rank(str, Enum):
    NEW = "New"
    LEARNING = "Learning"
    FAMILIAR = "Familiar"
    SOLID = "Solid"


BADGES = (
    ("🌱", "First log", "record an attempt"),
    ("🔥", "Week streak", "study 7 days in a row"),
    ("💪", "Comeback", "solve a problem on a later day than you failed it"),
    ("🐘", "Long memory", "solve a problem 30 or more days after your last attempt"),
    ("🏛️", "Solid ground", "bring a pattern to Solid"),
)


@dataclass(frozen=True)
class Reviews:
    solved: int
    total: int


@dataclass(frozen=True)
class Quest:
    points: int
    target: int
    contributors: int


def rank(pattern: Pattern, levels: Mapping[int, Level]) -> Rank:
    steps = [levels[n].step for n in pattern.problems if n in levels]
    total = len(pattern.problems)
    if not steps:
        return Rank.NEW
    # whole numbers, so the 70% boundary is exact
    if 10 * sum(step >= 4 for step in steps) >= 7 * total:
        return Rank.SOLID
    if 2 * sum(step >= 2 for step in steps) >= total:
        return Rank.FAMILIAR
    return Rank.LEARNING


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


class Progress:
    def __init__(
        self, study: Study, path: StudyPath, bank: ProblemBank, rng: random.Random
    ):
        self._study = study
        self._path = path
        self._bank = bank
        self._rng = rng

    def next_on_path(self, member_id: int) -> Problem | None:
        """The first path problem the member has never attempted."""
        return self._first_new(
            self._path.problems, self._study.levels(member_id)
        )

    def practice_pick(self, member_id: int, now: datetime) -> Problem | None:
        """A due review, else a weak pattern, else the path, else anything new."""
        for item in self._study.due(member_id, now):
            problem = self._bank.find(item.problem)
            if problem:
                return problem
        levels = self._study.levels(member_id)
        for pattern in self._weakest_first(levels):
            problem = self._first_new(pattern.problems, levels)
            if problem:
                return problem
        return self._first_new(self._path.problems, levels) or self._bank.pick(
            self._rng, problem_set="algorithms", difficulties={1, 2}, exclude=levels
        )

    def ranks(self, member_id: int) -> list[tuple[Pattern, Rank, int]]:
        """Each pattern with its rank and how many of its problems were attempted."""
        levels = self._study.levels(member_id)
        return [
            (p, rank(p, levels), sum(n in levels for n in p.problems))
            for p in self._path.patterns
        ]

    def reviews(self, member_id: int) -> Reviews:
        """How the member's due reviews have gone."""
        results = [result for _, _, _, result in self._due_reviews(member_id)]
        return Reviews(results.count(Result.SOLVED), len(results))

    def badges(self, member_id: int, now: datetime) -> list[bool]:
        """Whether each of BADGES was ever reached, so a bad day never removes one."""
        history = self._study.history(member_id)
        levels: dict[int, Level] = {}
        failed: dict[int, date] = {}
        last: dict[int, date] = {}
        comeback = memory = solid = False
        for attempt in history:
            problem, day = attempt.problem, attempt.local_date
            if attempt.result is Result.SOLVED:
                comeback |= problem in failed and failed[problem] < day
                memory |= problem in last and (day - last[problem]).days >= 30
            elif attempt.result is Result.FAILED:
                failed.setdefault(problem, day)
            last[problem] = day
            levels[problem] = advance(levels.get(problem), attempt)
            pattern = self._path.pattern_of(problem)
            solid |= pattern is not None and rank(pattern, levels) is Rank.SOLID
        streak = self._study.streak(member_id, now).longest
        return [bool(history), streak >= 7, comeback, memory, solid]

    def quest(self, server_id: int, day: date) -> Quest:
        """The server's quest for the week holding this day."""
        start = week_start(day)
        before = start - timedelta(days=7)
        points = contributors = active = 0
        for member_id in self._study.server_members(server_id):
            per_day = self._points(member_id, server_id)
            week = [n for d, n in per_day.items() if 0 <= (d - start).days < 7]
            points += sum(min(n, DAILY_POINT_CAP) for n in week)
            contributors += bool(week)
            active += any(0 <= (d - before).days < 7 for d in per_day)
        return Quest(points, max(MIN_TARGET, TARGET_PER_MEMBER * active), contributors)

    def recap(self, server_id: int, monday: date) -> str | None:
        """What to say about the week that just ended, if enough members took part."""
        quest = self.quest(server_id, monday - timedelta(days=7))
        if quest.contributors < MIN_RECAP_MEMBERS:
            return None
        ending = "Quest complete! 🎉" if quest.points >= quest.target else "So close!"
        if quest.points * 4 < quest.target * 3:
            ending = "New week, fresh start."
        return (
            f"Last week's team quest: {quest.points}/{quest.target} points. {ending}"
        )

    def _points(self, member_id: int, server_id: int) -> Counter:
        """One per study day, due review and explained problem, by local date."""
        days = {
            a.local_date
            for a in self._study.history(member_id)
            if a.server_id == server_id
        } | self._study.design_days(member_id, server_id)
        points = Counter(days)
        reviewed = {
            (problem, day)
            for server, problem, day, _ in self._due_reviews(member_id)
            if server == server_id
        }
        points.update(day for _, day in reviewed)
        explained = {
            (problem, week_start(day)): day
            for problem, day in reversed(self._study.explained(member_id, server_id))
        }
        points.update(explained.values())
        return points

    def _due_reviews(self, member_id: int) -> list[tuple[int | None, int, date, Result]]:
        """(server, problem, date, result) of every attempt made when it was due."""
        found = []
        levels: dict[int, Level] = {}
        for attempt in self._study.history(member_id):
            level = levels.get(attempt.problem)
            if level and attempt.local_date >= level.due:
                found.append(
                    (
                        attempt.server_id,
                        attempt.problem,
                        attempt.local_date,
                        attempt.result,
                    )
                )
            levels[attempt.problem] = advance(level, attempt)
        return found

    def _weakest_first(self, levels: Mapping[int, Level]) -> list[Pattern]:
        """Started patterns that aren't Solid, lowest average step first."""

        def average(pattern: Pattern) -> float:
            steps = [levels[n].step for n in pattern.problems if n in levels]
            return sum(steps) / len(steps)

        started = [
            p
            for p in self._path.patterns
            if rank(p, levels) in (Rank.LEARNING, Rank.FAMILIAR)
        ]
        return sorted(started, key=average)

    def _first_new(self, numbers, attempted: Container[int]) -> Problem | None:
        new = (self._bank.find(n) for n in numbers if n not in attempted)
        return next((problem for problem in new if problem), None)
