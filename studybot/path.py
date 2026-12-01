"""The Path: the recommended problems, grouped by Pattern, each with a Guide."""

import json
from dataclasses import dataclass
from pathlib import Path as FilePath


@dataclass(frozen=True)
class Pattern:
    id: str
    name: str
    cue: str
    idea: str
    pitfalls: str
    problems: tuple[int, ...]


class StudyPath:
    def __init__(self, patterns: list[Pattern]):
        self.patterns = patterns
        self.problems = [n for pattern in patterns for n in pattern.problems]

    @classmethod
    def load(cls, file: FilePath) -> "StudyPath":
        entries = json.loads(file.read_text(encoding="utf-8"))
        return cls(
            [
                Pattern(
                    **{
                        **entry,
                        # each is "number title", so the file can be read by eye
                        "problems": tuple(int(p.split()[0]) for p in entry["problems"]),
                    }
                )
                for entry in entries
            ]
        )

    def get(self, pattern_id: str) -> Pattern | None:
        return next((p for p in self.patterns if p.id == pattern_id), None)

    def pattern_of(self, problem: int) -> Pattern | None:
        return next((p for p in self.patterns if problem in p.problems), None)
