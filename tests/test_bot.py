import asyncio
import logging
import random
import re
import sqlite3
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
from discord import app_commands
from discord.ext import tasks

import sierra
from sierra import create_bot, on_app_command_error, open_database
from studybot.cogs.components import ITEMS
from studybot.cogs.design import RevealButton, ScoreNoneButton, ScoreSelect
from studybot.cogs.problems import build_embed
from studybot.cogs.study import ExplainButton
from studybot.design import CATEGORIES, DesignBank, DesignPrompt, Point
from studybot.problems import Problem, ProblemBank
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


@pytest.mark.parametrize("answered", [False, True], ids=["reply", "followup"])
def test_command_error_is_logged_with_its_traceback(answered, caplog):
    interaction = fake_interaction()
    interaction.response.is_done.return_value = answered
    try:
        raise RuntimeError("disk is full")
    except RuntimeError as raised:
        error = app_commands.AppCommandError(str(raised))
        error.__cause__ = raised

    asyncio.run(on_app_command_error(interaction, error))

    [record] = caplog.records
    assert (record.name, record.levelno) == ("sierra", logging.ERROR)
    assert record.exc_info[1] is error
    assert "Traceback (most recent call last)" in caplog.text
    if answered:
        interaction.response.send_message.assert_not_awaited()
        send = interaction.followup.send
    else:
        send = interaction.response.send_message
    send.assert_awaited_once_with(
        "Something went wrong running that command.", ephemeral=True
    )


def test_startup_does_not_warn_about_the_message_content_intent(caplog):
    # the check discord.py makes while starting; it needs no connection
    asyncio.run(make_bot()._async_setup_hook())

    assert "message content intent" not in caplog.text


def test_main_logs_every_logger_through_discords_handler(tmp_path, monkeypatch):
    bot = MagicMock()
    # the real get_token would load .env
    monkeypatch.setattr(sierra, "get_token", lambda: "test-token")
    monkeypatch.setattr(sierra, "create_bot", MagicMock(return_value=bot))
    monkeypatch.setenv("SIERRA_DB", str(tmp_path / "sierra.db"))

    sierra.main()

    bot.run.assert_called_once_with("test-token", root_logger=True)


def test_study_commands_are_registered():
    bot = make_bot()
    bot.add_dynamic_items = MagicMock(wraps=bot.add_dynamic_items)
    asyncio.run(bot.add_features())

    names = {"log", "review", "undo", "streak", "timezone"}
    assert names <= {c.name for c in bot.tree.get_commands()}
    bot.add_dynamic_items.assert_any_call(ExplainButton, *ITEMS)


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
    assert [item.custom_id for item in view.children] == [
        f"note:{attempt.id}",
        f"explain:{attempt.id}",
    ]


def test_log_in_direct_messages_has_no_explain_button():
    cog = study_cog()
    interaction = run(cog.log, cog, "1", choice(Result.FAILED), server=None)

    reply(interaction)
    view = interaction.response.send_message.await_args.kwargs["view"]
    assert [item.custom_id for item in view.children] == ["note:1"]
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


@pytest.mark.parametrize("typed", ["new york", " New York ", "new_york"])
def test_timezone_autocomplete_treats_spaces_as_underscores(typed):
    cog = study_cog()

    found = asyncio.run(cog.timezone_autocomplete(fake_interaction(), typed))

    assert "America/New_York" in [c.value for c in found]


NOON = datetime(2026, 1, 10, 12, tzinfo=timezone.utc)
REQUIRED = (
    "view_channel",
    "send_messages",
    "embed_links",
    "create_public_threads",
    "send_messages_in_threads",
)


def daily_cog():
    bot = make_bot()
    asyncio.run(bot.add_features())
    return bot.get_cog("DailyCog")


def text_channel(*missing):
    """A channel where the bot has every required permission except those named."""
    channel = MagicMock(id=CHANNEL, mention=f"<#{CHANNEL}>")
    granted = {name: name not in missing for name in REQUIRED}
    channel.permissions_for.return_value = discord.Permissions(**granted)
    return channel


