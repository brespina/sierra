import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
from test_bot import (
    MEMBER,
    SERVER,
    choice,
    fake_interaction,
    log,
    make_bot,
    posting_cog,
    refusal,
    reply,
    run,
    study_cog,
    submit,
)

from studybot.cogs.components import (
    ITEMS,
    MESSAGE_LIMIT,
    FinishButton,
    NoteButton,
    PickSelect,
    ResultButton,
    RevealPatternButton,
    messages,
)
from studybot.cogs.daily import DailyCog
from studybot.cogs.study import ExplainButton, NoteModal
from studybot.study import Result

MONDAY_NOON = datetime(2026, 11, 9, 12, tzinfo=timezone.utc)


def cog_of(name):
    bot = make_bot()
    asyncio.run(bot.add_features())
    return bot.get_cog(name)


def sent(interaction):
    """Every private message of a reply, joined, each within Discord's limit."""
    calls = [
        *interaction.response.send_message.await_args_list,
        *interaction.followup.send.await_args_list,
    ]
    assert calls
    for call in calls:
        assert call.kwargs["ephemeral"] is True
        assert len(call.args[0]) <= MESSAGE_LIMIT
    return "\n".join(call.args[0] for call in calls)


def ids(interaction):
    view = interaction.response.send_message.await_args.kwargs["view"]
    return [item.custom_id for item in view.children]


def press(item, bot, **who):
    interaction = fake_interaction(**who)
    interaction.client = bot
    interaction.response.is_done = MagicMock(return_value=False)

    async def flow():
        built = item() if callable(item) else item
        await built.callback(interaction)

    asyncio.run(flow())
    return interaction


def tap(cog, problem=1, result=Result.SOLVED, **who):
    return press(lambda: ResultButton(problem, result), cog.bot, **who)


def test_all_commands_are_registered_and_valid():
    bot = make_bot()
    asyncio.run(bot.add_features())
    commands = bot.tree.get_commands()
    names = {c.name for c in commands}
    assert names >= {
        *("today", "path", "pattern", "practice", "stats", "quest", "help"),
        *("notes", "remind", "Log LeetCode problem"),
    }
    for command in commands:
        assert command.to_dict(bot.tree)["name"] == command.name
    assert [
        c.name for c in commands if isinstance(c, discord.app_commands.ContextMenu)
    ] == ["Log LeetCode problem"]


def test_component_templates_match_only_their_own_ids():
    async def build():
        return [
            ResultButton(4128, Result.FAILED),
            NoteButton(1),
            RevealPatternButton(1),
            FinishButton(1),
            PickSelect([discord.SelectOption(label="a")]),
            ExplainButton(1),
        ]

    for item in asyncio.run(build()):
        matching = [
            cls
            for cls in (*ITEMS, ExplainButton)
            if cls.__discord_ui_compiled_template__.fullmatch(item.custom_id)
        ]
        assert matching == [type(item)]


def test_buttons_survive_a_restart():
    async def rebuilt(cls, custom_id):
        match = cls.__discord_ui_compiled_template__.fullmatch(custom_id)
        return await cls.from_custom_id(None, None, match)

    button = asyncio.run(rebuilt(ResultButton, "log:15:struggled"))
    assert (button.problem, button.result) == (15, Result.STRUGGLED)
    assert asyncio.run(rebuilt(NoteButton, "note:9")).attempt_id == 9


# --- logging


def test_anyone_can_tap_and_the_reply_is_private():
    cog = study_cog()
    interaction = tap(cog, member=99)
    assert "Logged 1. Two Sum as solved" in sent(interaction)
    assert cog.study.last_attempt(99).server_id == SERVER
    assert ids(interaction) == ["note:1", "explain:1"]


def test_tap_corrects_a_mistake():
    cog = study_cog()
    tap(cog, result=Result.FAILED)
    assert "Changed 1. Two Sum to solved" in sent(tap(cog))
    assert cog.study.last_attempt(MEMBER).result is Result.SOLVED
    assert "Already logged" in sent(tap(cog))


