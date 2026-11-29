import random
from pathlib import Path

from studybot.problems import ProblemBank

bank = ProblemBank.load(Path("question_bank"))


def test_find_known():
    assert bank.find(1).title == "Two Sum" and bank.find(175).problem_set == "database"


def test_parse_rejects_junk():
    for junk in ["two sum", "²", "1.5", "-1", "", "9" * 20]:
        assert bank.parse(junk) is None
    assert bank.parse(" 1 ").number == 1


def test_search():
    assert bank.search("1")[0].number == 1
    assert 1 in [p.number for p in bank.search("two sum")]
    assert len(bank.search("a")) == 25


def test_pick_filters():
    p = bank.pick(random.Random(0), problem_set="algorithms", difficulties={3})
    assert (p.problem_set, p.difficulty, p.premium) == ("algorithms", 3, False)


def test_pick_none_when_empty():
    small = ProblemBank([bank.find(1)])
    assert small.pick(random.Random(0), exclude={1}) is None
