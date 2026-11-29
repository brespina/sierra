import asyncio
import random
import sqlite3
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import discord
from discord import app_commands

from sierra import create_bot, open_database
from studybot.cogs.study import ExplainButton
from studybot.problems import ProblemBank
from studybot.study import Result

MEMBER, SERVER, CHANNEL, THREAD = 7, 1, 10, 999


def make_bot():
    db = sqlite3.connect(":memory:", isolation_level=None)
    return create_bot(db, ProblemBank.load(Path("question_bank")), random.Random(0))


def study_cog():
    bot = make_bot()
    asyncio.run(bot.add_features())
    return bot.get_cog("StudyCog")


def fake_interaction(member=MEMBER, server=SERVER):
    interaction = MagicMock()
    interaction.user.id = member
    interaction.user.display_name = "Ada"
    interaction.guild_id = server
    interaction.response.send_message = AsyncMock()
    interaction.response.send_modal = AsyncMock()
    interaction.response.edit_message = AsyncMock()
    interaction.response.defer = AsyncMock()
    interaction.followup.send = AsyncMock()
    return interaction


def run(command, cog, *args, **who):
    """Call a slash command's handler and return the interaction it answered."""
    interaction = fake_interaction(**who)
    asyncio.run(command.callback(cog, interaction, *args))
    return interaction


def reply(interaction):
    """The text of the only response, which must be visible to the member alone."""
    send = interaction.response.send_message
    send.assert_awaited_once()
    assert send.await_args.kwargs["ephemeral"] is True
    return send.await_args.args[0]


def choice(result):
    return app_commands.Choice(name=result.value, value=result.value)


def refusal():
    return discord.HTTPException(MagicMock(status=400, reason="Bad Request"), "no")


def log(cog, problem=1, days_ago=0, result=Result.SOLVED):
    now = datetime.now(timezone.utc) - timedelta(days=days_ago)
    attempt, _ = cog.study.log_attempt(MEMBER, SERVER, problem, result, now)
    return attempt


def post_daily(cog):
    """Give the server a posted daily problem and return its number."""
    cog.daily.configure(SERVER, CHANNEL, time(0, 0), "UTC")
    [pending] = cog.daily.pending(datetime.now(timezone.utc))
    cog.daily.mark_posted(SERVER, pending.day, CHANNEL, THREAD)
    return pending.problem


def submit(cog, attempt_id, interaction):
    asyncio.run(
        cog.publish_explanation(interaction, attempt_id, "hash map", "O(n)", "O(1)")
    )


def assert_public_explanation(send):
    """The one message sent is the explanation, public, with pings and previews off."""
    send.assert_awaited_once()
    content, options = send.await_args.args[0], send.await_args.kwargs
    assert "||hash map||" in content
    assert options["allowed_mentions"].to_dict() == {"parse": []}
    assert options["suppress_embeds"] is True
    assert not options.get("ephemeral", False)


def test_problem_commands_are_registered():
    bot = make_bot()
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


def test_study_commands_are_registered():
    bot = make_bot()
    bot.add_dynamic_items = MagicMock(wraps=bot.add_dynamic_items)
    asyncio.run(bot.add_features())

    names = {"log", "review", "undo", "streak", "timezone"}
    assert names <= {c.name for c in bot.tree.get_commands()}
    bot.add_dynamic_items.assert_called_once_with(ExplainButton)


def test_explain_button_template_matches_its_custom_id():
    assert ExplainButton.__discord_ui_compiled_template__.fullmatch("explain:42")
    assert ExplainButton(42).custom_id == "explain:42"


def test_log_rejects_text_that_matches_no_problem():
    cog = study_cog()
    interaction = run(cog.log, cog, "junk" * 1000, choice(Result.SOLVED))

    text = reply(interaction)
    assert text.startswith("No problem matches")
    assert len(text) <= 2000
    assert cog.study.last_attempt(MEMBER) is None


def test_log_records_and_replies_with_due_date_and_explain_button():
    cog = study_cog()
    cog.daily.configure(SERVER, CHANNEL, time(0, 0), "Asia/Tokyo")
    interaction = run(cog.log, cog, "1", choice(Result.SOLVED))

    attempt = cog.study.last_attempt(MEMBER)
    assert (attempt.problem, attempt.result) == (1, Result.SOLVED)
    assert attempt.server_id == SERVER
    text = reply(interaction)
    assert "1. Two Sum" in text
    assert (attempt.local_date + timedelta(days=7)).isoformat() in text
    assert cog.study.timezone(MEMBER) == "Asia/Tokyo"
    view = interaction.response.send_message.await_args.kwargs["view"]
    assert [item.custom_id for item in view.children] == [f"explain:{attempt.id}"]


