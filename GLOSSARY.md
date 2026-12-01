# Sierra

A Discord study bot that helps a small group of friends prepare for technical interviews.

## Language

### People and places

**Member**:
A person who studies with the bot. Their study history is theirs, whichever server they are in.
_Avoid_: User, student

**Server**:
A Discord community the bot has joined. It owns its daily problem settings.
_Avoid_: Guild

### Coding practice

**Problem**:
A LeetCode problem, identified by its LeetCode number.
_Avoid_: Question

**Attempt**:
One time a member worked on a problem and recorded the result.
_Avoid_: Submission, solve

**Result**:
How an attempt went: solved, struggled, or failed. Struggled means solved with help or with serious difficulty.
_Avoid_: Rating, score, status

**Review**:
A later attempt at a problem the member has attempted before.
_Avoid_: Repeat, redo

**Due**:
A problem is due for a member on and after the date it should next be reviewed.

**Daily Problem**:
The one problem a server is given on a calendar day in its own timezone.
_Avoid_: Daily challenge, LeetCode daily

**Explanation**:
A member's own account of their approach and its time and space complexity, shared with the server and saved with the attempt.
_Avoid_: Solution, answer

**Note**:
A member's private text saved with one attempt.

**Due Review**:
A review made on or after the problem's due date.

**Practice Session**:
One timed run at a problem. Only its attempt is recorded.

**Interview Checklist**:
The habits a member checks after a practice session, the same for every problem.

### The path

**Path**:
The ordered list of free problems the bot recommends.
_Avoid_: Roadmap, list

**Pattern**:
A technique shared by a group of path problems. Naming it spoils the problem.
_Avoid_: Topic, tag

**Guide**:
The bot's own writing about a pattern.

**Pattern Rank**:
How far a member's problems in a pattern have climbed the review ladder: New, Learning, Familiar or Solid. It can fall.

### System design practice

**Design Prompt**:
An open-ended system to design, such as a URL shortener.
_Avoid_: Question, problem

**Checklist**:
The points a strong answer to a design prompt covers.
_Avoid_: Rubric, answer key

**Design Session**:
One time a member worked through a design prompt and scored themselves against its checklist.
_Avoid_: Mock, attempt

### Habit

**Quest**:
A server's shared weekly goal. Its total is public to the server and its shares are not.

**Badge**:
A milestone computed from a member's history, held once reached.

**Reminder**:
An opt-in daily direct message about due problems.

**Study Day**:
A calendar day, in the member's timezone, on which a member recorded at least one attempt or design session.

**Streak**:
The number of consecutive study days a member has, ending today or yesterday.