def test_daily_commands_are_registered_for_servers_only():
    bot = make_bot()
    asyncio.run(bot.add_features())

    found = {c.name: c.to_dict(bot.tree) for c in bot.tree.get_commands()}
    assert {"setup", "daily"} <= set(found)
    assert found["setup"]["dm_permission"] is False
    assert found["daily"]["dm_permission"] is False
    manage = discord.Permissions(manage_guild=True).value
    assert found["setup"]["default_member_permissions"] == manage
    assert found["daily"]["default_member_permissions"] is None
    options = {o["name"]: o for o in found["setup"]["options"]}
    assert list(options) == ["channel", "time", "timezone"]
    assert options["channel"]["channel_types"] == [0, 5]  # text and announcement
    assert options["timezone"]["autocomplete"] is True


def test_setup_saves_the_settings():
    cog = daily_cog()
    channel = text_channel()

    interaction = run(cog.setup_daily, cog, channel, "23:59", "Asia/Tokyo")

    text = reply(interaction)
    assert f"<#{CHANNEL}>" in text and "23:59" in text and "Asia/Tokyo" in text
    channel.permissions_for.assert_called_once_with(interaction.guild.me)
    assert cog.daily.server_timezone(SERVER) == "Asia/Tokyo"
    # 23:59 in Tokyo is 14:59 UTC
    assert cog.daily.pending(NOON.replace(hour=14, minute=58)) == []
    [item] = cog.daily.pending(NOON.replace(hour=14, minute=59))
    assert (item.server_id, item.channel_id) == (SERVER, CHANNEL)


@pytest.mark.parametrize(
    "text",
    [
        "9am",
        "25:00",
        "24:00",
        "9:00",
        "09:60",
        "0900",
        "09:00:00",
        " 09:00",
        "09:00\n",
        "٠٩:00",  # digits, but not ASCII ones
        pytest.param("9" * 3000, id="long"),
    ],
)
def test_setup_rejects_a_bad_time(text):
    cog = daily_cog()

    answer = reply(run(cog.setup_daily, cog, text_channel(), text, "UTC"))

    assert "HH:MM" in answer
    assert len(answer) <= 2000
    assert cog.daily.server_timezone(SERVER) is None


@pytest.mark.parametrize(
    "zone", ["Mars/Base", pytest.param("Mars/Base" * 500, id="long-slashes")]
)
def test_setup_rejects_an_unknown_timezone(zone):
    cog = daily_cog()

    answer = reply(run(cog.setup_daily, cog, text_channel(), "09:00", zone))

    assert "Unknown timezone" in answer
    assert len(answer) <= 2000
    assert cog.daily.server_timezone(SERVER) is None


@pytest.mark.parametrize("name", REQUIRED)
def test_setup_names_a_missing_permission(name):
    cog = daily_cog()

    answer = reply(run(cog.setup_daily, cog, text_channel(name), "09:00", "UTC"))

    # whole words: send_messages is also the start of send_messages_in_threads
    assert set(re.findall(r"\w+", answer)) & set(REQUIRED) == {name}
    assert cog.daily.server_timezone(SERVER) is None


def test_setup_names_every_missing_permission():
    cog = daily_cog()
    channel = text_channel(*REQUIRED)

    answer = reply(run(cog.setup_daily, cog, channel, "09:00", "UTC"))

    assert all(name in answer for name in REQUIRED)
    assert cog.daily.server_timezone(SERVER) is None


def test_setup_timezone_autocomplete():
    cog = daily_cog()

    found = asyncio.run(
        cog.setup_timezone_autocomplete(fake_interaction(), "europe/lon")
    )

    assert [c.value for c in found] == ["Europe/London"]


def test_daily_before_setup():
    cog = daily_cog()

    assert "/setup" in reply(run(cog.show_daily, cog))


def test_daily_before_the_first_post():
    cog = daily_cog()
    cog.daily.configure(SERVER, CHANNEL, time(0, 0), "UTC")

    interaction = run(cog.show_daily, cog)

    text = interaction.response.send_message.await_args.args[0]
    assert "No daily problem has been posted yet" in text
    assert "Next post: <t:" in text
    assert "https://" not in text
    assert cog.daily.latest(SERVER) is None


