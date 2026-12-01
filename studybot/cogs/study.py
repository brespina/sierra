"""Slash commands for a member's own study history, and sharing explanations."""

from dataclasses import replace
from datetime import datetime, timezone
from zoneinfo import available_timezones

import discord
from discord import app_commands
from discord.ext import commands

from studybot.cogs.components import (
    ITEMS,
    UNKNOWN_PROBLEM,
    Form,
    NoteButton,
    PickSelect,
    reports_errors,
    send_private,
    view_of,
)
from studybot.cogs.learn import open_problem
from studybot.formatting import explanation_message
from studybot.problems import Problem
from studybot.study import Attempt, Result, Study, Written

REVIEW_LIMIT = 10
NOTE_LIMIT = 500
NOTES_SHOWN = 10

RESULT_CHOICES = [
    app_commands.Choice(name="Solved", value=Result.SOLVED.value),
    app_commands.Choice(
        name="Struggled (needed help or found it very hard)",
        value=Result.STRUGGLED.value,
    ),
    app_commands.Choice(name="Failed", value=Result.FAILED.value),
]

CANNOT_EXPLAIN = (
    "That attempt can't be explained: it was undone, it isn't yours, "
    "or its problem is no longer in the problem bank."
)
NOT_YOUR_ATTEMPT = "That attempt was undone or isn't yours."
POST_REFUSED = (
    "Discord refused the explanation, so it wasn't posted (it is in your /notes). "
    "If it is very long, shorten it and press Explain again."
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _days(count: int) -> str:
    return f"{count} day" if count == 1 else f"{count} days"


def timezone_choices(current: str) -> list[app_commands.Choice[str]]:
    """Autocomplete suggestions for a timezone option."""
    needle = current.strip().lower().replace(" ", "_")  # as the names spell it
    names = [name for name in sorted(available_timezones()) if needle in name.lower()]
    return [app_commands.Choice(name=name, value=name) for name in names[:25]]


class ExplanationModal(Form, title="Explain your approach"):
    approach = discord.ui.TextInput(
        label="Approach", style=discord.TextStyle.paragraph, max_length=1500
    )
    time_complexity = discord.ui.TextInput(label="Time complexity", max_length=100)
    space_complexity = discord.ui.TextInput(label="Space complexity", max_length=100)

    def __init__(self, cog: "StudyCog", attempt_id: int):
        super().__init__()
        self.cog = cog
        self.attempt_id = attempt_id

    async def on_submit(self, interaction: discord.Interaction):
        await self.cog.publish_explanation(
            interaction,
            self.attempt_id,
            self.approach.value,
            self.time_complexity.value,
            self.space_complexity.value,
        )


class NoteModal(Form, title="Your private note"):
    note = discord.ui.TextInput(
        label="Note (leave blank to clear)",
        style=discord.TextStyle.paragraph,
        max_length=NOTE_LIMIT,
        required=False,
    )

    def __init__(self, study: Study, attempt_id: int):
        super().__init__()
        self.study = study
        self.attempt_id = attempt_id
        self.note.default = study.note(attempt_id)

    async def on_submit(self, interaction: discord.Interaction):
        # the attempt may have been undone while the form was open
        saved = self.study.set_note(
            interaction.user.id, self.attempt_id, self.note.value
        )
        if not saved:
            text = NOT_YOUR_ATTEMPT
        elif self.note.value.strip():
            text = "Saved. You'll see it when you next log this problem."
        else:
            text = "Note cleared."
        await interaction.response.send_message(text, ephemeral=True)


def _written_lines(written: Written, *, explanation: bool = True) -> list[str]:
    attempt = written.attempt
    when = f"{attempt.local_date.isoformat()}, {attempt.result.value}"
    lines = []
    if written.note:
        lines.append(f"📝 Note ({when}): {written.note}")
    if explanation and written.approach:
        lines += [
            f"💬 Explanation ({when}): {written.approach}",
            f"Time {written.time_complexity}, space {written.space_complexity}",
        ]
    return lines


class ExplainButton(
    discord.ui.DynamicItem[discord.ui.Button], template=r"explain:(?P<id>[0-9]+)"
):
    """Carries the attempt ID in its custom ID, so it works after a restart."""

    def __init__(self, attempt_id: int):
        super().__init__(
            discord.ui.Button(
                label="Explain",
                style=discord.ButtonStyle.primary,
                custom_id=f"explain:{attempt_id}",
            )
        )
        self.attempt_id = attempt_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    @reports_errors
    async def callback(self, interaction: discord.Interaction):
        cog = interaction.client.get_cog(StudyCog.__name__)
        await cog.open_explanation(interaction, self.attempt_id)


class ConfirmUndo(discord.ui.View):
    """Removes the attempt that was shown, if it is still the member's latest."""

    def __init__(self, study: Study, attempt_id: int):
        super().__init__(timeout=60)
        self.study = study
        self.attempt_id = attempt_id

    @discord.ui.button(label="Confirm", style=discord.ButtonStyle.danger)
    async def confirm(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if self.study.undo(interaction.user.id, self.attempt_id):
            text = "Removed that attempt."
        else:
            text = (
                "Your latest attempt has changed, so nothing was removed. "
                "Run /undo again."
            )
        self.stop()
        await interaction.response.edit_message(content=text, view=None)


class StudyCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.study = bot.study
        self.daily = bot.daily
        # context menus can't be declared with a decorator inside a class
        self.log_link = app_commands.ContextMenu(
            name="Log LeetCode problem", callback=self.log_message
        )

    async def cog_load(self):
        self.bot.add_dynamic_items(ExplainButton, *ITEMS)
        self.bot.tree.add_command(self.log_link)

    async def cog_unload(self):
        self.bot.tree.remove_command(self.log_link.name, type=self.log_link.type)

    @app_commands.command(name="log", description="Record an attempt at a problem")
    @app_commands.describe(
        problem="Problem number or title",
        result="How it went",
        note="A private reminder for next time",
    )
    @app_commands.choices(result=RESULT_CHOICES)
    async def log(
        self,
        interaction: discord.Interaction,
        problem: str,
        result: app_commands.Choice[str],
        note: app_commands.Range[str, 0, NOTE_LIMIT] | None = None,
    ):
        found = self.bot.bank.parse(problem)
        if found is None:
            await interaction.response.send_message(
                f"No problem matches '{problem[:100]}'. "
                "Pick a suggestion or type the problem's number.",
                ephemeral=True,
            )
            return

        server_id = interaction.guild_id
        attempt, due = self.study.log_attempt(
            interaction.user.id,
            server_id,
            found.number,
            Result(result.value),
            _now(),
            default_tz=self.daily.server_timezone(server_id) or "UTC",
            note=note,
        )
        await self._reply_logged(interaction, attempt, due, "Logged")

    async def tap(
        self, interaction: discord.Interaction, number: int, result: Result
    ):
        """Answer a press of a result button, which anyone who can see it may press."""
        if self.bot.bank.find(number) is None:
            await send_private(interaction, [UNKNOWN_PROBLEM])
            return
        server_id = interaction.guild_id
        attempt, due, outcome = self.study.tap(
            interaction.user.id,
            server_id,
            number,
            result,
            _now(),
            default_tz=self.daily.server_timezone(server_id) or "UTC",
        )
        verb = {"new": "Logged", "same": "Already logged", "changed": "Changed"}
        await self._reply_logged(interaction, attempt, due, verb[outcome])

    async def _reply_logged(
        self, interaction: discord.Interaction, attempt: Attempt, due, verb: str
    ):
        link = "to" if verb == "Changed" else "as"
        lines = [
            f"{verb} {self._label(attempt.problem)} {link} {attempt.result.value}. "
            f"Due for review on {due.isoformat()}."
        ]
        # the latest of each kind, which may come from different attempts
        before = self.study.written(
            attempt.member_id, attempt.problem, before=attempt.id
        )
        noted = next((w for w in before if w.note), None)
        explained = next((w for w in before if w.approach), None)
        if before:
            lines.append("**Last time**")
        if noted:
            lines += _written_lines(noted, explanation=noted is explained)
        if explained and explained is not noted:
            lines += _written_lines(replace(explained, note=None))
        buttons = [NoteButton(attempt.id)]
        if interaction.guild_id is not None:  # nobody to explain to in direct messages
            buttons.append(ExplainButton(attempt.id))
        await send_private(interaction, lines, view=view_of(*buttons))

    async def log_message(
        self, interaction: discord.Interaction, message: discord.Message
    ):
        """Open the LeetCode problem a message links to."""
        texts = [message.content]
        for embed in message.embeds:  # the daily post's link is only in its embed
            texts += [embed.url or "", embed.title or "", embed.description or ""]
        problem = self.bot.bank.in_text("\n".join(texts))
        if problem is None:
            await send_private(
                interaction, ["I found no LeetCode problem I know in that message."]
            )
            return
        await open_problem(interaction, problem)

    async def open_problem(self, interaction: discord.Interaction, number: int):
        await open_problem(interaction, self.bot.bank.find(number))

    async def open_note(self, interaction: discord.Interaction, attempt_id: int):
        attempt = self.study.attempt(attempt_id)
        if attempt is None or attempt.member_id != interaction.user.id:
            await send_private(interaction, [NOT_YOUR_ATTEMPT])
            return
        await interaction.response.send_modal(NoteModal(self.study, attempt_id))

    @app_commands.command(name="notes", description="What you wrote about a problem")
    @app_commands.describe(problem="Problem number or title")
    async def notes(self, interaction: discord.Interaction, problem: str):
        found = self.bot.bank.parse(problem)
        written = (
            self.study.written(interaction.user.id, found.number) if found else []
        )
        if not written:
            await send_private(interaction, ["You have nothing saved for that."])
            return
        lines = [f"**{self._label(found.number)}**"]
        for item in written[:NOTES_SHOWN]:
            lines += _written_lines(item)
        if len(written) > NOTES_SHOWN:
            lines.append(f"{len(written) - NOTES_SHOWN} older not shown.")
        await send_private(interaction, lines)

    @notes.autocomplete("problem")
    async def notes_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        return await self.problem_autocomplete(interaction, current)

    @log.autocomplete("problem")
    async def problem_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        return [
            app_commands.Choice(
                name=f"{p.number}. {p.title}"[:100], value=str(p.number)
            )
            for p in self.bot.bank.search(current)
        ]

    @app_commands.command(name="review", description="List problems due for review")
    async def review(self, interaction: discord.Interaction):
        member_id, now = interaction.user.id, _now()
        due = self.study.due(member_id, now)
        extras = {}
        if due:
            shown = due[:REVIEW_LIMIT]
            header = f"Due for review: {len(due)}"
            if len(due) > len(shown):
                header += f" (showing the {len(shown)} most overdue)"
            lines = [header]
            lines += [
                f"• {self._label(d.problem)} (due {d.due.isoformat()})" for d in shown
            ]
            text = "\n".join(lines)
            known = [
                (problem, f"due {d.due.isoformat()}")
                for d in shown
                if (problem := self.bot.bank.find(d.problem))
            ]
            if known:
                extras["view"] = view_of(PickSelect.of(known))
        elif next_due := self.study.next_due(member_id, now):
            text = f"Nothing is due. Your next review is on {next_due.isoformat()}."
        else:
            text = "You haven't logged any problems yet. Start with /log."
        await interaction.response.send_message(text, ephemeral=True, **extras)

    @app_commands.command(name="undo", description="Remove your most recent attempt")
    async def undo(self, interaction: discord.Interaction):
        attempt = self.study.last_attempt(interaction.user.id)
        if attempt is None:
            await interaction.response.send_message(
                "You have no attempts to undo.", ephemeral=True
            )
            return

        await interaction.response.send_message(
            f"Remove your latest attempt? {self._label(attempt.problem)}, "
            f"{attempt.result.value} on {attempt.local_date.isoformat()}. "
            "Its note and saved explanation go too; a posted explanation stays.",
            view=ConfirmUndo(self.study, attempt.id),
            ephemeral=True,
        )

    @app_commands.command(
        name="streak", description="Show your current and longest streak"
    )
    async def streak(self, interaction: discord.Interaction):
        streak = self.study.streak(interaction.user.id, _now())
        await interaction.response.send_message(
            f"Current streak: {_days(streak.current)}. "
            f"Longest: {_days(streak.longest)}.",
            ephemeral=True,
        )

    @app_commands.command(name="timezone", description="Set your timezone")
    @app_commands.describe(zone="A timezone name, such as Europe/London")
    async def set_timezone(self, interaction: discord.Interaction, zone: str):
        # only the names that autocomplete offers
        if zone in available_timezones():
            self.study.set_timezone(interaction.user.id, zone)
            text = f"Your timezone is now {zone}."
        else:
            text = f"Unknown timezone '{zone[:100]}'. Pick one of the suggestions."
        await interaction.response.send_message(text, ephemeral=True)

    @set_timezone.autocomplete("zone")
    async def timezone_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        return timezone_choices(current)

    async def open_explanation(
        self, interaction: discord.Interaction, attempt_id: int
    ):
        """Answer a press of an attempt's Explain button."""
        if self._explainable(interaction.user.id, attempt_id) is None:
            await interaction.response.send_message(CANNOT_EXPLAIN, ephemeral=True)
            return
        await interaction.response.send_modal(ExplanationModal(self, attempt_id))

    async def publish_explanation(
        self,
        interaction: discord.Interaction,
        attempt_id: int,
        approach: str,
        time_complexity: str,
        space_complexity: str,
    ):
        """Share a submitted explanation: in the daily thread, or as a public reply."""
        # the attempt may have been undone while the form was open
        found = self._explainable(interaction.user.id, attempt_id)
        if found is None:
            await interaction.response.send_message(CANNOT_EXPLAIN, ephemeral=True)
            return

        attempt, problem = found
        member_id, server_id = interaction.user.id, interaction.guild_id
        # saved first, so a refused post doesn't lose what they typed
        self.study.save_explanation(
            member_id, attempt_id, approach, time_complexity, space_complexity
        )
        content = explanation_message(
            interaction.user.display_name,
            problem,
            approach,
            time_complexity,
            space_complexity,
        )
        options = {
            "allowed_mentions": discord.AllowedMentions.none(),
            "suppress_embeds": True,
        }
        reply = interaction.response.send_message
        daily = self.daily.latest(interaction.guild_id)
        if daily is not None and daily.problem == attempt.problem:
            # reaching the thread can take longer than the 3 seconds we have to answer
            await interaction.response.defer()
            try:
                # the thread started from a message shares that message's ID
                thread = self.bot.get_channel(daily.message_id)
                if thread is None:
                    thread = await self.bot.fetch_channel(daily.message_id)
                await thread.send(content, **options)
            except discord.HTTPException:
                reply = interaction.followup.send
            else:
                self.study.mark_explained(member_id, attempt_id, server_id, _now())
                await interaction.followup.send(
                    f"Posted in <#{daily.message_id}>.", ephemeral=True
                )
                return

        try:
            await reply(content, **options)
        except discord.HTTPException:
            # Discord may count length differently from us and refuse the message
            await reply(POST_REFUSED, ephemeral=True)
        else:
            self.study.mark_explained(member_id, attempt_id, server_id, _now())

    def _explainable(
        self, member_id: int, attempt_id: int
    ) -> tuple[Attempt, Problem] | None:
        """The member's own attempt and its problem, if it can be explained."""
        attempt = self.study.attempt(attempt_id)
        if attempt is None or attempt.member_id != member_id:
            return None
        problem = self.bot.bank.find(attempt.problem)
        return (attempt, problem) if problem else None

    def _label(self, number: int) -> str:
        problem = self.bot.bank.find(number)
        return f"{number}. {problem.title}" if problem else str(number)
