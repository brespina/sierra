# `/practice`: algorithm interview practice

Status: replaced by the [v2 design](2026-12-01-study-bot-v2-design.md). A small addition to the [study bot design](2026-11-29-study-bot-design.md).

## Intent

Practice what an interview grades beyond the answer: asking questions, talking through an approach and checking the work.

## Approaches

| Approach | Trade-off | Decision |
|---|---|---|
| One interview checklist applied to any problem | Nothing to write per problem; cannot judge correctness | **Chosen** |
| Pattern drills (sliding window, BFS) | Builds knowledge; needs about 15 written checklists | Rejected for now |
| Hand-written checklist per problem | Most specific; most writing, few problems covered | Rejected |

## Behaviour (all proposed unless noted)

1. `/practice [difficulty] [problem]`. Without `problem`, picks a random free algorithms problem the member has never attempted, easy or medium unless a difficulty is given. If none are left, any matching problem. `problem` autocompletes like `/log`.
2. A private reply shows the problem and a **Show checklist** button, to press after working on it aloud.
3. The member ticks what they did, or presses **I did none**:
   - Asked about inputs and constraints
   - Worked an example by hand
   - Stated a brute force and its cost
   - Explained a better approach before coding
   - Talked while coding
   - Traced the code on an example
   - Checked edge cases
   - Gave time and space complexity
4. The reply shows the score and missed points, with **Solved**, **Struggled** and **Failed** buttons.
5. Pressing a result records an attempt, exactly as `/log` does: it enters the review schedule and counts toward the streak. The reply shows the next review date and, in a server, the **Explain** button. The result buttons are then removed.

Buttons keep working after a restart. Everything is visible only to the member.

## Constraints and non-goals

- Ticks are not saved; only the attempt is. No change to stored data.
- Closing the reply without choosing a result records nothing.
- No timer, no checking of solutions, no premium or database problems.

## Done when

A member can go from `/practice` to a recorded attempt, see that problem return in `/review` when due, and use the buttons after a restart. `README.md` lists the command and tests cover selection, scoring and recording.

## Left to the builder

File layout, button identifiers and message wording.
