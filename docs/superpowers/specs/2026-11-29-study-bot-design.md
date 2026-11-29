# Sierra study bot, version 1

Status: approved 2026-11-29. Terms are defined in [GLOSSARY.md](../../../GLOSSARY.md).
Items marked **(proposed)** were not discussed and are open to change.

## Intent

Help a handful of friends prepare for coding and system design interviews, and be built so it could serve more servers later. Public research showed four recurring failures: forgetting solved problems, never practicing explaining aloud, losing consistency, and weak habits in system design (skipping requirements and trade-offs). Existing LeetCode bots mostly post a daily problem.

## Goals

- Bring problems back for review before they are forgotten.
- Get members explaining their approach to each other.
- Make daily practice a habit.
- Give system design practice a clear way to check yourself.

## Non-goals

Weak-topic drills, concept flashcards, peer mock sessions, study plans, timed sessions, quiet-friend nudges, web dashboard.

## Anti-goals

- Rewarding volume: no leaderboard of problems solved.
- Spoiling: the bot never posts solutions, and members' explanations are hidden until clicked.
- Nagging: no unprompted direct messages.

## Constraints

- Python and discord.py 2.4, extending Sierra.
- LeetCode blocks scripted requests, so the bot never calls LeetCode while running. It uses the saved question bank, currently from 2025-03-22; newer problems cannot be logged until it is refreshed by hand.
- Slash commands only; no message content intent.
- Windows needs the `tzdata` package for timezones; add it to the requirements.
- Command sync and the daily timer start once at startup (`setup_hook`), not on every reconnect.

## Approaches

| Approach | Trade-off | Decision |
|---|---|---|
| Extend Sierra in Python with SQLite | Fastest to something usable, reuses working code | **Chosen** |
| Rewrite in Rust (serenity, poise) | Cheaper hosting and a learning exercise; roughly twice the time | Rejected |
| Bot plus web dashboard | Charts; a second app to build and host | Rejected, can be added on the same database |

Scheduling options:

| Scheduler | Trade-off | Decision |
|---|---|---|
| Fixed interval ladder | Easy to explain and debug; not tuned to the person | **Chosen (proposed)** |
| SM-2 | Adjusts per problem; needs grades mapped onto its 0 to 5 scale | Rejected for now |
| FSRS (`fsrs` library) | Strong on flashcard data; defaults are not calibrated for coding problems | Rejected for now |

Research found spacing helps in classroom and math learning, possibly less for complex tasks, and no controlled study of re-solving coding problems. The intervals are a starting guess, to revisit once real attempts exist.

## Commands

| Command | What happens |
|---|---|
| `/log problem result` | Records an attempt. `problem` autocompletes by number or title (25 suggestions at most); typed values that match no problem are rejected. Replies privately with the next due date and an **Explain** button. |
| `/review` | Privately lists the member's due problems, most overdue first, up to 10, with the total. If none, shows the next due date. |
| `/undo` | **(proposed)** Removes the member's most recent attempt, after showing it for confirmation. Does not cover design sessions or delete a posted explanation. |
| `/timezone zone` | **(proposed)** Sets the member's timezone. |
| `/streak` | **(proposed)** Shows the member's current and longest streak. |
| `/daily` | Shows this server's latest daily problem with a link to its thread, and when the next one posts. Never posts early. |
| `/design` | Gives a design prompt, privately. |
| `/setup channel time timezone` | Sets where and when the daily problem posts. Requires Manage Server. |
| `/get_random_leetcode`, `/get_question_by_id` | Unchanged. |

All replies about a member's own history are visible only to them.

## Behaviour

### Review schedule

Intervals in days: 1, 3, 7, 14, 30, 60 **(proposed)**. Each attempt moves the problem to a step; it is due that many days after the attempt.

| Result | First attempt | Later attempts |
|---|---|---|
| Solved | step 7 days | up one step, stays at 60 |
| Struggled | step 3 days | down one step, never below 3 days |
| Failed | step 1 day | back to 1 day |

So struggled after a failure moves from 1 day to 3.

A solved attempt logged before the problem is due changes neither its step nor its due date, so logging twice cannot push a problem away. Struggled and failed always apply.

### Explanations

The Explain button opens a form: approach (up to 1500 characters), time complexity and space complexity (up to 100 each). The bot posts it publicly with all three inside spoiler tags, mentions and link previews disabled, and spoiler markers in the member's text escaped.

- If the problem is the current daily problem of this server, it goes in that thread.
- Otherwise it is the form's public reply in the same channel. No new thread **(proposed)**.
- In direct messages there is no Explain button.
- The button for an undone attempt refuses to post.

### Daily problem

- Posted once per server per calendar day in the server's timezone, in the configured channel, with a discussion thread.
- A day counts as posted only once the message is sent and its ID stored; unsent days are retried. A crash between the two can double post, which is accepted.
- Never posts for a date at or before the newest one already posted, so changing timezone cannot repeat a day.
- A post time skipped by a daylight saving change posts at the next valid time.
- Picked at random from free easy and medium algorithm problems that server has not had **(proposed)**.
- If the bot was offline at the set time, it posts when it returns the same day. Missed days are skipped.
- No daily problem posts until `/setup` has run. A missing channel or permission is logged and retried, without stopping other servers.

### Streaks

Any result counts, including failed: showing up is what is rewarded. Study days and due dates use the member's timezone **(proposed)**, which defaults to that of the server where they first record something (UTC if none). Each attempt and design session stores its local date, so later timezone changes do not rewrite history. A streak stays alive until a full day passes with no study.

### System design

- About 15 prompts in a file in the repo, drafted by the builder and reviewed by the owner.
- Each checklist covers requirements, scale estimates, data model and API, trade-offs, and bottlenecks, at most 25 points.
- `/design` picks a prompt the member has not done; once all are done, a random one **(proposed)**.
- A **Reveal checklist** button shows the points privately. The member ticks what they covered, and that saves the design session and shows what they missed.
- Explain and Reveal buttons carry the attempt or prompt ID, so they keep working after a restart.

## Structure

Study rules live in modules that know nothing about Discord. Discord command handlers translate interactions into calls on them. The current time and the random source are passed in, so rules can be tested exactly.

| Module | What callers can do | What it hides |
|---|---|---|
| Problem bank | find, search, pick at random with filters | JSON files and their shape |
| Study | record an attempt or design session, undo, list due, get streak, set member timezone | storage, scheduling rule, member dates |
| Daily | configure a server, claim today's problem | repeat avoidance, once-per-day guarantee |
| Design practice | get next prompt and its checklist, given those already done | prompt file, selection rule |
| Discord layer | commands, buttons, forms, timed posting | nothing; kept thin |

Storage is a single SQLite file whose path is configurable. There is no storage abstraction layer: tests use an in-memory SQLite database. See ADRs [0001](../../adr/0001-derive-review-schedule-from-attempts.md) and [0002](../../adr/0002-study-history-belongs-to-the-member.md).

## Testing

Test-first with pytest through each module's interface, covering the schedule table, early reviews, undo, undo of an ignored early solve, streak edges across timezones, daily once-per-day, retry and catch-up, and design selection. The Discord layer is checked by hand in a test server.

## Hosting

Runs on any always-on machine with the token in `.env`. The database file must be on storage that survives restarts. Choosing a host is a later decision.

## Done when

A friend can log a problem, see it return on the right day, share an explanation, get the daily post, and complete a design session, with history intact after a restart.

## Left to the builder

File layout, database tables, message wording, and embed styling.
