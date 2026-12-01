"""The /remind commands, and the timers for reminders and backups."""

import asyncio
import logging
from datetime import datetime, time, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks

from studybot import backup
from studybot.cogs.components import send_private
from studybot.cogs.daily import POST_TIME

log = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


class UpkeepCog(commands.Cog):
    remind = app_commands.Group(
        name="remind", description="A daily direct message when reviews are due"
    )

    def __init__(self, bot):
        self.bot = bot
        self.study = bot.study
        self.daily = bot.daily
        self.reminders = bot.reminders

    async def cog_load(self):
        if self.bot.start_timer:
            self.remind_loop.start()
            self.backup_loop.start()

    async def cog_unload(self):
        self.remind_loop.cancel()
        self.backup_loop.cancel()

    @remind.command(name="time", description="Get reminded at this time")
    @app_commands.describe(at="24-hour time as HH:MM, such as 19:00")
    @app_commands.rename(at="time")
    async def remind_time(self, interaction: discord.Interaction, at: str):
        if not POST_TIME.fullmatch(at):
            text = f"'{at[:100]}' isn't a time. Use 24-hour HH:MM, such as 19:00."
        else:
            member_id = interaction.user.id
            tz = self.daily.server_timezone(interaction.guild_id) or "UTC"
            self.study.ensure_member(member_id, tz)
            self.reminders.set(member_id, time.fromisoformat(at))
            text = (
                f"I'll message you at {at} ({self.study.timezone(member_id)}) on days "
                "when reviews are due and you haven't studied. /remind off stops it, "
                "/timezone changes the zone."
            )
        await send_private(interaction, [text])

    @remind.command(name="off", description="Stop the reminders")
    async def remind_off(self, interaction: discord.Interaction):
        removed = self.reminders.remove(interaction.user.id)
        await send_private(
            interaction,
            ["Reminders are off." if removed else "You have no reminder set."],
        )

    async def send_reminders(self, now: datetime) -> None:
        """Message every claimed member; one failure leaves the rest."""
        for member_id, due in self.reminders.claim(now):
            try:
                user = self.bot.get_user(member_id)
                if user is None:
                    user = await self.bot.fetch_user(member_id)
                count = "1 problem is" if due == 1 else f"{due} problems are"
                await user.send(
                    f"🔁 {count} due for review. /today shows them; "
                    "/remind off stops these messages."
                )
            except discord.Forbidden:
                log.info("Member %s can't be messaged; reminder removed", member_id)
                self.reminders.remove(member_id)
            except Exception:
                log.exception("Reminder failed for member %s", member_id)

    @tasks.loop(minutes=1)
    async def remind_loop(self):
        try:
            await self.send_reminders(_now())
        except Exception:
            # an error that escaped would stop the loop until the next restart
            log.exception("Reminders failed; trying again in a minute")

    @tasks.loop(hours=1)
    async def backup_loop(self):
        try:
            path = backup.database_path(self.bot.db)
            if path:
                # in a thread, so a locked database can't freeze the bot
                await asyncio.to_thread(backup.daily, path, _now())
        except Exception:
            log.exception("Backup failed; trying again in an hour")

    @remind_loop.before_loop
    @backup_loop.before_loop
    async def before_loops(self):
        await self.bot.wait_until_ready()
