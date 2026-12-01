# sierra

ADHD fueled project to help bring data structures and algorithm questions/resources into discords

Solve problems on LeetCode, tap how it went, and Sierra brings each one back for
review before you forget it. Run `/today` to see what to do now, or `/help`.

## commands

Practice. Replies about your own history are visible only to you.

- `/today`: reviews that are due, your next path problem and today's daily problem
- `/path`: 102 free problems in order, by pattern, and how far you are
- `/pattern name`: how to spot and use a pattern, and its problems
- `/practice [minutes]`: a problem with a countdown, then an interview checklist.
  Picks a due review first, then something from a weak pattern
- `/log problem result [note]`: record how a problem went (solved, struggled or
  failed) and get its next review date. You can also press the **Solved**,
  **Struggled** and **Failed** buttons wherever a problem is shown, or right-click
  a message with a LeetCode link and choose Apps, **Log LeetCode problem**. A
  second press within a minute corrects the first. In a server, the reply has an **Explain** button
  that shares your approach and complexity, hidden behind spoiler tags.
- `/review`: your problems due for review, most overdue first (up to 10)
- `/notes problem`: the notes and explanations you saved for a problem. The latest
  are also shown after you log that problem again
- `/undo`: remove your most recent attempt, after a confirmation, with its note and
  saved explanation. One already posted in a server stays there
- `/stats`: your pattern ranks, how due reviews went, and badges
- `/remind time` and `/remind off`: a direct message at that time, only on days when
  reviews are due and you haven't studied
- `/streak`: your current and longest streak of study days
- `/timezone zone`: set the timezone your dates are counted in. Until you do, it
  is the daily problem timezone of the server where you first record something,
  or UTC if there is none.
- `/design`: a system design prompt, one you haven't done while any are left.
  Think it through, press **Reveal checklist**, then tick what you covered (or
  **I covered none**) to save the session and see what you missed.

Daily problem (servers only):

- `/setup channel time timezone`: choose the text channel, the 24-hour `HH:MM`
  time and the timezone for the daily problem. Needs Manage Server. Nothing posts
  until this has run.
- `/daily`: the latest daily problem, a link to it, and when the next one posts

The daily problem is a free easy or medium algorithms problem, posted with a
discussion thread. If the bot is offline at the set time, it posts when it comes
back that same day.

- `/quest`: this week's team goal. Everyone's study days, due reviews and
  explanations in this server add up, at most 5 points each a day. With three or
  more taking part, Monday's daily post says how the week went. Only the total is
  shown, but in a very small group you could work out someone's share.

Lookup:

- `/get_random_leetcode problem_set [include_premium] [difficulty]`: random problem, optionally filtered
- `/get_question_by_id problem_number problem_set`: look up a problem by its LeetCode number

## setup

Needs Python 3.10 or newer.

```sh
pip install -r requirements.txt
cp .env.example .env   # then put your bot token in .env
python sierra.py
```

`.env` is gitignored, so your token stays out of the repo. You can also set
`DISCORD_TOKEN` as an environment variable instead.

## running on a Raspberry Pi

Use 64-bit Raspberry Pi OS. Run only one copy of the bot per token: stop it on
your computer first.

```sh
sudo apt update && sudo apt install -y git python3-venv
git clone -b study-bot https://github.com/brespina/sierra.git ~/sierra
cd ~/sierra
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env && chmod 600 .env
nano .env                      # put your bot token in it
.venv/bin/python sierra.py     # check it connects, then stop with Ctrl+C
```

To start it on boot and restart it if it crashes:

```sh
sed "s/YOUR_USER/$USER/g" deploy/sierra.service | sudo tee /etc/systemd/system/sierra.service > /dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now sierra
journalctl -u sierra -f        # live logs
```

To keep history from another machine, copy its `sierra.db` into `~/sierra`
while the bot is stopped on both. To update:

```sh
cd ~/sierra && git pull
.venv/bin/pip install -r requirements.txt
sudo systemctl restart sierra
```

## inviting the bot

In the [Discord Developer Portal](https://discord.com/developers/applications),
build an invite link under OAuth2 with:

- scopes: `bot` and `applications.commands`
- bot permissions: View Channels, Send Messages, Embed Links, Create Public
  Threads, Send Messages in Threads

The daily problem channel must allow all five; `/setup` names any that are
missing.

No privileged intents are needed, so leave them off.

## your data

Study history and daily problem settings live in one SQLite file, `sierra.db`
next to `sierra.py`. To keep it somewhere else, set `SIERRA_DB` to a file path,
in `.env` or as an environment variable. The folder must already exist, and a
relative path starts from the folder you run the bot in.

Notes and explanations are stored there as plain text, readable by whoever runs the
bot. A copy is saved in `backups/` every day and the newest 7 are kept, so undone
text can remain there for a week. Before an upgrade that changes the file, another
copy named `before-upgrade-...` is saved and kept. Copy `backups/` to another machine
now and then: it doesn't help if the disk is lost.

The file is created on first run and is not committed to git. Keep it on storage
that survives restarts: if it is lost, so is everyone's history. To back it up,
stop the bot and copy the file somewhere safe. To restore it, stop the bot and
copy the backup back.

## tests

```sh
pip install -r requirements-dev.txt
python -m pytest
```

## refreshing the question bank

The problem lists in `question_bank/` are snapshots of
<https://leetcode.com/api/problems/algorithms/> and
<https://leetcode.com/api/problems/database/>.

```sh
python refresh_question_bank.py
```

LeetCode often blocks scripted requests. If the script reports that, open each URL
in your browser and save the page over the matching file in `question_bank/`.
