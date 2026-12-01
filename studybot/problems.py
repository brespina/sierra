"""The Problem Bank: LeetCode problems loaded from the question_bank snapshots."""

import json
import random
import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from pathlib import Path

FILES = {
    "algorithms": "leetcode_algorithms_problems.json",
    "database": "leetcode_database_problems.json",
}


@dataclass(frozen=True)
class Problem:
    number: int
    title: str
    slug: str
    problem_set: str  # "algorithms" | "database"
    difficulty: int  # 1 easy, 2 medium, 3 hard
    premium: bool

    @property
    def url(self) -> str:
        return f"https://leetcode.com/problems/{self.slug}"


class ProblemBank:
    def __init__(self, problems: Iterable[Problem]):
        self._by_number = {
            p.number: p for p in sorted(problems, key=lambda p: p.number)
        }
        self._by_slug = {p.slug: p for p in self._by_number.values()}

    @classmethod
    def load(cls, directory: Path) -> "ProblemBank":
        problems = []
        for problem_set, filename in FILES.items():
            with open(directory / filename, "r", encoding="utf-8") as f:
                entries = json.load(f)["stat_status_pairs"]
            problems += [
                Problem(
                    number=entry["stat"]["frontend_question_id"],
                    title=entry["stat"]["question__title"],
                    slug=entry["stat"]["question__title_slug"],
                    problem_set=problem_set,
                    difficulty=entry["difficulty"]["level"],
                    premium=entry["paid_only"],
                )
                for entry in entries
            ]
        return cls(problems)

    def find(self, number: int) -> Problem | None:
        return self._by_number.get(number)

    def in_text(self, text: str) -> Problem | None:
        """The first LeetCode link in the text that leads to a known problem."""
        slugs = re.findall(r"leetcode\.com/problems/([a-z0-9-]+)", text)
        return next((self._by_slug[s] for s in slugs if s in self._by_slug), None)

    def parse(self, text: str) -> Problem | None:
        """The problem whose number was typed, or None for anything else."""
        match = re.fullmatch(r" *([0-9]{1,6}) *", text)
        return self.find(int(match.group(1))) if match else None

    def search(self, text: str, limit: int = 25) -> list[Problem]:
        """Exact number first, then number prefix or title substring."""
        needle = text.strip().lower()
        exact = self.parse(needle)
        matches = [exact] if exact else []
        matches += [
            p
            for p in self._by_number.values()
            if p != exact
            and (str(p.number).startswith(needle) or needle in p.title.lower())
        ]
        return matches[:limit]

    def pick(
        self,
        rng: random.Random,
        *,
        problem_set: str | None = None,
        difficulties: Collection[int] | None = None,
        include_premium: bool = False,
        exclude: Collection[int] = (),
    ) -> Problem | None:
        candidates = [
            p
            for p in self._by_number.values()
            if (problem_set is None or p.problem_set == problem_set)
            and (difficulties is None or p.difficulty in difficulties)
            and (include_premium or not p.premium)
            and p.number not in exclude
        ]
        return rng.choice(candidates) if candidates else None
