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