def test_daily_shows_the_latest_problem_and_the_next_post():
    cog = daily_cog()
    number = post_daily(cog)
    posted = cog.daily.latest(SERVER).day
    tomorrow = datetime.combine(posted + timedelta(days=1), time(0), timezone.utc)

    interaction = run(cog.show_daily, cog)

    text = interaction.response.send_message.await_args.args[0]
    assert f"{number}. {cog.bot.bank.find(number).title}" in text
    assert f"https://discord.com/channels/{SERVER}/{CHANNEL}/{THREAD}" in text
    assert discord.utils.format_dt(tomorrow) in text


def posting_cog(*servers):
    """A cog with a channel for each server, all due at NOON.

    Server n posts in channel 10n, and its message gets ID 100n.
    """
    cog = daily_cog()
    channels = {}
    for server in servers:
        cog.daily.configure(server, 10 * server, time(9, 0), "UTC")
        message = MagicMock(id=100 * server, create_thread=AsyncMock())
        channels[10 * server] = MagicMock(
            id=10 * server, send=AsyncMock(return_value=message)
        )
    cog.bot.get_channel = MagicMock(side_effect=channels.get)
    cog.bot.fetch_channel = AsyncMock(side_effect=refusal())
    return cog, channels


def sent_message(channel):
    return channel.send.return_value


def pending_servers(cog):
    return [item.server_id for item in cog.daily.pending(NOON)]


def test_post_due_sends_marks_posted_and_starts_a_thread():
    cog, channels = posting_cog(1)
    [item] = cog.daily.pending(NOON)
    problem = cog.bot.bank.find(item.problem)

    asyncio.run(cog.post_due(NOON))

    channels[10].send.assert_awaited_once()
    embed = channels[10].send.await_args.kwargs["embed"]
    assert embed.to_dict() == build_embed(problem).to_dict()
    latest = cog.daily.latest(1)
    assert latest.problem == item.problem
    assert (latest.channel_id, latest.message_id) == (10, 100)
    sent_message(channels[10]).create_thread.assert_awaited_once_with(
        name=f"Daily: {problem.title}"
    )
    asyncio.run(cog.post_due(NOON))
    channels[10].send.assert_awaited_once()


def test_thread_name_is_cut_to_100_characters():
    cog, channels = posting_cog(1)
    long = Problem(1, "x" * 200, "x", "algorithms", 1, False)
    cog.bot.bank.find = MagicMock(return_value=long)

    asyncio.run(cog.post_due(NOON))

    sent_message(channels[10]).create_thread.assert_awaited_once_with(
        name="Daily: " + "x" * 93
    )


def test_uncached_daily_channel_is_fetched():
    cog, channels = posting_cog(1)
    cog.bot.get_channel = MagicMock(return_value=None)
    cog.bot.fetch_channel = AsyncMock(return_value=channels[10])

    asyncio.run(cog.post_due(NOON))

    cog.bot.fetch_channel.assert_awaited_once_with(10)
    assert cog.daily.latest(1).message_id == 100


@pytest.mark.parametrize("error", [refusal(), RuntimeError("boom")])
def test_failed_send_stays_pending_and_other_servers_still_post(error, caplog):
    cog, channels = posting_cog(1, 2)
    channels[10].send.side_effect = error

    asyncio.run(cog.post_due(NOON))

    assert cog.daily.latest(1) is None
    assert cog.daily.latest(2).message_id == 200
    assert pending_servers(cog) == [1]
    assert "server 1" in caplog.text
    sent_message(channels[10]).create_thread.assert_not_awaited()

    channels[10].send.side_effect = None
    asyncio.run(cog.post_due(NOON))

    assert cog.daily.latest(1).message_id == 100
    channels[20].send.assert_awaited_once()


def test_missing_channel_stays_pending_and_other_servers_still_post():
    cog, channels = posting_cog(1, 2)
    del channels[10]

    asyncio.run(cog.post_due(NOON))

    cog.bot.fetch_channel.assert_awaited_once_with(10)
    assert pending_servers(cog) == [1]
    assert cog.daily.latest(2).message_id == 200


