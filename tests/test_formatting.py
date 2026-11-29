import pytest

from studybot.formatting import explanation_message
from studybot.problems import Problem

TWO_SUM = Problem(1, "Two Sum", "two-sum", "algorithms", 1, False)
LONG_TITLE = Problem(9999, "t" * 150, "long", "algorithms", 3, False)


def test_header_and_labelled_lines():
    out = explanation_message("ann", TWO_SUM, "hashmap", "O(n)", "O(1)")
    header, *lines = out.split("\n")
    assert "ann" in header and "1. Two Sum" in header and "http" not in out
    assert lines == [
        "Approach: ||hashmap||",
        "Time complexity: ||O(n)||",
        "Space complexity: ||O(1)||",
    ]


def test_hostile_text_stays_hidden():
    out = explanation_message(
        "a||b", TWO_SUM, "```py\nx || y ``` end\\", "O(n)||", "`"
    )
    assert out.count("||") == 6 and "`" not in out and "\\" not in out
    assert out.count("|") == 12


def test_replacements_are_one_for_one():
    out = explanation_message("ann", TWO_SUM, "a|b`c\\d", "O(n)", "O(1)")
    assert "||aǀbˋc＼d||" in out


def test_max_length_fits():
    out = explanation_message("n" * 32, LONG_TITLE, "|" * 1500, "`" * 100, "\\" * 100)
    assert len(out) <= 2000


def test_labels_outside_spoilers_leak_nothing():
    out = explanation_message("ann", TWO_SUM, "hashmap", "O(n)", "O(n)")
    visible = "".join(out.split("||")[::2])
    assert "hashmap" not in visible and "O(n)" not in visible


def test_block_markdown_neutralised():
    out = explanation_message(
        "ann",
        TWO_SUM,
        "1. sort\n  - scan\n* two pointers\n# done\n> note\n-# small",
        "O(n)",
        "O(1)",
    )
    for marker in ["1. ", "- ", "* ", "# ", "> ", "-# "]:
        assert not any(
            line.lstrip("| ").startswith(marker) for line in out.split("\n")[1:]
        )


def test_every_line_start_is_neutralised():
    text = "# a\n\t- b\r> c\r\n  12. d\n* e"
    out = explanation_message("ann", TWO_SUM, text, "- f", "> g")
    assert "||＃ a\n\t‐ b\r＞ c\r\n  12․ d\n∗ e||" in out
    assert "||‐ f||" in out and "||＞ g||" in out


def test_member_name_line_start_is_neutralised():
    out = explanation_message("# ann", TWO_SUM, "x", "y", "z")
    assert out.startswith("＃ ann")


def test_markers_inside_a_line_are_kept():
    text = "n - 1 > 0 # i * 2. 3.\nv2. next"
    out = explanation_message("ann-b", TWO_SUM, text, "O(n)", "O(1)")
    assert f"||{text}||" in out and out.startswith("ann-b")


def test_header_name_cannot_open_formatting():
    out = explanation_message("x**_~[", TWO_SUM, "n**2 _a_ ~~b~~ [c]", "y", "z")
    header, approach = out.split("\n")[:2]
    assert header == "x∗∗＿∼［ explained 1. Two Sum"
    assert approach == "Approach: ||n**2 _a_ ~~b~~ [c]||"


def test_header_title_cannot_break_spoilers():
    hostile = Problem(7, "a*_~[ || ` \\", "hostile", "algorithms", 1, False)
    header = explanation_message("ann", hostile, "x", "y", "z").split("\n")[0]
    assert header == (
        "ann explained 7. "
        "a∗＿∼［ ǀǀ ˋ ＼"
    )


def test_plus_list_neutralised():
    out = explanation_message("+ ann", TWO_SUM, "+ a\n  + b\nc + d", "y", "z")
    assert out.startswith("＋ ann")
    assert "||＋ a\n  ＋ b\nc + d||" in out


def test_max_length_fits_with_hostile_header():
    title = Problem(9999, "[" * 150, "long", "algorithms", 3, False)
    out = explanation_message("*" * 32, title, "+" * 1500, "_" * 100, "~" * 100)
    assert len(out) <= 2000


def test_parenthesis_numbered_list_neutralised():
    out = explanation_message("1) ann", TWO_SUM, "1) x\n  2) y\nf(3) z 4)", "y", "z")
    assert out.startswith("1❩ ann")
    assert "||1❩ x\n  2❩ y\nf(3) z 4)||" in out


# Every character str.splitlines treats as ending a line.
@pytest.mark.parametrize(
    "end", list("\n\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029"), ids=ascii
)
def test_every_line_break_starts_a_line(end):
    text = end.join(["a", "# b", "  - c", "> d", "1. e", "* f", "+ g", "2) h"])
    expected = end.join(
        [
            "a",
            "＃ b",
            "  ‐ c",
            "＞ d",
            "1․ e",
            "∗ f",
            "＋ g",
            "2❩ h",
        ]
    )
    assert f"||{expected}||" in explanation_message("ann", TWO_SUM, text, "y", "z")
