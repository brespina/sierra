import asyncio
import random
import sqlite3
from pathlib import Path

from sierra import create_bot, open_database
from studybot.problems import ProblemBank


def test_problem_commands_are_registered():
    db = sqlite3.connect(":memory:", isolation_level=None)
    bot = create_bot(db, ProblemBank.load(Path("question_bank")), random.Random(0))
    asyncio.run(bot.add_features())

    commands = bot.tree.get_commands()
    assert {"get_random_leetcode", "get_question_by_id"} <= {c.name for c in commands}
    for command in commands:
        assert command.to_dict(bot.tree)["name"] == command.name


def test_database_is_durable(tmp_path):
    path = tmp_path / "sierra.db"
    db = open_database(path)
    db.execute("CREATE TABLE note (text TEXT)")
    db.execute("INSERT INTO note VALUES ('kept')")
    db.close()

    reopened = open_database(path)
    assert reopened.execute("SELECT text FROM note").fetchall() == [("kept",)]
    reopened.close()
