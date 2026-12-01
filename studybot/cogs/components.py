"""Buttons, menus and message helpers shared by the cogs.

Each button carries what it needs in its custom ID, so it works after a restart.
"""

import functools
import logging
from collections.abc import Iterable

import discord

from studybot.problems import Problem
from studybot.study import Result

MESSAGE_LIMIT = 2000  # characters Discord allows in one message
LINE_LIMIT = 1900
OPTION_LIMIT = 100  # characters Discord allows in a menu option's label
COMPONENT_FAILED = "Something went wrong. Please try again."
UNKNOWN_PROBLEM = "That problem is no longer in the problem bank."

RESULT_STYLES = {
    Result.SOLVED: discord.ButtonStyle.success,
    Result.STRUGGLED: discord.ButtonStyle.secondary,
    Result.FAILED: discord.ButtonStyle.danger,
}

log = logging.getLogger(__name__)


async def report_failure(interaction: discord.Interaction, what: str) -> None:
    """Call from an except block: log the error and tell the member."""
    log.exception("%s failed", what)
    if interaction.response.is_done():
        send = interaction.followup.send
    else:
        send = interaction.response.send_message
    await send(COMPONENT_FAILED, ephemeral=True)


def reports_errors(callback):
    """Tell the member when a component fails; discord.py would only log it."""

    @functools.wraps(callback)
    async def wrapped(self, interaction: discord.Interaction):
        try:
            await callback(self, interaction)
        except Exception:
            await report_failure(interaction, f"Component {self.custom_id}")

    return wrapped


class Form(discord.ui.Modal):
    """A modal that tells the member when submitting it fails."""

    async def on_error(self, interaction: discord.Interaction, error: Exception):
        try:
            raise error
        except Exception:
            await report_failure(interaction, f"Form {self.title}")


def messages(lines: Iterable[str]) -> list[str]:
    """Join lines into as few messages as the limit allows, cutting only long ones."""
    pieces = [
        line[start : start + LINE_LIMIT]
        for line in lines
        for start in range(0, max(len(line), 1), LINE_LIMIT)
    ]
    found: list[str] = []
    for piece in pieces:
        if found and len(found[-1]) + 1 + len(piece) <= MESSAGE_LIMIT:
            found[-1] += "\n" + piece
        else:
            found.append(piece)
    return found


async def send_private(
    interaction: discord.Interaction, lines: Iterable[str], **extras
) -> None:
    """Reply to the member alone, continuing in more messages if it is long."""
    options = {
        "ephemeral": True,
        "suppress_embeds": True,
        "allowed_mentions": discord.AllowedMentions.none(),
    }
    first, *rest = messages(lines)
    await interaction.response.send_message(first, **options, **extras)
    for text in rest:
        await interaction.followup.send(text, **options)


def view_of(*items: discord.ui.Item) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    for item in items:
        view.add_item(item)
    return view


class ResultButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"log:(?P<id>[0-9]{1,6}):(?P<result>solved|struggled|failed)",
):
    def __init__(self, problem: int, result: Result):
        super().__init__(
            discord.ui.Button(
                label=result.value.capitalize(),
                style=RESULT_STYLES[result],
                custom_id=f"log:{problem}:{result.value}",
            )
        )
        self.problem = problem
        self.result = result

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]), Result(match["result"]))

    @reports_errors
    async def callback(self, interaction: discord.Interaction):
        cog = interaction.client.get_cog("StudyCog")
        await cog.tap(interaction, self.problem, self.result)


class NoteButton(
    discord.ui.DynamicItem[discord.ui.Button], template=r"note:(?P<id>[0-9]+)"
):
    def __init__(self, attempt_id: int):
        super().__init__(
            discord.ui.Button(
                label="Note",
                emoji="📝",
                style=discord.ButtonStyle.secondary,
                custom_id=f"note:{attempt_id}",
            )
        )
        self.attempt_id = attempt_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    @reports_errors
    async def callback(self, interaction: discord.Interaction):
        cog = interaction.client.get_cog("StudyCog")
        await cog.open_note(interaction, self.attempt_id)


class RevealPatternButton(
    discord.ui.DynamicItem[discord.ui.Button], template=r"pattern:(?P<id>[0-9]{1,6})"
):
    def __init__(self, problem: int):
        super().__init__(
            discord.ui.Button(
                label="Reveal pattern",
                emoji="💡",
                style=discord.ButtonStyle.secondary,
                custom_id=f"pattern:{problem}",
            )
        )
        self.problem = problem

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    @reports_errors
    async def callback(self, interaction: discord.Interaction):
        cog = interaction.client.get_cog("LearnCog")
        await cog.reveal_pattern(interaction, self.problem)


class FinishButton(
    discord.ui.DynamicItem[discord.ui.Button], template=r"finish:(?P<id>[0-9]{1,6})"
):
    def __init__(self, problem: int):
        super().__init__(
            discord.ui.Button(
                label="Finish",
                style=discord.ButtonStyle.primary,
                custom_id=f"finish:{problem}",
            )
        )
        self.problem = problem

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    @reports_errors
    async def callback(self, interaction: discord.Interaction):
        cog = interaction.client.get_cog("LearnCog")
        await cog.finish(interaction, self.problem)


class PickSelect(discord.ui.DynamicItem[discord.ui.Select], template=r"pick"):
    """Opens a problem chosen from a list; option values are problem numbers."""

    def __init__(self, options: list[discord.SelectOption]):
        super().__init__(
            discord.ui.Select(
                custom_id="pick", placeholder="Open a problem", options=options
            )
        )

    @classmethod
    def of(cls, problems: Iterable[tuple[Problem, str]]) -> "PickSelect":
        """One option for each problem, with a short description."""
        return cls(
            [
                discord.SelectOption(
                    label=f"{p.number}. {p.title}"[:OPTION_LIMIT],
                    value=str(p.number),
                    description=why[:OPTION_LIMIT],
                )
                for p, why in problems
            ]
        )

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(item.options)

    @reports_errors
    async def callback(self, interaction: discord.Interaction):
        cog = interaction.client.get_cog("StudyCog")
        await cog.open_problem(interaction, int(self.item.values[0]))


ITEMS = (ResultButton, NoteButton, RevealPatternButton, FinishButton, PickSelect)


def result_buttons(problem: int) -> list[ResultButton]:
    return [ResultButton(problem, result) for result in Result]


def result_view(problem: int) -> discord.ui.View:
    """The panel that records how a problem went."""
    return view_of(*result_buttons(problem))
