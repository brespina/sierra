# sierra

ADHD fueled project to help bring data structures and algorithm questions/resources into discords

## commands

Practice. Replies about your own history are visible only to you.

- `/log problem result`: record how a problem went (solved, struggled or failed)
  and get its next review date. In a server, the reply has an **Explain** button
  that shares your approach and complexity, hidden behind spoiler tags.
- `/review`: your problems due for review, most overdue first (up to 10)
- `/undo`: remove your most recent attempt, after a confirmation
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
