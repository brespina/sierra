import json
import random
from dataclasses import replace
from pathlib import Path

import pytest

from studybot.design import CATEGORIES, DesignBank, DesignPrompt, Point

POINTS = tuple(Point(category, "a point") for category in CATEGORIES)
PROMPT = DesignPrompt("a", "URL shortener", "Design a URL shortener.", POINTS)
ENTRY = {
    "id": "a",
    "title": "URL shortener",
    "brief": "Design a URL shortener.",
    "checklist": [{"category": c, "text": "a point"} for c in CATEGORIES],
}


def load(tmp_path, data):
    path = tmp_path / "design.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return DesignBank.load(path)


def test_load_and_get(tmp_path):
    bank = load(tmp_path, [ENTRY])
    assert bank.get("a") == PROMPT
    assert bank.get("missing") is None


def test_limits_are_inclusive():
    prompt = DesignPrompt(
        "a" * 60,
        "t" * 100,
        "b" * 1000,
        tuple(Point(CATEGORIES[i % 5], "p" * 100) for i in range(25)),
    )
    assert DesignBank([prompt]).get("a" * 60) == prompt


def test_needs_a_prompt():
    with pytest.raises(ValueError):
        DesignBank([])


def test_ids_are_unique():
    with pytest.raises(ValueError):
        DesignBank([PROMPT, PROMPT])


@pytest.mark.parametrize(
    "changes",
    [
        {"id": ""},
        {"id": "a" * 61},
        {"id": "Url_Shortener"},
        {"id": "a\n"},
        {"title": "t" * 101},
        {"brief": "b" * 1001},
        {"checklist": POINTS[:4]},  # too few points
        {"checklist": POINTS * 5 + POINTS[:1]},  # 26 points
        {"checklist": POINTS[:4] + POINTS[:1]},  # a category is missing
        {"checklist": POINTS + (Point("security", "a point"),)},
        {"checklist": POINTS + (Point(CATEGORIES[0], ""),)},
        {"checklist": POINTS + (Point(CATEGORIES[0], "p" * 101),)},
    ],
)
def test_rejects_invalid_prompt(changes):
    with pytest.raises(ValueError):
        DesignBank([replace(PROMPT, **changes)])


@pytest.mark.parametrize(
    "data",
    [
        None,
        1,
        {"id": "a"},
        ["a"],
        [{k: v for k, v in ENTRY.items() if k != "title"}],
        [ENTRY | {"id": 1}],
        [ENTRY | {"title": ["t"]}],
        [ENTRY | {"brief": None}],
        [ENTRY | {"checklist": 5}],
        [ENTRY | {"checklist": ["a point"] * 5}],
        [ENTRY | {"checklist": [{"category": c} for c in CATEGORIES]}],
        [ENTRY | {"checklist": ENTRY["checklist"] + [{"category": [], "text": "x"}]}],
        [
            ENTRY
            | {"checklist": ENTRY["checklist"] + [{"category": "scale estimates", "text": 7}]}
        ],
    ],
)
def test_load_rejects_wrong_shape(tmp_path, data):
    with pytest.raises(ValueError):
        load(tmp_path, data)


def test_next_prompt_skips_done():
    bank = DesignBank([PROMPT, replace(PROMPT, id="b")])
    for seed in range(20):
        assert bank.next_prompt({"a"}, random.Random(seed)).id == "b"


def test_next_prompt_when_all_done():
    bank = DesignBank([PROMPT, replace(PROMPT, id="b")])
    assert bank.next_prompt({"a", "b"}, random.Random(0)).id in {"a", "b"}


def test_len_counts_prompts():
    assert len(DesignBank([PROMPT, replace(PROMPT, id="b")])) == 2


def test_starter_prompts_load():
    assert len(DesignBank.load(Path("design_bank/prompts.json"))) >= 15