def test_thread_failure_leaves_the_day_posted(caplog):
    cog, channels = posting_cog(1, 2)
    sent_message(channels[10]).create_thread.side_effect = refusal()

    asyncio.run(cog.post_due(NOON))
    asyncio.run(cog.post_due(NOON))

    assert cog.daily.latest(1).message_id == 100
    assert cog.daily.latest(2).message_id == 200
    channels[10].send.assert_awaited_once()
    assert "server 1" in caplog.text


def test_day_is_marked_posted_between_the_send_and_the_thread():
    cog, channels = posting_cog(1)
    message = sent_message(channels[10])
    seen = []

    async def send(**options):
        seen.append(cog.daily.latest(1))
        return message

    async def create_thread(**options):
        seen.append(cog.daily.latest(1).message_id)

    channels[10].send.side_effect = send
    message.create_thread.side_effect = create_thread

    asyncio.run(cog.post_due(NOON))

    assert seen == [None, 100]


def fail_mark_posted(cog, times):
    """Make recording a sent daily problem fail the first `times` times."""
    real = cog.daily.mark_posted
    errors = [sqlite3.OperationalError("database or disk is full")] * times

    def mark_posted(*args):
        if errors:
            raise errors.pop()
        real(*args)

    cog.daily.mark_posted = mark_posted


def test_unrecorded_post_is_recorded_later_without_sending_again(caplog):
    cog, channels = posting_cog(1, 2)
    fail_mark_posted(cog, times=1)

    asyncio.run(cog.post_due(NOON))

    assert cog.daily.latest(1) is None
    assert cog.daily.latest(2).message_id == 200
    assert "server 1" in caplog.text
    assert "database or disk is full" in caplog.text

    asyncio.run(cog.post_due(NOON))

    channels[10].send.assert_awaited_once()
    latest = cog.daily.latest(1)
    assert (latest.channel_id, latest.message_id) == (10, 100)
    assert pending_servers(cog) == []


def test_record_that_keeps_failing_never_sends_again(caplog):
    cog, channels = posting_cog(1)
    fail_mark_posted(cog, times=3)

    for _ in range(3):
        asyncio.run(cog.post_due(NOON))

    assert cog.daily.latest(1) is None
    assert caplog.text.count("database or disk is full") >= 3

    asyncio.run(cog.post_due(NOON))
    asyncio.run(cog.post_due(NOON))

    channels[10].send.assert_awaited_once()
    # the message went out, so it still gets its thread, and only one
    sent_message(channels[10]).create_thread.assert_awaited_once()
    assert cog.daily.latest(1).message_id == 100


def test_unrecorded_post_is_recorded_after_its_day_has_passed():
    cog, channels = posting_cog(1)
    fail_mark_posted(cog, times=1)
    asyncio.run(cog.post_due(NOON))

    # the next morning, before the post time, so nothing is pending
    asyncio.run(cog.post_due(NOON + timedelta(hours=20)))

    channels[10].send.assert_awaited_once()
    assert cog.daily.latest(1).day == NOON.date()


def test_timer_is_not_started_unless_asked():
    cog = daily_cog()

    assert not cog.post_loop.is_running()


def test_timer_starts_on_load_and_is_cancelled_on_unload(monkeypatch):
    start, cancel = MagicMock(), MagicMock()
    # patched on the class, so no real task can be created
    monkeypatch.setattr(tasks.Loop, "start", start)
    monkeypatch.setattr(tasks.Loop, "cancel", cancel)
    db = sqlite3.connect(":memory:", isolation_level=None)
    bank = ProblemBank.load(Path("question_bank"))
    bot = create_bot(db, bank, random.Random(0), start_timer=True)

    async def flow():
        await bot.add_features()
        assert start.call_count == 3  # daily posts, reminders and backups
        cancel.assert_not_called()
        for name in ("DailyCog", "UpkeepCog"):
            await bot.remove_cog(name)

    asyncio.run(flow())
    assert cancel.call_count == 3