def test_tap_on_an_unknown_problem_records_nothing():
    cog = study_cog()
    assert "no longer" in sent(tap(cog, problem=999999))
    assert cog.study.history(MEMBER) == []


def test_failed_tap_is_reported():
    cog = study_cog()
    cog.study.tap = MagicMock(side_effect=RuntimeError("disk is full"))
    text = reply(tap(cog))
    assert "went wrong" in text and "disk" not in text


def test_log_shows_what_was_written_last_time():
    cog = study_cog()
    attempt = log(cog, days_ago=3)
    cog.study.set_note(MEMBER, attempt.id, "shrink the window")
    second = log(cog, days_ago=2)
    cog.study.save_explanation(MEMBER, second.id, "hash map", "O(n)", "O(1)")

    text = sent(run(cog.log, cog, "1", choice(Result.SOLVED), "new note"))

    assert "Last time" in text
    assert "shrink the window" in text and "hash map" in text
    assert "new note" not in text
    assert cog.study.note(3) == "new note"


def test_long_saved_text_is_shown_in_full():
    cog = study_cog()
    attempt = log(cog, days_ago=1)
    cog.study.set_note(MEMBER, attempt.id, "n" * 500)
    cog.study.save_explanation(MEMBER, attempt.id, "a" * 1500, "t" * 100, "s" * 100)
    for command in (
        lambda: run(cog.log, cog, "1", choice(Result.SOLVED)),
        lambda: run(cog.notes, cog, "1"),
    ):
        text = sent(command())
        assert text.count("a" * 1500) == 1 and "n" * 500 in text


def test_messages_cut_only_lines_too_long_to_send():
    assert messages(["a", "b"]) == ["a\nb"]
    assert "".join(messages(["x" * 4500])).replace("\n", "") == "x" * 4500
    assert all(len(m) <= MESSAGE_LIMIT for m in messages(["x" * 4500, "y" * 1900]))


# --- notes


def test_note_button_opens_the_form_with_the_current_note():
    cog = study_cog()
    attempt = log(cog)
    cog.study.set_note(MEMBER, attempt.id, "old")
    interaction = press(lambda: NoteButton(attempt.id), cog.bot)
    modal = interaction.response.send_modal.await_args.args[0]
    assert modal.note.default == "old"


def test_another_members_note_stays_closed():
    cog = study_cog()
    attempt = log(cog)
    interaction = press(lambda: NoteButton(attempt.id), cog.bot, member=99)
    interaction.response.send_modal.assert_not_awaited()
    assert "isn't yours" in sent(interaction)


@pytest.mark.parametrize("undone, expected", [(False, "Saved"), (True, "undone")])
def test_submitting_a_note(undone, expected):
    cog = study_cog()
    attempt = log(cog)
    interaction = fake_interaction()

    async def flow():
        modal = NoteModal(cog.study, attempt.id)
        modal.note._value = "remember me"
        if undone:
            cog.study.undo(MEMBER, attempt.id)
        await modal.on_submit(interaction)

    asyncio.run(flow())
    assert expected in reply(interaction)
    assert cog.study.note(attempt.id) == ("" if undone else "remember me")


def test_notes_with_nothing_saved():
    cog = study_cog()
    assert "nothing saved" in sent(run(cog.notes, cog, "1"))
    assert "nothing saved" in sent(run(cog.notes, cog, "junk"))


def test_explanation_is_saved_and_counted_once_posted():
    cog = study_cog()
    attempt = log(cog)
    submit(cog, attempt.id, fake_interaction())
    assert cog.study.written(MEMBER, 1)[0].approach == "hash map"
    assert len(cog.study.explained(MEMBER, SERVER)) == 1


