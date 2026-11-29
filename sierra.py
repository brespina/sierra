"""
__author__: bwandii
__created__: 10/10/2024
__description__: for now, baseline reply bot providing algorithm
                 and data structure interview questions upon interaction.
                 i will scale this to include more functionality
                 as i familiarize myself with discord.py API
"""

import logging
import os
import random
import sqlite3
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands

from studybot.cogs.daily import DailyCog
from studybot.cogs.design import DesignCog
from studybot.cogs.problems import Problems
from studybot.cogs.study import StudyCog
from studybot.daily import Daily
from studybot.design import DesignBank
from studybot.problems import ProblemBank
from studybot.study import Study

ROOT = Path(__file__).parent
QUESTION_BANK = ROOT / "question_bank"
DESIGN_BANK = ROOT / "design_bank" / "prompts.json"


async def on_app_command_error(
    interaction: discord.Interaction, error: app_commands.AppCommandError
):
    logging.getLogger(__name__).error("command error", exc_info=error)
    message = "Something went wrong running that command."
    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True)
    else:
        await interaction.response.send_message(message, ephemeral=True)


class SierraBot(commands.Bot):
    def __init__(
        self,
        db: sqlite3.Connection,
        bank: ProblemBank,
        rng: random.Random,
        study: Study,
        daily: Daily,
        designs: DesignBank,
        *,
        start_timer: bool = False,
    ):
        # slash commands don't need the privileged message_content intent
        super().__init__(
            command_prefix=commands.when_mentioned, intents=discord.Intents.default()
        )
        self.db = db
        self.bank = bank
        self.rng = rng
        self.study = study
        self.daily = daily
        self.designs = designs
        self.start_timer = start_timer
        self.tree.error(on_app_command_error)

    async def add_features(self):
        await self.add_cog(Problems(self))
        await self.add_cog(StudyCog(self))
        await self.add_cog(DailyCog(self))
        await self.add_cog(DesignCog(self))

    async def setup_hook(self):
        # runs once at startup, unlike on_ready which repeats on reconnects
        await self.add_features()
        try:
            synced = await self.tree.sync()
            print(f"Synced {len(synced)} command(s)")
        except Exception as e:
            print(e)

    async def on_ready(self):
        print(f"{self.user} has connected to Discord!")


def create_bot(
    db: sqlite3.Connection,
    bank: ProblemBank,
    rng: random.Random,
    *,
    start_timer: bool = False,
) -> SierraBot:
    return SierraBot(
        db,
        bank,
        rng,
        Study(db),
        Daily(db, bank, rng),
        DesignBank.load(DESIGN_BANK),
        start_timer=start_timer,
    )


def open_database(path: Path) -> sqlite3.Connection:
    # autocommit: every write is durable unless inside an explicit transaction
    return sqlite3.connect(path, isolation_level=None)


def get_token() -> str:
    try:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env")
    except ImportError:
        pass

    token = os.environ.get("DISCORD_TOKEN")
    if not token:
        raise SystemExit(
            "DISCORD_TOKEN is not set. Put it in a .env file next to sierra.py "
            "(see .env.example) or set it as an environment variable."
        )
    return token


def main():
    token = get_token()  # loads .env first, so it can set SIERRA_DB too
    db = open_database(Path(os.environ.get("SIERRA_DB") or ROOT / "sierra.db"))
    bot = create_bot(
        db, ProblemBank.load(QUESTION_BANK), random.Random(), start_timer=True
    )
    try:
        bot.run(token, root_logger=True)
    finally:
        db.close()


if __name__ == "__main__":
    main()