def test_timer_runs_every_minute_with_the_current_utc_time():
    cog = daily_cog()
    cog.post_due = AsyncMock()
    before = datetime.now(timezone.utc)

    asyncio.run(cog.post_loop())

    assert cog.post_loop.minutes == 1
    [now] = cog.post_due.await_args.args
    assert now.utcoffset() == timedelta(0)
    assert before <= now <= datetime.now(timezone.utc)


def test_timer_survives_a_failed_run(caplog):
    cog = daily_cog()
    cog.post_due = AsyncMock(side_effect=RuntimeError("database is gone"))

    asyncio.run(cog.post_loop())  # an escaping error would stop the loop for good

    assert "database is gone" in caplog.text


def test_timer_waits_until_the_bot_is_ready():
    cog = daily_cog()
    cog.bot.wait_until_ready = AsyncMock()

    # the hook discord.py runs ahead of the first iteration
    asyncio.run(cog.post_loop._before_loop(cog))

    cog.bot.wait_until_ready.assert_awaited_once_with()


def design_cog():
    bot = make_bot()
    asyncio.run(bot.add_features())
    return bot.get_cog("DesignCog")


def sent_view(interaction):
    return interaction.response.send_message.await_args.kwargs["view"]


def component_press(cog, **who):
    interaction = fake_interaction(**who)
    interaction.client = cog.bot
    interaction.response.is_done = MagicMock(return_value=False)
    return interaction


def press(cog, view, custom_id, values=None, **who):
    """Press a component of a sent view as it arrives after a restart.

    discord.py rebuilds it from the message's components and routes it to a
    registered dynamic item; the view that was sent plays no part.
    """
    interaction = component_press(cog, **who)
    rows = [discord.components.ActionRow(row) for row in view.to_components()]
    interaction.message.components = rows
    interaction.message.interaction_metadata = None
    [component] = [c for row in rows for c in row.children if c.custom_id == custom_id]
    interaction.data = {"custom_id": custom_id, "component_type": component.type.value}
    if values is not None:
        interaction.data["values"] = values

    async def flow():
        store = cog.bot._connection._view_store
        store.dispatch_view(component.type.value, custom_id, interaction)
        await asyncio.gather(*(asyncio.all_tasks() - {asyncio.current_task()}))

    asyncio.run(flow())
    return interaction


def reveal(cog, prompt_id="url-shortener", **who):
    """Run /design for one prompt and press its Reveal checklist button."""
    prompt = cog.bot.designs.get(prompt_id)
    cog.bot.designs.next_prompt = MagicMock(return_value=prompt)
    asked = run(cog.design, cog, **who)
    return press(cog, sent_view(asked), f"reveal:{prompt_id}", **who)


def score(cog, values, prompt_id="url-shortener", **who):
    """Reveal a checklist, then choose points, or press none if `values` is None."""
    view = sent_view(reveal(cog, prompt_id, **who))
    kind = "score-none" if values is None else "score"
    return press(cog, view, f"{kind}:{prompt_id}", values, **who)


def every_message(interaction):
    """The text of each reply, all of which must be visible to the member alone."""
    sends = interaction.response.send_message, interaction.followup.send
    calls = [call for send in sends for call in send.await_args_list]
    assert calls
    assert all(call.kwargs["ephemeral"] is True for call in calls)
    return [call.args[0] for call in calls]


def long_prompt():
    """The largest checklist the design bank accepts: 25 points of 100 characters."""
    points = tuple(
        Point(CATEGORIES[i % len(CATEGORIES)], f"{i:02d}".ljust(100, "x"))
        for i in range(25)
    )
    return DesignPrompt("long", "t" * 100, "b" * 1000, points)


def test_design_command_and_components_are_registered():
    bot = make_bot()
    bot.add_dynamic_items = MagicMock(wraps=bot.add_dynamic_items)
    asyncio.run(bot.add_features())

    found = {c.name: c.to_dict(bot.tree) for c in bot.tree.get_commands()}
    assert found["design"]["options"] == []
    bot.add_dynamic_items.assert_any_call(RevealButton, ScoreSelect, ScoreNoneButton)