def test_log_in_direct_messages_has_no_explain_button():
    cog = study_cog()
    interaction = run(cog.log, cog, "1", choice(Result.FAILED), server=None)

    reply(interaction)
    assert "view" not in interaction.response.send_message.await_args.kwargs
    assert cog.study.timezone(MEMBER) == "UTC"


def test_problem_autocomplete_offers_numbers():
    cog = study_cog()
    choices = asyncio.run(cog.problem_autocomplete(fake_interaction(), ""))

    assert len(choices) == 25
    assert (choices[0].name, choices[0].value) == ("1. Two Sum", "1")
    assert all(len(c.name) <= 100 for c in choices)


def press_explain(cog, attempt_id, **who):
    interaction = fake_interaction(**who)
    interaction.client.get_cog.return_value = cog
    asyncio.run(ExplainButton(attempt_id).callback(interaction))
    return interaction


def test_explain_refuses_an_undone_attempt():
    cog = study_cog()
    attempt = log(cog)
    cog.study.undo(MEMBER, attempt.id)

    interaction = press_explain(cog, attempt.id)

    reply(interaction)
    interaction.response.send_modal.assert_not_awaited()


def test_explain_refuses_another_members_attempt():
    cog = study_cog()
    attempt = log(cog)

    interaction = press_explain(cog, attempt.id, member=MEMBER + 1)

    reply(interaction)
    interaction.response.send_modal.assert_not_awaited()


def test_submitting_checks_the_attempt_again():
    cog = study_cog()
    attempt = log(cog)
    cog.study.undo(MEMBER, attempt.id)
    interaction = fake_interaction()

    submit(cog, attempt.id, interaction)

    assert "hash map" not in reply(interaction)


def test_explanation_of_another_problem_is_the_public_reply():
    cog = study_cog()
    daily = post_daily(cog)
    attempt = log(cog, problem=1 if daily != 1 else 2)
    cog.bot.get_channel = MagicMock()
    interaction = fake_interaction()

    submit(cog, attempt.id, interaction)

    assert_public_explanation(interaction.response.send_message)
    cog.bot.get_channel.assert_not_called()


def test_daily_explanation_goes_to_the_thread():
    cog = study_cog()
    attempt = log(cog, problem=post_daily(cog))
    thread = MagicMock(send=AsyncMock())
    cog.bot.get_channel = MagicMock(return_value=thread)
    interaction = fake_interaction()

    submit(cog, attempt.id, interaction)

    cog.bot.get_channel.assert_called_once_with(THREAD)
    assert_public_explanation(thread.send)
    interaction.response.defer.assert_awaited_once()
    interaction.response.send_message.assert_not_awaited()
    interaction.followup.send.assert_awaited_once()
    assert interaction.followup.send.await_args.kwargs["ephemeral"] is True


def test_uncached_daily_thread_is_fetched():
    cog = study_cog()
    attempt = log(cog, problem=post_daily(cog))
    thread = MagicMock(send=AsyncMock())
    cog.bot.get_channel = MagicMock(return_value=None)
    cog.bot.fetch_channel = AsyncMock(return_value=thread)

    submit(cog, attempt.id, fake_interaction())

    cog.bot.fetch_channel.assert_awaited_once_with(THREAD)
    assert_public_explanation(thread.send)


def test_refused_thread_send_falls_back_to_the_public_reply():
    cog = study_cog()
    attempt = log(cog, problem=post_daily(cog))
    thread = MagicMock(send=AsyncMock(side_effect=refusal()))
    cog.bot.get_channel = MagicMock(return_value=thread)
    interaction = fake_interaction()

    submit(cog, attempt.id, interaction)

    # the interaction was deferred, so the public reply is a followup
    assert_public_explanation(interaction.followup.send)


def test_missing_daily_thread_falls_back_to_the_public_reply():
    cog = study_cog()
    attempt = log(cog, problem=post_daily(cog))
    cog.bot.get_channel = MagicMock(return_value=None)
    cog.bot.fetch_channel = AsyncMock(side_effect=refusal())
    interaction = fake_interaction()

    submit(cog, attempt.id, interaction)

    assert_public_explanation(interaction.followup.send)