def test_refused_explanation_is_saved_but_not_counted():
    cog = study_cog()
    attempt = log(cog)
    interaction = fake_interaction()
    interaction.response.send_message.side_effect = [refusal(), None]
    submit(cog, attempt.id, interaction)
    assert cog.study.written(MEMBER, 1)[0].approach == "hash map"
    assert cog.study.explained(MEMBER, SERVER) == []


# --- message command


@pytest.mark.parametrize("where", ["content", "embed"])
def test_message_command_finds_the_link(where):
    cog = study_cog()
    url = "https://leetcode.com/problems/two-sum"
    embed = discord.Embed(title="x", url=url)
    message = MagicMock(
        content=url if where == "content" else "",
        embeds=[embed] if where == "embed" else [],
    )
    interaction = fake_interaction()
    asyncio.run(cog.log_message(interaction, message))
    assert ids(interaction) == ["log:1:solved", "log:1:struggled", "log:1:failed"]
    assert cog.study.history(MEMBER) == []


def test_message_without_a_problem():
    cog = study_cog()
    interaction = fake_interaction()
    asyncio.run(cog.log_message(interaction, MagicMock(content="hi", embeds=[])))
    assert "no LeetCode problem" in sent(interaction)


# --- choosing what to do


def test_today_merges_a_problem_listed_twice():
    cog = cog_of("LearnCog")
    cog.study.log_attempt(
        MEMBER,
        SERVER,
        1,
        Result.FAILED,
        datetime.now(timezone.utc) - timedelta(days=2),
    )
    now = datetime.now(timezone.utc)
    cog.daily.latest = MagicMock(return_value=MagicMock(problem=1, day=now.date()))
    cog.daily.local_day = MagicMock(return_value=now.date())

    interaction = run(cog.today, cog)

    assert "(review due, daily problem)" in sent(interaction)
    view = interaction.response.send_message.await_args.kwargs["view"]
    assert [o.value for o in view.children[0].item.options] == ["1", "217"]


def test_today_in_direct_messages_for_a_new_member():
    cog = cog_of("LearnCog")
    text = sent(run(cog.today, cog, server=None))
    assert "/help" in text and "217. Contains Duplicate" in text


def test_review_offers_its_problems():
    cog = study_cog()
    log(cog, days_ago=30)
    interaction = run(cog.review, cog)
    assert ids(interaction) == ["pick"]


def test_picking_opens_the_problem():
    cog = study_cog()

    def item():
        select = PickSelect.of([(cog.bot.bank.find(1), "due")])
        select.item._values = ["1"]
        return select

    assert ids(press(item, cog.bot))[0] == "log:1:solved"


def test_path_gives_the_next_problem_without_naming_its_pattern():
    cog = cog_of("LearnCog")
    interaction = run(cog.show_path, cog)
    text = sent(interaction)
    assert "217. Contains Duplicate" in text and "17 New" in text
    assert not any(p.name in text for p in cog.path.patterns)
    assert ids(interaction)[-1] == "pattern:217"


def test_finished_path():
    cog = cog_of("LearnCog")
    for number in cog.path.problems:
        cog.study.log_attempt(
            MEMBER, SERVER, number, Result.SOLVED, datetime.now(timezone.utc)
        )
    assert "tried every problem" in sent(run(cog.show_path, cog))
    sent(run(cog.stats, cog))


def test_reveal_pattern():
    cog = cog_of("LearnCog")
    text = sent(press(lambda: RevealPatternButton(217), cog.bot))
    assert "Arrays & Hashing" in text


@pytest.mark.parametrize("pattern", [p.id for p in make_bot().path.patterns])
def test_every_guide_can_be_shown(pattern):
    cog = cog_of("LearnCog")
    assert "Spot it" in sent(run(cog.pattern, cog, pattern))


def test_unknown_pattern_and_its_suggestions():
    cog = cog_of("LearnCog")
    assert "No such pattern" in sent(run(cog.pattern, cog, "x"))
    found = asyncio.run(cog.pattern_autocomplete(fake_interaction(), "dynamic"))
    assert [c.value for c in found] == ["dp-1d", "dp-2d"]
    everything = asyncio.run(cog.pattern_autocomplete(fake_interaction(), ""))
    assert len(everything) == 17


