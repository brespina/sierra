"""
__author__: bwandii
__created__: 10/10/2024
__description__: for now, baseline reply bot providing algorithm
                 and data structure interview questions upon interaction.
                 i will scale this to include more functionality
                 as i familiarize myself with discord.py API
"""

import json
import os
import random
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands

QUESTION_BANK = Path(__file__).parent / "question_bank"

PROBLEM_SETS = {
    "algorithms": ("Algorithms Problem Set", "leetcode_algorithms_problems.json"),
    "database": ("Database Problem Set", "leetcode_database_problems.json"),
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


def load_problems(filename: str) -> list[dict]:
    with open(QUESTION_BANK / filename, "r", encoding="utf-8") as f:
        return json.load(f)["stat_status_pairs"]


# problem set key -> list of problems, and -> {frontend id: problem} for O(1) lookup
problems_by_set = {key: load_problems(file) for key, (_, file) in PROBLEM_SETS.items()}
lookup_by_set = {
    key: {p["stat"]["frontend_question_id"]: p for p in problems}
    for key, problems in problems_by_set.items()
}


def filter_problems(
    problems: list[dict], include_premium: bool, difficulty: int | None
) -> list[dict]:
    return [
        p
        for p in problems
        if (include_premium or not p["paid_only"])
        and (difficulty is None or p["difficulty"]["level"] == difficulty)
    ]


def build_embed(problem: dict, problem_set: str) -> discord.Embed:
    stat = problem["stat"]
    difficulty_name, color = DIFFICULTIES[problem["difficulty"]["level"]]
    embed = discord.Embed(
        title=f"{stat['frontend_question_id']}. {stat['question__title']}",
        url=f"https://leetcode.com/problems/{stat['question__title_slug']}",
        color=color,
    )
    embed.add_field(name="Problem Set", value=PROBLEM_SETS[problem_set][0], inline=False)
    embed.add_field(name="Difficulty", value=difficulty_name, inline=False)
    if problem["paid_only"]:
        embed.add_field(name="Premium", value="yes", inline=False)
    return embed


# slash commands don't need the privileged message_content intent
bot = commands.Bot(command_prefix="!", intents=discord.Intents.default())


@bot.event
async def on_ready():
    print(f"{bot.user} has connected to Discord!")
    try:
        synced = await bot.tree.sync()
        print(f"Synced {len(synced)} command(s)")
    except Exception as e:
        print(e)


@bot.tree.command(
    name="get_random_leetcode", description="Get a random LeetCode problem"
)
@app_commands.describe(
    problem_set="Which problem set to pick from",
    include_premium="Include premium-only problems",
    difficulty="Only pick problems of this difficulty (default: any)",
)
@app_commands.choices(problem_set=PROBLEM_SET_CHOICES, difficulty=DIFFICULTY_CHOICES)
async def random_leetcode(
    interaction: discord.Interaction,
    problem_set: app_commands.Choice[str],
    include_premium: bool = False,
    difficulty: app_commands.Choice[int] | None = None,
):
    problems = filter_problems(
        problems_by_set[problem_set.value],
        include_premium,
        difficulty.value if difficulty else None,
    )
    if not problems:
        await interaction.response.send_message(
            "No problems match those filters.", ephemeral=True
        )
        return

    problem = random.choice(problems)
    await interaction.response.send_message(
        embed=build_embed(problem, problem_set.value)
    )


@bot.tree.command(
    name="get_question_by_id", description="Look up a LeetCode problem by its number"
)
@app_commands.describe(
    problem_number="The problem number shown on LeetCode",
    problem_set="Which problem set the number belongs to",
)
@app_commands.choices(problem_set=PROBLEM_SET_CHOICES)
async def get_question(
    interaction: discord.Interaction,
    problem_number: int,
    problem_set: app_commands.Choice[str],
):
    problem = lookup_by_set[problem_set.value].get(problem_number)
    if problem is None:
        await interaction.response.send_message(
            f"No problem #{problem_number} in the {problem_set.name} problem set.",
            ephemeral=True,
        )
        return

    await interaction.response.send_message(
        embed=build_embed(problem, problem_set.value)
    )


@bot.tree.error
async def on_app_command_error(
    interaction: discord.Interaction, error: app_commands.AppCommandError
):
    print(f"command error: {error!r}")
    message = "Something went wrong running that command."
    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True)
    else:
        await interaction.response.send_message(message, ephemeral=True)


def get_token() -> str:
    try:
        from dotenv import load_dotenv

        load_dotenv(Path(__file__).parent / ".env")
    except ImportError:
        pass

    token = os.environ.get("DISCORD_TOKEN")
    if not token:
        raise SystemExit(
            "DISCORD_TOKEN is not set. Put it in a .env file next to sierra.py "
            "(see .env.example) or set it as an environment variable."
        )
    return token


if __name__ == "__main__":
    bot.run(get_token())