def test_design_bank_is_found_from_any_working_directory(tmp_path, monkeypatch):
    bank = ProblemBank.load(Path("question_bank"))
    db = sqlite3.connect(":memory:", isolation_level=None)
    monkeypatch.chdir(tmp_path)

    bot = create_bot(db, bank, random.Random(0))

    assert bot.designs.get("url-shortener") is not None


@pytest.mark.parametrize(
    "item, prefix",
    [
        (RevealButton, "reveal"),
        (ScoreSelect, "score"),
        (ScoreNoneButton, "score-none"),
    ],
)
def test_design_component_templates(item, prefix):
    template = item.__discord_ui_compiled_template__

    assert template.fullmatch(f"{prefix}:url-shortener")["id"] == "url-shortener"
    assert template.fullmatch(f"{prefix}:" + "a" * 60)
    for bad in ("", "a" * 61, "Url", "a_b", "a b"):
        assert not template.fullmatch(f"{prefix}:{bad}")


def test_design_gives_a_prompt_not_yet_done():
    cog = design_cog()
    wanted = cog.bot.designs.get("rate-limiter")
    for _ in range(len(cog.bot.designs) - 1):
        done = cog.study.designs_done(MEMBER) | {wanted.id}
        other = cog.bot.designs.next_prompt(done, random.Random(0))
        cog.study.record_design(MEMBER, SERVER, other.id, set(), NOON)
    assert len(cog.study.designs_done(MEMBER)) == len(cog.bot.designs) - 1

    interaction = run(cog.design, cog)

    send = interaction.response.send_message
    send.assert_awaited_once()
    assert send.await_args.kwargs["ephemeral"] is True
    embed = send.await_args.kwargs["embed"]
    assert (embed.title, embed.description) == (wanted.title, wanted.brief)
    view = sent_view(interaction)
    [button] = view.children
    assert button.custom_id == "reveal:rate-limiter"
    assert button.item.label == "Reveal checklist"
    assert view.is_persistent()


def test_reveal_shows_the_points_by_category_with_scoring_controls():
    cog = design_cog()
    prompt = cog.bot.designs.get("url-shortener")

    interaction = reveal(cog)

    send = interaction.response.send_message
    send.assert_awaited_once()
    assert send.await_args.kwargs["ephemeral"] is True
    headings = (
        "**Requirements**",
        "**Scale estimates**",
        "**Data model and API**",
        "**Trade-offs**",
        "**Bottlenecks**",
    )
    expected = []
    for category, heading in zip(CATEGORIES, headings):
        expected.append(heading)
        expected += [f"• {p.text}" for p in prompt.checklist if p.category == category]
    assert send.await_args.kwargs["embed"].description.splitlines() == expected
    view = sent_view(interaction)
    assert view.is_persistent()
    select, none = view.children
    assert select.custom_id == "score:url-shortener"
    assert [(o.value, o.label) for o in select.item.options] == [
        (str(i), p.text) for i, p in enumerate(prompt.checklist)
    ]
    assert select.item.min_values == 1
    assert select.item.max_values == len(prompt.checklist)
    assert none.custom_id == "score-none:url-shortener"
    assert none.item.label == "I covered none"
    # revealing is not a design session
    assert cog.study.designs_done(MEMBER) == set()


def test_choosing_points_records_them_and_shows_what_was_missed():
    cog = design_cog()
    points = cog.bot.designs.get("url-shortener").checklist

    interaction = score(cog, ["0", "2"])

    assert cog.study.design_covered(MEMBER, "url-shortener") == [{0, 2}]
    text = "\n".join(every_message(interaction))
    assert f"2 of {len(points)}" in text
    for index, point in enumerate(points):
        assert (point.text in text) is (index not in {0, 2})


def test_covering_none_records_an_empty_session():
    cog = design_cog()
    points = cog.bot.designs.get("url-shortener").checklist

    interaction = score(cog, None)

    assert cog.study.design_covered(MEMBER, "url-shortener") == [set()]
    text = "\n".join(every_message(interaction))
    assert f"0 of {len(points)}" in text
    assert all(point.text in text for point in points)


def test_covering_everything_misses_nothing():
    cog = design_cog()
    points = cog.bot.designs.get("url-shortener").checklist

    interaction = score(cog, [str(i) for i in range(len(points))])

    [text] = every_message(interaction)
    assert f"{len(points)} of {len(points)}" in text
    assert "Missed" not in text
    assert not any(point.text in text for point in points)