def test_practice_then_finish():
    cog = cog_of("LearnCog")
    interaction = run(cog.practice, cog, 30)
    text = sent(interaction)
    assert ":R>" in text and "Hashing" not in text
    assert ids(interaction) == ["finish:217"]

    finished = press(lambda: FinishButton(217), cog.bot)
    edit = finished.response.edit_message.await_args.kwargs
    assert "edge cases" in edit["content"] and len(edit["content"]) <= MESSAGE_LIMIT
    assert [i.custom_id for i in edit["view"].children][0] == "log:217:solved"
    assert cog.study.history(MEMBER) == []


def test_help_and_empty_stats():
    cog = cog_of("LearnCog")
    assert "/today" in sent(run(cog.help, cog))
    text = sent(run(cog.stats, cog))
    assert "None started" in text and text.count("🔒") == 5


def test_quest_before_and_after_setup():
    cog = cog_of("LearnCog")
    assert "/setup" in sent(run(cog.quest, cog))
    cog.daily.local_day = MagicMock(return_value=datetime.now(timezone.utc).date())
    assert "0/10" in sent(run(cog.quest, cog))


# --- daily post


def test_daily_post_has_result_buttons():
    cog, channels = posting_cog(1)
    [item] = cog.daily.pending(MONDAY_NOON)
    asyncio.run(cog.post_due(MONDAY_NOON))
    view = channels[10].send.await_args.kwargs["view"]
    assert [i.custom_id for i in view.children][0] == f"log:{item.problem}:solved"


@pytest.mark.parametrize("day, asked", [(0, True), (1, False)])
def test_recap_goes_out_on_mondays_only(day, asked):
    cog, channels = posting_cog(1)
    cog.progress = MagicMock()
    cog.progress.recap.return_value = "recap"
    asyncio.run(cog.post_due(MONDAY_NOON + timedelta(days=day)))
    content = channels[10].send.await_args.kwargs["content"]
    assert content == ("recap" if asked else None)


def test_failed_recap_does_not_stop_the_daily():
    cog, channels = posting_cog(1)
    cog.progress = MagicMock()
    cog.progress.recap.side_effect = RuntimeError("boom")
    asyncio.run(cog.post_due(MONDAY_NOON))
    assert channels[10].send.await_args.kwargs["content"] is None
    assert isinstance(cog, DailyCog) and cog.daily.latest(1)


# --- reminders


def test_remind_time_and_off():
    cog = cog_of("UpkeepCog")
    cog.daily.server_timezone = MagicMock(return_value="Asia/Tokyo")
    assert "Asia/Tokyo" in sent(run(cog.remind_time, cog, "19:00"))
    assert "isn't a time" in sent(run(cog.remind_time, cog, "7pm"))
    assert "are off" in sent(run(cog.remind_off, cog))
    assert "no reminder" in sent(run(cog.remind_off, cog))


def test_reminder_failures_are_contained():
    cog = cog_of("UpkeepCog")
    cog.reminders = MagicMock()
    cog.reminders.claim.return_value = [(1, 1), (2, 2), (3, 3)]
    closed = discord.Forbidden(MagicMock(status=403, reason="no"), "closed")
    users = {
        1: MagicMock(send=AsyncMock(side_effect=closed)),
        2: MagicMock(send=AsyncMock(side_effect=refusal())),
        3: MagicMock(send=AsyncMock()),
    }
    cog.bot.get_user = MagicMock(return_value=None)
    cog.bot.fetch_user = AsyncMock(side_effect=users.get)

    asyncio.run(cog.send_reminders(MONDAY_NOON))

    cog.reminders.remove.assert_called_once_with(1)
    assert "3 problems are due" in users[3].send.await_args.args[0]
