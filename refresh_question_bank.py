"""Re-download the LeetCode problem lists into question_bank/.

Run: python refresh_question_bank.py
"""

import json
import urllib.error
import urllib.request
from pathlib import Path

QUESTION_BANK = Path(__file__).parent / "question_bank"

SOURCES = {
    "leetcode_algorithms_problems.json": "https://leetcode.com/api/problems/algorithms/",
    "leetcode_database_problems.json": "https://leetcode.com/api/problems/database/",
}


def fetch(url: str) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def main():
    for filename, url in SOURCES.items():
        try:
            data = fetch(url)
        except urllib.error.HTTPError as e:
            raise SystemExit(
                f"{url} refused the request (HTTP {e.code}); LeetCode often blocks scripts.\n"
                f"Open it in your browser instead and save the page as question_bank/{filename}"
            )
        problems = data.get("stat_status_pairs")
        if not problems:
            raise SystemExit(f"{url} returned no problems; leaving {filename} unchanged")
        (QUESTION_BANK / filename).write_text(json.dumps(data, indent=2), encoding="utf-8")
        print(f"{filename}: {len(problems)} problems")


if __name__ == "__main__":
    main()