def test_choices_beyond_the_checklist_are_ignored():
    cog = design_cog()
    count = len(cog.bot.designs.get("url-shortener").checklist)

    # as from a select sent before the checklist was shortened
    interaction = score(cog, ["0", str(count)])

    assert cog.study.design_covered(MEMBER, "url-shortener") == [{0}]
    assert f"1 of {count}" in every_message(interaction)[0]


def test_a_full_checklist_fits_discords_limits():
    cog = design_cog()
    prompt = long_prompt()
    cog.bot.designs = DesignBank([prompt])

    shown = reveal(cog, "long")
    embed = shown.response.send_message.await_args.kwargs["embed"]
    assert len(embed.description) <= 4096
    assert all(point.text in embed.description for point in prompt.checklist)

    scored = press(cog, sent_view(shown), "score-none:long")
    messages = every_message(scored)
    assert len(messages) > 1
    assert all(len(message) <= 2000 for message in messages)
    lines = "\n".join(messages).splitlines()
    assert all(f"• {point.text}" in lines for point in prompt.checklist)


@pytest.mark.parametrize(
    "item, values",
    [
        (lambda: RevealButton("gone"), None),
        (
            lambda: ScoreSelect("gone", [discord.SelectOption(label="a", value="0")]),
            ["0"],
        ),
        (lambda: ScoreNoneButton("gone"), None),
    ],
    ids=["reveal", "score", "score-none"],
)
def test_a_prompt_no_longer_in_the_bank_is_reported(item, values):
    cog = design_cog()

    async def build():
        view = discord.ui.View(timeout=None)
        view.add_item(item())
        return view

    view = asyncio.run(build())

    interaction = press(cog, view, view.children[0].custom_id, values)

    assert "no longer" in reply(interaction)
    assert cog.study.designs_done(MEMBER) == set()


@pytest.mark.parametrize(
    "server, zone", [(SERVER, "Asia/Tokyo"), (None, "UTC")], ids=["server", "dm"]
)
def test_first_design_session_takes_the_servers_timezone(server, zone):
    cog = design_cog()
    cog.daily.configure(SERVER, CHANNEL, time(0, 0), "Asia/Tokyo")

    score(cog, None, server=server)

    assert cog.study.timezone(MEMBER) == zone


def test_design_session_belongs_to_the_member_who_pressed():
    cog = design_cog()

    score(cog, ["1"], member=MEMBER + 1)

    assert cog.study.design_covered(MEMBER + 1, "url-shortener") == [{1}]
    assert cog.study.designs_done(MEMBER) == set()


@pytest.mark.parametrize("values", [["0"], None], ids=["score", "score-none"])
def test_failed_scoring_is_reported_to_the_member(values, caplog):
    cog = design_cog()
    cog.study.record_design = MagicMock(side_effect=RuntimeError("disk is full"))

    interaction = score(cog, values)

    text = reply(interaction)
    assert "went wrong" in text
    assert "disk is full" not in text
    assert "disk is full" in caplog.text


def test_failed_reveal_is_reported_to_the_member(caplog):
    cog = design_cog()
    view = sent_view(run(cog.design, cog))
    cog.bot.designs.get = MagicMock(side_effect=RuntimeError("boom"))

    interaction = press(cog, view, view.children[0].custom_id)

    assert "went wrong" in reply(interaction)
    assert "boom" in caplog.text


def test_failure_after_responding_is_reported_as_a_followup(caplog):
    cog = design_cog()
    cog.reveal = AsyncMock(side_effect=refusal())
    interaction = component_press(cog)
    interaction.response.is_done.return_value = True

    async def flow():
        await RevealButton("url-shortener").callback(interaction)

    asyncio.run(flow())

    interaction.response.send_message.assert_not_awaited()
    interaction.followup.send.assert_awaited_once()
    assert interaction.followup.send.await_args.kwargs == {"ephemeral": True}
    assert "went wrong" in interaction.followup.send.await_args.args[0]
