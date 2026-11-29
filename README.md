# sierra

ADHD fueled project to help bring data structures and algorithm questions/resources into discords

## commands

- `/get_random_leetcode problem_set [include_premium] [difficulty]`: random problem, optionally filtered
- `/get_question_by_id problem_number problem_set`: look up a problem by its LeetCode number

## setup

```sh
pip install -r requirements.txt
cp .env.example .env   # then put your bot token in .env
python sierra.py
```

`.env` is gitignored, so your token stays out of the repo. You can also set
`DISCORD_TOKEN` as an environment variable instead.

## refreshing the question bank

The problem lists in `question_bank/` are snapshots of
<https://leetcode.com/api/problems/algorithms/> and
<https://leetcode.com/api/problems/database/>.

```sh
python refresh_question_bank.py
```

LeetCode often blocks scripted requests. If the script reports that, open each URL
in your browser and save the page over the matching file in `question_bank/`.