def test_refused_public_reply_is_reported_to_the_member():
    cog = study_cog()
    attempt = log(cog)
    interaction = fake_interaction()
    interaction.response.send_message.side_effect = [refusal(), None]

    submit(cog, attempt.id, interaction)

    report = interaction.response.send_message.await_args_list[1]
    assert report.kwargs == {"ephemeral": True}
    assert "hash map" not in report.args[0]


def test_refused_fallback_reply_is_reported_to_the_member():
    cog = study_cog()
    attempt = log(cog, problem=post_daily(cog))
    thread = MagicMock(send=AsyncMock(side_effect=refusal()))
    cog.bot.get_channel = MagicMock(return_value=thread)
    interaction = fake_interaction()
    interaction.followup.send.side_effect = [refusal(), None]

    submit(cog, attempt.id, interaction)

    report = interaction.followup.send.await_args_list[1]
    assert report.kwargs == {"ephemeral": True}
    assert "hash map" not in report.args[0]


def test_review_with_nothing_logged():
    cog = study_cog()

    assert "haven't logged" in reply(run(cog.review, cog))


def test_review_with_nothing_due_shows_the_next_date():
    cog = study_cog()
    attempt = log(cog)

    text = reply(run(cog.review, cog))

    assert (attempt.local_date + timedelta(days=7)).isoformat() in text


def test_review_lists_ten_most_overdue_with_the_total():
    cog = study_cog()
    log(cog, problem=999999, days_ago=60)  # not in the bank
    for number in range(1, 12):
        log(cog, problem=number, days_ago=40 - number)

    lines = reply(run(cog.review, cog)).splitlines()

    assert "12" in lines[0]
    assert len(lines) == 11
    assert "999999 " in lines[1]
    assert "1. Two Sum" in lines[2]
    assert not any(" 11. " in line for line in lines)


def test_undo_with_nothing_logged():
    cog = study_cog()
    interaction = run(cog.undo, cog)

    reply(interaction)
    assert "view" not in interaction.response.send_message.await_args.kwargs


def undo_then_confirm(cog, before_confirm=lambda: None):
    """Run /undo, then press Confirm; returns the prompt, its view and the edit."""

    async def flow():
        command = fake_interaction()
        await cog.undo.callback(cog, command)
        view = command.response.send_message.await_args.kwargs["view"]
        before_confirm()
        press = fake_interaction()
        await view.confirm.callback(press)
        return reply(command), view, press.response.edit_message

    return asyncio.run(flow())


def test_undo_shows_the_latest_attempt_and_removes_it_on_confirm():
    cog = study_cog()
    first = log(cog, problem=2)
    log(cog, problem=1)

    prompt, view, edit = undo_then_confirm(cog)

    assert "1. Two Sum" in prompt
    assert view.timeout == 60
    assert not view.is_persistent()
    assert cog.study.last_attempt(MEMBER) == first
    assert edit.await_args.kwargs["view"] is None


def test_undo_confirm_after_another_attempt_changes_nothing():
    cog = study_cog()
    first = log(cog, problem=1)

    _, _, edit = undo_then_confirm(cog, lambda: log(cog, problem=2))

    assert "changed" in edit.await_args.kwargs["content"]
    assert cog.study.attempt(first.id) == first
    assert cog.study.last_attempt(MEMBER).problem == 2


def test_streak_reports_current_and_longest():
    cog = study_cog()
    for days_ago in (10, 9, 8, 0):
        log(cog, days_ago=days_ago)

    text = reply(run(cog.streak, cog))

    assert "Current streak: 1 day." in text
    assert "Longest: 3 days." in text


def test_timezone_is_set_or_rejected():
    cog = study_cog()

    reply(run(cog.set_timezone, cog, "Europe/London"))
    assert cog.study.timezone(MEMBER) == "Europe/London"

    text = reply(run(cog.set_timezone, cog, "Mars/Base" * 500))
    assert "Unknown timezone" in text
    assert len(text) <= 2000
    assert cog.study.timezone(MEMBER) == "Europe/London"


def test_timezone_autocomplete_filters_and_caps():
    cog = study_cog()

    everything = asyncio.run(cog.timezone_autocomplete(fake_interaction(), ""))
    london = asyncio.run(cog.timezone_autocomplete(fake_interaction(), "europe/lon"))

    assert len(everything) == 25
    assert [c.value for c in everything] == sorted(c.value for c in everything)
    assert [c.value for c in london] == ["Europe/London"]
