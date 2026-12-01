"""Slash commands that say what to do next and how it is going."""

from collections import Counter
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands

from studybot.cogs.components import (
    UNKNOWN_PROBLEM,
    FinishButton,
    PickSelect,
    RevealPatternButton,
    result_buttons,
    result_view,
    send_private,
    view_of,
)
from studybot.cogs.problems import build_embed
from studybot.path import Pattern
from studybot.progress import BADGES, Rank

TODAY_REVIEWS = 5

RANK_ICONS = {
    Rank.NEW: "⬜",
    Rank.LEARNING: "🟨",
    Rank.FAMILIAR: "🟦",
    Rank.SOLID: "🟩",
}

INTERVIEW_CHECKLIST = (
    "Asked about inputs and constraints",
    "Worked an example by hand",
    "Stated a brute force and its cost",
    "Explained a better approach before coding",
    "Talked while coding",
    "Traced the code on an example",
    "Checked edge cases",
    "Gave time and space complexity",
)

HELP = """\
**Start here**
`/today` shows what to do now: reviews that are due, the next problem on the path and today's daily problem.
Solve it on LeetCode, then press **Solved**, **Struggled** or **Failed**. I bring it back for review just before you'd forget it.

**Practise**
`/path` 102 problems in order, by pattern · `/pattern` how to spot and use one
`/practice` a timed run with an interview checklist · `/design` system design
`/log` record any problem · or right-click a message with a LeetCode link → Apps → **Log LeetCode problem**

**Remember**
`/review` what's due · `/notes` what you wrote before · `/undo` a mistake
`/remind time` one direct message a day, only if reviews are due

**Progress**
`/stats` ranks and badges, for you alone · `/streak` · `/quest` this week's team goal

**Server**
`/setup` the daily problem · `/daily` the latest one · `/timezone` your own"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def bar(done: int, total: int, width: int = 10) -> str:
    filled = min(width, width * done // total) if total else 0
    return "▰" * filled + "▱" * (width - filled)


class LearnCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.study = bot.study
        self.daily = bot.daily
        self.path = bot.path
        self.progress = bot.progress

    @app_commands.command(name="help", description="How to use this bot")
    async def help(self, interaction: discord.Interaction):
        await send_private(interaction, HELP.split("\n"))

    @app_commands.command(name="today", description="What to work on now")
    async def today(self, interaction: discord.Interaction):
        member_id, now = interaction.user.id, _now()
        due = self.study.due(member_id, now)
        picks: dict[int, list[str]] = {}
        for item in due[:TODAY_REVIEWS]:
            picks.setdefault(item.problem, []).append("review due")
        upcoming = self.progress.next_on_path(member_id)
        if upcoming:
            picks.setdefault(upcoming.number, []).append("next on the path")
        if interaction.guild_id is not None:
            daily = self.daily.latest(interaction.guild_id)
            if daily and daily.day == self.daily.local_day(interaction.guild_id, now):
                picks.setdefault(daily.problem, []).append("daily problem")

        found = [
            (problem, ", ".join(why))
            for number, why in picks.items()
            if (problem := self.bot.bank.find(number))
        ]
        streak = self.study.streak(member_id, now).current
        lines = [f"**Today** · 🔥 {streak} · 🔁 {len(due)} due"]
        lines += [f"• [{p.number}. {p.title}]({p.url}) ({why})" for p, why in found]
        if len(due) > TODAY_REVIEWS:
            lines.append(f"…and {len(due) - TODAY_REVIEWS} more in /review.")
        if not self.study.history(member_id):
            lines.append("New here? /help explains how it works.")
        extras = {}
        if found:
            extras["view"] = view_of(PickSelect.of(found))
        else:
            lines.append("Nothing waiting. /practice finds you something new.")
        await send_private(interaction, lines, **extras)

    @app_commands.command(name="path", description="Your place on the study path")
    async def show_path(self, interaction: discord.Interaction):
        ranks = self.progress.ranks(interaction.user.id)
        done = sum(count for _, _, count in ranks)
        total = len(self.path.problems)
        lines = [f"**Study path** {bar(done, total)} {done}/{total} tried"]
        # no names: the first unfinished pattern would give away the next problem's
        tally = Counter(rank for _, rank, _ in ranks)
        lines.append(
            "Patterns: "
            + " · ".join(f"{i} {tally[r]} {r.value}" for r, i in RANK_ICONS.items())
        )
        extras = {}
        upcoming = self.progress.next_on_path(interaction.user.id)
        if upcoming:
            lines.append(f"Next: [{upcoming.number}. {upcoming.title}]({upcoming.url})")
            extras["view"] = view_of(
                *result_buttons(upcoming.number), RevealPatternButton(upcoming.number)
            )
        else:
            lines.append("You've tried every problem. Keep them fresh with /review.")
        await send_private(interaction, lines, **extras)

    @app_commands.command(name="pattern", description="How to spot and use a pattern")
    @app_commands.describe(name="Which pattern")
    async def pattern(self, interaction: discord.Interaction, name: str):
        pattern = self.path.get(name)
        if pattern is None:
            await send_private(
                interaction, ["No such pattern. Pick one of the suggestions."]
            )
            return
        levels = self.study.levels(interaction.user.id)
        lines = self._guide(pattern) + ["**Problems**"]
        for number in pattern.problems:
            problem = self.bot.bank.find(number)
            if problem:
                mark = "✅" if number in levels else "⬜"
                lines.append(f"{mark} [{number}. {problem.title}]({problem.url})")
        await send_private(interaction, lines)

    @pattern.autocomplete("name")
    async def pattern_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        needle = current.strip().lower()
        return [
            app_commands.Choice(name=p.name, value=p.id)
            for p in self.path.patterns
            if needle in p.name.lower()
        ][:25]

    async def reveal_pattern(self, interaction: discord.Interaction, number: int):
        pattern = self.path.pattern_of(number)
        lines = self._guide(pattern) if pattern else ["That problem isn't on the path."]
        await send_private(interaction, lines)

    @app_commands.command(
        name="practice", description="A timed problem, as in an interview"
    )
    @app_commands.describe(minutes="How long to give yourself (default 30)")
    async def practice(
        self,
        interaction: discord.Interaction,
        minutes: app_commands.Range[int, 5, 120] = 30,
    ):
        problem = self.progress.practice_pick(interaction.user.id, _now())
        if problem is None:
            await send_private(interaction, ["There is nothing left to practise!"])
            return
        end = discord.utils.format_dt(_now() + timedelta(minutes=minutes), "R")
        await interaction.response.send_message(
            f"⏱️ Time's up {end}. Talk out loud as you would in an interview, then "
            "press **Finish**.\nIf this message disappears, record it with /log.",
            embed=build_embed(problem),
            view=view_of(FinishButton(problem.number)),
            ephemeral=True,
        )

    async def finish(self, interaction: discord.Interaction, number: int):
        """Swap a practice session's timer for its checklist and result buttons."""
        points = "\n".join(f"• {point}" for point in INTERVIEW_CHECKLIST)
        await interaction.response.edit_message(
            content=f"**Interview checklist.** Which of these did you do?\n{points}\n"
            "How did it go?",
            view=result_view(number),
        )

    @app_commands.command(name="stats", description="Your ranks, reviews and badges")
    async def stats(self, interaction: discord.Interaction):
        member_id, now = interaction.user.id, _now()
        history = self.study.history(member_id)
        streak = self.study.streak(member_id, now)
        reviews = self.progress.reviews(member_id)
        lines = [
            f"**Your progress** · {len({a.problem for a in history})} problems",
            f"🔥 Streak {streak.current} (longest {streak.longest})",
        ]
        if reviews.total:
            percent = round(100 * reviews.solved / reviews.total)
            lines.append(
                f"🔁 Solved {reviews.solved} of {reviews.total} due reviews ({percent}%)"
            )
        ranks = self.progress.ranks(member_id)
        lines.append("**Patterns**")
        lines += [
            f"{RANK_ICONS[rank]} {p.name}: {rank.value}"
            for p, rank, _ in ranks
            if rank is not Rank.NEW
        ] or ["None started. Try /path."]
        lines.append("**Badges**")
        held = self.progress.badges(member_id, now)
        lines += [
            f"{icon} **{name}**" if has else f"🔒 {name}: {how}"
            for (icon, name, how), has in zip(BADGES, held)
        ]
        await send_private(interaction, lines)

    @app_commands.command(name="quest", description="This week's team goal")
    @app_commands.guild_only()
    async def quest(self, interaction: discord.Interaction):
        day = self.daily.local_day(interaction.guild_id, _now())
        if day is None:
            await send_private(
                interaction,
                ["Quests start once someone with Manage Server runs /setup."],
            )
            return
        quest = self.progress.quest(interaction.guild_id, day)
        lines = [
            f"**Team quest** {bar(quest.points, quest.target)} "
            f"{quest.points}/{quest.target}",
            "Together, earn a point for each day someone studies, each due review "
            "and each problem explained, up to 5 a day each. Monday to Sunday.",
        ]
        if quest.points >= quest.target:
            lines.append("Quest complete! 🎉")
        await send_private(interaction, lines)

    def _guide(self, pattern: Pattern) -> list[str]:
        return [
            f"**{pattern.name}**",
            f"**Spot it:** {pattern.cue}",
            f"**Idea:** {pattern.idea}",
            f"**Watch for:** {pattern.pitfalls}",
        ]


async def open_problem(interaction: discord.Interaction, problem) -> None:
    """Show a problem privately with its result buttons."""
    if problem is None:
        await send_private(interaction, [UNKNOWN_PROBLEM])
        return
    await interaction.response.send_message(
        embed=build_embed(problem), view=result_view(problem.number), ephemeral=True
    )
