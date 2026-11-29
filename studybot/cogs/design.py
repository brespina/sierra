"""The /design command, and the components that reveal and score a checklist."""

import functools
import logging
from collections.abc import Container
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands

from studybot.design import CATEGORIES, DesignPrompt

PROMPT_ID = r"(?P<id>[a-z0-9-]{1,60})"
MESSAGE_LIMIT = 2000  # characters Discord allows in one message

UNKNOWN_PROMPT = (
    "That design prompt is no longer in the design bank. Run /design for another."
)
COMPONENT_FAILED = "Something went wrong. Please try again."

log = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _by_category(prompt: DesignPrompt, skip: Container[int] = ()) -> list[str]:
    """The points whose indexes aren't in `skip`, listed under category headings."""
    lines = []
    for category in CATEGORIES:
        points = [
            f"• {point.text}"
            for index, point in enumerate(prompt.checklist)
            if point.category == category and index not in skip
        ]
        if points:
            lines += [f"**{category[0].upper()}{category[1:]}**", *points]
    return lines


def _messages(lines: list[str]) -> list[str]:
    """Join lines into as few messages as the limit allows, never cutting a line."""
    messages: list[str] = []
    for line in lines:
        if messages and len(messages[-1]) + 1 + len(line) <= MESSAGE_LIMIT:
            messages[-1] += "\n" + line
        else:
            messages.append(line)
    return messages


def _reports_errors(callback):
    """Tell the member when a component fails; discord.py would only log it."""

    @functools.wraps(callback)
    async def wrapped(self, interaction: discord.Interaction):
        try:
            await callback(self, interaction)
        except Exception:
            log.exception("Design component %s failed", self.custom_id)
            if interaction.response.is_done():
                send = interaction.followup.send
            else:
                send = interaction.response.send_message
            await send(COMPONENT_FAILED, ephemeral=True)

    return wrapped


class RevealButton(
    discord.ui.DynamicItem[discord.ui.Button], template=f"reveal:{PROMPT_ID}"
):
    """Carries the prompt ID in its custom ID, so it works after a restart."""

    def __init__(self, prompt_id: str):
        super().__init__(
            discord.ui.Button(
                label="Reveal checklist",
                style=discord.ButtonStyle.primary,
                custom_id=f"reveal:{prompt_id}",
            )
        )
        self.prompt_id = prompt_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["id"])

    @_reports_errors
    async def callback(self, interaction: discord.Interaction):
        cog = interaction.client.get_cog(DesignCog.__name__)
        await cog.reveal(interaction, self.prompt_id)


class ScoreSelect(
    discord.ui.DynamicItem[discord.ui.Select], template=f"score:{PROMPT_ID}"
):
    """Where a member ticks the points they covered; option values are indexes."""

    def __init__(self, prompt_id: str, options: list[discord.SelectOption]):
        super().__init__(
            discord.ui.Select(
                custom_id=f"score:{prompt_id}",
                placeholder="Tick the points you covered",
                min_values=1,
                max_values=len(options),
                options=options,
            )
        )
        self.prompt_id = prompt_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["id"], item.options)

    @_reports_errors
    async def callback(self, interaction: discord.Interaction):
        cog = interaction.client.get_cog(DesignCog.__name__)
        covered = {int(value) for value in self.item.values}
        await cog.score(interaction, self.prompt_id, covered)


class ScoreNoneButton(
    discord.ui.DynamicItem[discord.ui.Button], template=f"score-none:{PROMPT_ID}"
):
    """The score a select can't give, since it needs at least one choice."""

    def __init__(self, prompt_id: str):
        super().__init__(
            discord.ui.Button(
                label="I covered none",
                style=discord.ButtonStyle.secondary,
                custom_id=f"score-none:{prompt_id}",
            )
        )
        self.prompt_id = prompt_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["id"])

    @_reports_errors
    async def callback(self, interaction: discord.Interaction):
        cog = interaction.client.get_cog(DesignCog.__name__)
        await cog.score(interaction, self.prompt_id, set())


class DesignCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.study = bot.study
        self.daily = bot.daily

    async def cog_load(self):
        self.bot.add_dynamic_items(RevealButton, ScoreSelect, ScoreNoneButton)

    @app_commands.command(name="design", description="Practise a system design prompt")
    async def design(self, interaction: discord.Interaction):
        done = self.study.designs_done(interaction.user.id)
        prompt = self.bot.designs.next_prompt(done, self.bot.rng)
        view = discord.ui.View(timeout=None)
        view.add_item(RevealButton(prompt.id))
        await interaction.response.send_message(
            embed=discord.Embed(title=prompt.title, description=prompt.brief),
            view=view,
            ephemeral=True,
        )

    async def reveal(self, interaction: discord.Interaction, prompt_id: str):
        """Show a prompt's checklist, with the controls that score it."""
        prompt = self.bot.designs.get(prompt_id)
        if prompt is None:
            await interaction.response.send_message(UNKNOWN_PROMPT, ephemeral=True)
            return

        options = [
            discord.SelectOption(
                label=point.text, value=str(index), description=point.category
            )
            for index, point in enumerate(prompt.checklist)
        ]
        view = discord.ui.View(timeout=None)
        view.add_item(ScoreSelect(prompt.id, options))
        view.add_item(ScoreNoneButton(prompt.id))
        await interaction.response.send_message(
            embed=discord.Embed(
                title=f"Checklist: {prompt.title}",
                description="\n".join(_by_category(prompt)),
            ),
            view=view,
            ephemeral=True,
        )

    async def score(
        self, interaction: discord.Interaction, prompt_id: str, covered: set[int]
    ):
        """Save a design session and show the member what they missed."""
        prompt = self.bot.designs.get(prompt_id)
        if prompt is None:
            await interaction.response.send_message(UNKNOWN_PROMPT, ephemeral=True)
            return

        total = len(prompt.checklist)
        # a select sent before the checklist was shortened can name missing points
        covered = covered & set(range(total))
        server_id = interaction.guild_id
        self.study.record_design(
            interaction.user.id,
            server_id,
            prompt.id,
            covered,
            _now(),
            default_tz=self.daily.server_timezone(server_id) or "UTC",
        )
        lines = [f"{prompt.title}: you covered {len(covered)} of {total} points."]
        missed = _by_category(prompt, skip=covered)
        lines += ["Missed:", *missed] if missed else ["That's the whole checklist."]
        first, *rest = _messages(lines)
        await interaction.response.send_message(first, ephemeral=True)
        for text in rest:
            await interaction.followup.send(text, ephemeral=True)
