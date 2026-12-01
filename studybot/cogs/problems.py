"""Slash commands for looking up problems."""

import discord
from discord import app_commands
from discord.ext import commands

from studybot.cogs.components import result_view
from studybot.problems import Problem

PROBLEM_SET_NAMES = {
    "algorithms": "Algorithms Problem Set",
    "database": "Database Problem Set",
}

DIFFICULTIES = {
    1: ("easy", discord.Color.green()),
    2: ("medium", discord.Color.orange()),
    3: ("hard", discord.Color.red()),
}

PROBLEM_SET_CHOICES = [
    app_commands.Choice(name="Algorithms", value="algorithms"),
    app_commands.Choice(name="Database", value="database"),
]

DIFFICULTY_CHOICES = [
    app_commands.Choice(name="Easy", value=1),
    app_commands.Choice(name="Medium", value=2),
    app_commands.Choice(name="Hard", value=3),
]


def build_embed(problem: Problem) -> discord.Embed:
    difficulty_name, color = DIFFICULTIES[problem.difficulty]
    embed = discord.Embed(
        title=f"{problem.number}. {problem.title}",
        url=problem.url,
        color=color,
    )
    embed.add_field(
        name="Problem Set", value=PROBLEM_SET_NAMES[problem.problem_set], inline=False
    )
    embed.add_field(name="Difficulty", value=difficulty_name, inline=False)
    if problem.premium:
        embed.add_field(name="Premium", value="yes", inline=False)
    return embed


class Problems(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(
        name="get_random_leetcode", description="Get a random LeetCode problem"
    )
    @app_commands.describe(
        problem_set="Which problem set to pick from",
        include_premium="Include premium-only problems",
        difficulty="Only pick problems of this difficulty (default: any)",
    )
    @app_commands.choices(problem_set=PROBLEM_SET_CHOICES, difficulty=DIFFICULTY_CHOICES)
    async def random_leetcode(
        self,
        interaction: discord.Interaction,
        problem_set: app_commands.Choice[str],
        include_premium: bool = False,
        difficulty: app_commands.Choice[int] | None = None,
    ):
        problem = self.bot.bank.pick(
            self.bot.rng,
            problem_set=problem_set.value,
            difficulties={difficulty.value} if difficulty else None,
            include_premium=include_premium,
        )
        if problem is None:
            await interaction.response.send_message(
                "No problems match those filters.", ephemeral=True
            )
            return

        await interaction.response.send_message(
            embed=build_embed(problem), view=result_view(problem.number)
        )

    @app_commands.command(
        name="get_question_by_id",
        description="Look up a LeetCode problem by its number",
    )
    @app_commands.describe(
        problem_number="The problem number shown on LeetCode",
        problem_set="Which problem set the number belongs to",
    )
    @app_commands.choices(problem_set=PROBLEM_SET_CHOICES)
    async def get_question(
        self,
        interaction: discord.Interaction,
        problem_number: int,
        problem_set: app_commands.Choice[str],
    ):
        problem = self.bot.bank.find(problem_number)
        if problem is None or problem.problem_set != problem_set.value:
            await interaction.response.send_message(
                f"No problem #{problem_number} in the {problem_set.name} problem set.",
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            embed=build_embed(problem), view=result_view(problem.number)
        )
