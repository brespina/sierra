# Review notes

Status: replaced by the [v2 design](2026-12-01-study-bot-v2-design.md). A small addition to the [study bot design](2026-11-29-study-bot-design.md).
Items marked **(proposed)** were not discussed and are open to change.

## Intent

Remind a member why a problem was hard when they review it: after recording a new attempt, they see what they wrote before.

## Approaches

| Approach | Trade-off | Decision |
|---|---|---|
| Save the explanation text | No extra typing; notes only exist if posted to a server | Rejected on its own |
| Private note on `/log` | Quick, private, works in direct messages; typed explanations are lost | Rejected on its own |
| Both | A note however it is recorded; slightly more to build | **Chosen** |

## Behaviour

1. `/log problem result [note]`. The note is optional, up to 500 characters **(proposed)**. A blank note counts as none.
2. Submitting the **Explain** form also saves the approach and both complexities with that attempt. They are saved even if Discord refuses the post. Explaining the same attempt again replaces them **(proposed)**.
3. After `/log`, the private reply adds **Last time**: the latest note and the latest explanation saved on earlier attempts at that problem, each with its attempt's date and result **(proposed)**. They may come from different attempts. Earlier means logged before, including on the same day. With nothing saved, the reply is unchanged.
4. Saved text is shown in full and never pings anyone. A reply too long for one Discord message continues in further private messages.
5. `/undo` removes an attempt's note and explanation with it. It only removes the latest attempt, so older saved text cannot be deleted **(proposed)**. An explanation already posted to a server stays posted, as now.

Example:

```
Logged 3. Longest Substring Without Repeating Characters as solved.
Due for review on 2026-12-13.
Last time
Note (2026-11-29, failed): shrink the window on a repeat
```

## Constraints and non-goals

- Existing history survives: the database is upgraded in place on startup, safely on every later start, and `README.md` says to back it up before the first one.
- Explanations posted before this change were not stored and cannot be recovered.
- No browsing, editing or deleting notes apart from `/undo`. `/review` is unchanged.
- Nothing hides old text beyond showing it after the new attempt. Logging and then undoing, or finding an earlier post, would reveal it; this is accepted **(proposed)**.
- Saved text is plain text in `sierra.db`, readable by whoever runs the bot.

## Done when

A member can save a note either way, review the problem later and see it, and still have their earlier history after the upgrade. `README.md` describes the note, what is stored and what cannot be deleted, `GLOSSARY.md` defines **Note** and says an explanation is saved, and tests cover saving, showing, undo, long text and upgrading an existing database.

## Left to the builder

Database columns and upgrade mechanism, reply layout and message wording.
