"""The message that shares a member's explanation, hidden behind spoiler tags."""

import re

from studybot.problems import Problem

# Characters that can end or escape a spoiler, swapped for lookalikes. One
# character each, so capped input never grows.
ESCAPES = str.maketrans(
    {
        "|": "ǀ",
        "`": "ˋ",
        "\\": "＼",
    }
)
# The header sits outside the spoilers, so nothing in it may open formatting or
# a link that runs on into them.
HEADER_ESCAPES = str.maketrans(
    {
        "*": "∗",
        "_": "＿",
        "~": "∼",
        "[": "［",
    }
)
# Characters that start a heading, quote or list when they begin a line.
MARKERS = {
    "#": "＃",
    ">": "＞",
    "-": "‐",
    "*": "∗",
    "+": "＋",
}
NUMBER_DOT = "․"
# A marker, or the dot of a numbered list, after any indentation on any line.
LINE_START = re.compile(r"(?<![^\r\n])([^\S\r\n]*)(?:([#>*+-])|([0-9]+)\.)")


def _replace_marker(match: re.Match) -> str:
    indent, marker, digits = match.groups()
    return indent + (MARKERS[marker] if marker else digits + NUMBER_DOT)


def _neutralise(text: str) -> str:
    return LINE_START.sub(_replace_marker, text.translate(ESCAPES))


def _header(member_name: str, problem: Problem) -> str:
    name = _neutralise(member_name).translate(HEADER_ESCAPES)
    title = problem.title.translate(ESCAPES).translate(HEADER_ESCAPES)
    return f"{name} explained {problem.number}. {title}"


def explanation_message(
    member_name: str,
    problem: Problem,
    approach: str,
    time_complexity: str,
    space_complexity: str,
) -> str:
    lines = [_header(member_name, problem)]
    lines += [
        f"{label}: ||{_neutralise(text)}||"
        for label, text in (
            ("Approach", approach),
            ("Time complexity", time_complexity),
            ("Space complexity", space_complexity),
        )
    ]
    return "\n".join(lines)
