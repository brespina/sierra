# Study bot v2

Status: the owner delegated all decisions on 2026-12-01 ("i'm giving you the reigns"). Extends the [v1 design](2026-11-29-study-bot-design.md) and replaces the unapproved [review notes](2026-11-29-review-notes-design.md) and [/practice](2026-11-29-practice-command-design.md) drafts.

## Intent

A LeetCode helper that answers "what should I do now?", makes logging one tap, shows what is weak, and gives friends a reason to come back together.

## Platform constraints

**Discord:** replies within 3 seconds; 2000 characters; 5 buttons per row; 25 select options; 100-character custom IDs; modals hold text inputs only (discord.py 2.4). Ephemeral replies keep history private and spoiler-free. Persistent `DynamicItem`s survive restarts. A message command receives the message's text without the privileged intent. `<t:unix:R>` is a live countdown that needs no timer in the bot.

**LeetCode:** no official API, scripted requests are blocked, problem text and solutions are theirs. So: links only, results self-reported, no calls while running. The bank has number, title, difficulty and premium flag but no topics, so the path's patterns and the pattern guides are our own writing. No AI API.

## Features

1. **One-tap logging.** Solved / Struggled / Failed buttons (`log:<problem>:<result>`) on the daily post, lookup replies, path and practice. On a public message any member may press; the reply is private. A second press within 60 seconds is ignored if the result is the same, and corrects it if not. A **Log LeetCode problem** message command reads a `leetcode.com/problems/<slug>` link.
2. **Notes.** `/log ... [note]`, plus an **Add note** button on every log reply. Explain text is saved too. After logging, **Last time** shows the previous note and explanation. `/notes problem` shows them all, privately. `/undo` deletes them with the attempt.
3. **Study path.** About 100 free problems in about 15 patterns, ordered, in `path_bank/path.json`, each with number and title checked against the bank by a test. Each pattern has an original guide: when to suspect it, the idea, pitfalls. `/path` shows progress and the next problem; `/pattern name` shows a guide and its problems. Pattern names are spoilers for a problem, so `/path` gives the next problem with a **Reveal pattern** button.
4. **`/today`.** Due reviews (top 5), next path problem, today's daily, streak. A select menu opens the logging panel for any of them. `/review` gets the same select.
5. **`/practice [minutes]`.** Picks a due review, else a problem from the weakest started pattern, else the next path problem. Shows a live countdown and **Finish**, then the interview checklist (8 habits), then the result buttons. Nothing saved but the attempt.
6. **`/stats`.** Private: pattern ranks, review success rate, streak, badges. Pattern rank comes from how far problems have climbed the review ladder, so it rewards remembering, not volume.
7. **Streak shield.** Cut after review: it redefines streak for little value.
8. **Badges.** Five, derived on read and never lost to a bad day: first log, 7-day streak, comeback (solved on a later day than failed), long memory (solved 30+ days after the last attempt), pattern solid.
9. **Weekly team quest.** Cooperative, per server, Monday to Sunday in the server's timezone: due reviews, study days and distinct explanations combined, capped at 5 points a member a day, target scaled by members active last week. `/quest` shows a bar. The total is shared; nobody's share is. A recap goes in Monday's daily post, if three or more took part. No leaderboard.
10. **Opt-in reminder.** `/remind time` and `/remind off`: at most one direct message a day, only if reviews are due and nothing was logged that day. Turned off if Discord refuses the message.
11. **Backups.** A daily SQLite backup in `backups/`, newest 7 kept.
12. **`/help`.** A short guide.

## Non-goals

AI, solution text, checking code, LeetCode login, web Activity, forum channel (needs permissions and a setup change), peer mocks, leaderboards.

## Constraints

Existing data survives: columns are added in place and additively, after a manual backup. Due dates, streaks, ranks and badges stay computed (ADR 0001). Discord-free modules in `studybot/`; cogs stay thin. All 230 tests keep passing unless behaviour changed on purpose.

## Done when

The features work with tests, `README.md` and `GLOSSARY.md` match, and the bot connects and syncs its commands in the terminal.
