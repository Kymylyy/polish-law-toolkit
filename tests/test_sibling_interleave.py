"""Siblings whose lines run into each other are one finding (K6.1)."""

from __future__ import annotations

from polish_law_toolkit.diffing import SourceLine, sibling_order


def row(id, number, parent=None):
    return {"id": id, "parent_id": parent, "unit_type": "section", "number": number,
            "number_raw": number, "citation": f"art. 1 ust. {number}", "bracket": "",
            "page_from": 1}


def line(ordinal, unit_id):
    return SourceLine(ordinal=ordinal, page=1, text=f"l{ordinal}", role="text", unit_id=unit_id)


def test_a_sibling_whose_lines_reach_past_the_start_of_the_next_is_reported():
    rows = [row(1, "1"), row(2, "2")]
    found = sibling_order(rows, [line(1, 1), line(2, 2), line(3, 1)])
    assert len(found) == 1 and "przeplatają" in found[0].stored_text


def test_siblings_that_follow_each_other_in_the_file_are_not():
    rows = [row(1, "1"), row(2, "2")]
    assert sibling_order(rows, [line(1, 1), line(2, 1), line(3, 2)]) == []


def test_lines_of_children_count_towards_the_parents_stretch():
    child = dict(row(3, "1"), unit_type="point", parent_id=1)
    rows = [row(1, "1"), row(2, "2"), child]
    found = sibling_order(rows, [line(1, 1), line(2, 2), line(3, 3)])
    assert len(found) == 1


def test_a_provision_whose_first_line_stands_before_the_previous_ones_is_reported_as_stored_far_away():
    from polish_law_toolkit.diffing import reading_order_problems
    rows = [dict(row(1, "1"), unit_type="article", seq=1), dict(row(2, "2"), unit_type="article", seq=2)]
    found = reading_order_problems(rows, [line(5, 1), line(2, 2)])
    assert len(found) == 1 and "stoi w pliku przed" in found[0].stored_text
    assert reading_order_problems(rows, [line(2, 1), line(5, 2)]) == []
