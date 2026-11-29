"""The Design Bank: Design Prompts and their Checklists, loaded from a JSON file."""

import json
import random
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

CATEGORIES = (
    "requirements",
    "scale estimates",
    "data model and API",
    "trade-offs",
    "bottlenecks",
)


@dataclass(frozen=True)
class Point:
    category: str
    text: str


@dataclass(frozen=True)
class DesignPrompt:
    id: str
    title: str
    brief: str
    checklist: tuple[Point, ...]


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _is_text(value: object, limit: int) -> bool:
    return isinstance(value, str) and len(value) <= limit


def _validate(prompt: DesignPrompt) -> None:
    _require(
        isinstance(prompt.id, str)
        and re.fullmatch(r"[a-z0-9-]{1,60}", prompt.id) is not None,
        f"bad design prompt id: {prompt.id!r}",
    )
    where = f"design prompt {prompt.id}"
    _require(
        _is_text(prompt.title, 100),
        f"{where}: title must be text of at most 100 characters",
    )
    _require(
        _is_text(prompt.brief, 1000),
        f"{where}: brief must be text of at most 1000 characters",
    )
    _require(5 <= len(prompt.checklist) <= 25, f"{where}: needs 5 to 25 points")
    for point in prompt.checklist:
        _require(
            point.category in CATEGORIES,
            f"{where}: unknown category {point.category!r}",
        )
        _require(
            _is_text(point.text, 100) and point.text != "",
            f"{where}: point text must be 1 to 100 characters",
        )
    missing = set(CATEGORIES) - {point.category for point in prompt.checklist}
    _require(not missing, f"{where}: no points for {', '.join(sorted(missing))}")


class DesignBank:
    def __init__(self, prompts: Iterable[DesignPrompt]):
        self._by_id: dict[str, DesignPrompt] = {}
        for prompt in prompts:
            _validate(prompt)
            _require(
                prompt.id not in self._by_id,
                f"duplicate design prompt id: {prompt.id}",
            )
            self._by_id[prompt.id] = prompt
        _require(bool(self._by_id), "no design prompts")

    @classmethod
    def load(cls, path: Path) -> "DesignBank":
        with open(path, "r", encoding="utf-8") as f:
            entries = json.load(f)
        try:
            prompts = [
                DesignPrompt(
                    id=entry["id"],
                    title=entry["title"],
                    brief=entry["brief"],
                    checklist=tuple(
                        Point(category=point["category"], text=point["text"])
                        for point in entry["checklist"]
                    ),
                )
                for entry in entries
            ]
        except (KeyError, TypeError) as error:
            raise ValueError(f"{path}: wrong shape ({error!r})") from error
        return cls(prompts)

    def __len__(self) -> int:
        return len(self._by_id)

    def get(self, prompt_id: str) -> DesignPrompt | None:
        return self._by_id.get(prompt_id)

    def next_prompt(self, done: set[str], rng: random.Random) -> DesignPrompt:
        """A random prompt not yet done, or any prompt once all are done."""
        prompts = list(self._by_id.values())
        return rng.choice([p for p in prompts if p.id not in done] or prompts)
