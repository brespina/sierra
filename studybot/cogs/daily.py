"""Slash commands for the daily problem, and the timer that posts it."""

import logging
import re
from datetime import date, datetime, time, timezone
from zoneinfo import available_timezones

import discord
from discord import app_commands
from discord.ext import commands, tasks

from studybot.cogs.components import result_view
from studybot.cogs.problems import build_embed
from studybot.cogs.study import timezone_choices
from studybot.daily import Pending

# what the bot needs in the daily channel to post there and run the thread
REQUIRED_PERMISSIONS = (
    "view_channel",
    "send_messages",
    "embed_links",
    "create_public_threads",
    "send_messages_in_threads",
)
POST_TIME = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]")  # HH:MM, 24-hour

log = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


class DailyCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.daily = bot.daily
        self.progress = bot.progress
        # sent but not yet recorded: (server, day) -> (channel, message). It lives
        # only in memory, so a restart before the record succeeds sends again.
        self._unrecorded: dict[tuple[int, date], tuple[int, int]] = {}

    async def cog_load(self):
        if self.bot.start_timer:
            self.post_loop.start()

    async def cog_unload(self):
        self.post_loop.cancel()

    @app_commands.command(
        name="setup", description="Set where and when the daily problem posts"
    )
    @app_commands.describe(
        channel="Channel to post in",
        post_time="24-hour time as HH:MM, such as 09:00",
        zone="A timezone name, such as Europe/London",
    )
    @app_commands.rename(post_time="time", zone="timezone")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    async def setup_daily(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel,
        post_time: str,
        zone: str,
    ):
        granted = channel.permissions_for(interaction.guild.me)
        missing = [
            name for name in REQUIRED_PERMISSIONS if not getattr(granted, name)
        ]
        if not POST_TIME.fullmatch(post_time):
            text = (
                f"'{post_time[:100]}' isn't a time. "
                "Use 24-hour HH:MM, such as 09:00 or 18:30."
            )
        # only the names that autocomplete offers
        elif zone not in available_timezones():
            text = f"Unknown timezone '{zone[:100]}'. Pick one of the suggestions."
        elif missing:
            text = f"I'm missing permissions in {channel.mention}: " + ", ".join(
                missing
            )
        else:
            self.daily.configure(
                interaction.guild_id, channel.id, time.fromisoformat(post_time), zone
            )
            text = (
                f"The daily problem will post in {channel.mention} "
                f"at {post_time} ({zone})."
            )
        await interaction.response.send_message(text, ephemeral=True)

    @setup_daily.autocomplete("zone")
    async def setup_timezone_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        return timezone_choices(current)

    @app_commands.command(name="daily", description="Show the latest daily problem")
    @app_commands.guild_only()
    async def show_daily(self, interaction: discord.Interaction):
        server_id = interaction.guild_id
        upcoming = self.daily.next_post(server_id, _now())
        if upcoming is None:
            await interaction.response.send_message(
                "No daily problem is set up here. "
                "Someone with Manage Server can run /setup.",
                ephemeral=True,
            )
            return

        latest = self.daily.latest(server_id)
        if latest is None:
            text = "No daily problem has been posted yet."
        else:
            problem = self.bot.bank.find(latest.problem)
            title = f"{problem.number}. {problem.title}" if problem else latest.problem
            # links the message, which exists even if its thread was never created
            link = (
                f"https://discord.com/channels/{server_id}"
                f"/{latest.channel_id}/{latest.message_id}"
            )
            text = f"Daily problem for {latest.day.isoformat()}: {title}\n{link}"
        await interaction.response.send_message(
            f"{text}\nNext post: {discord.utils.format_dt(upcoming)}"
        )

    async def post_due(self, now: datetime) -> None:
        """Send every due daily problem; one server's failure leaves the rest."""
        # first, and not driven by pending, which moves on when the day changes
        for server_id, day in list(self._unrecorded):
            self._record(server_id, day)
        for item in self.daily.pending(now):
            if (item.server_id, item.day) in self._unrecorded:
                continue  # already sent
            try:
                await self._post(item)
            except Exception:
                log.exception("Daily problem failed for server %s", item.server_id)

    async def _post(self, item: Pending) -> None:
        problem = self.bot.bank.find(item.problem)
        channel = self.bot.get_channel(item.channel_id)
        if channel is None:
            channel = await self.bot.fetch_channel(item.channel_id)
        message = await channel.send(
            content=self._recap(item),
            embed=build_embed(problem),
            view=result_view(problem.number),
            allowed_mentions=discord.AllowedMentions.none(),
        )
        # noted before anything else can fail, so this run never sends the day again
        self._unrecorded[item.server_id, item.day] = (channel.id, message.id)
        self._record(item.server_id, item.day)
        await message.create_thread(name=f"Daily: {problem.title}"[:100])

    def _recap(self, item: Pending) -> str | None:
        """Mondays look back at the quest, in the same message so it is sent once."""
        if item.day.weekday() != 0:
            return None
        try:
            return self.progress.recap(item.server_id, item.day)
        except Exception:
            log.exception("Quest recap failed for server %s", item.server_id)
            return None

    def _record(self, server_id: int, day: date) -> None:
        """Mark a sent problem posted, keeping it to try again if that fails."""
        try:
            self.daily.mark_posted(server_id, day, *self._unrecorded[server_id, day])
        except Exception:
            log.exception(
                "Sent the daily problem of server %s for %s but could not record it",
                server_id,
                day,
            )
        else:
            del self._unrecorded[server_id, day]

    @tasks.loop(minutes=1)
    async def post_loop(self):
        try:
            await self.post_due(_now())
        except Exception:
            # an error that escaped would stop the loop until the next restart
            log.exception("Daily posting failed; trying again in a minute")

    @post_loop.before_loop
    async def before_post_loop(self):
        await self.bot.wait_until_ready()
