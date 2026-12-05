"""The footnote mark of the act's title is not the first point of anything (K7.3, K11.3).

Eight consolidated texts - the akcyza, PIT/CIT and KAS among them - carried a
"pkt 1" at the very top of the tree, above every provision, because the layout
set the title's raised "1)" down as a line of its own and a bare "1)" is also
how a first point begins.  Every one of them was read by the 2.5.1 parser; the
current one still did it.
"""

from __future__ import annotations

from conftest import LADDER, build, line
from helpers.pdf import built


def title_lines():
    return [
        line(237.0, "USTAWA", centered=True),
        line(203.0, "z dnia 6 grudnia 2008 r.", centered=True),
        line(318.0, "1)"),
        line(203.0, "o podatku akcyzowym", centered=True),
        line(97.0, "Art. 1. 1. Ustawa reguluje opodatkowanie."),
    ]


def test_the_titles_footnote_mark_opens_no_point_above_the_provisions():
    root = build(title_lines(), LADDER)
    assert [u.unit_type for u in root.children] == ["article"]


def test_the_mark_is_kept_with_the_title_not_with_a_provision():
    root, builder = built(title_lines(), LADDER)
    assert builder._title_footnote_refs == [1]
    assert "o podatku akcyzowym" in builder._title_lines
    assert not any(u.unit_type == "point" for u in root.walk())


def test_a_bare_one_after_the_first_provision_is_still_a_point():
    root = build([
        *title_lines(),
        line(97.0, "2. Zwalnia się od podatku:"),
        line(71.0, "1) dochody rolnicze;"),
    ], LADDER)
    assert any(u.unit_type == "point" and u.number == "1" for u in root.walk())
