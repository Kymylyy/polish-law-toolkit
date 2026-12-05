"""A provision's page range is the pages of its own lines and of what it holds (K8.1, K8.5)."""

from __future__ import annotations

from polish_law_toolkit.diffing import SourceLine
from polish_law_toolkit.verify.content import _check_page_ranges


def row(id, citation, first, last, parent=None):
    return {"id": id, "citation": citation, "page_from": first, "page_to": last, "parent_id": parent}


def line(ordinal, page, unit_id):
    return SourceLine(ordinal=ordinal, page=page, text="x", role="text", unit_id=unit_id)


def test_a_provision_with_a_line_outside_its_range_of_pages_is_reported():
    rows = [row(1, "art. 1", 2, 2)]
    check = _check_page_ranges(rows, 10, [line(1, 2, 1), line(2, 3, 1)])
    assert not check.passed and check.items == ["art. 1"]


def test_a_parent_that_does_not_reach_the_pages_of_its_child_is_reported():
    rows = [row(1, "art. 1", 2, 2), row(2, "art. 1 ust. 1", 2, 4, parent=1)]
    check = _check_page_ranges(rows, 10, [line(1, 2, 1), line(2, 2, 2), line(3, 4, 2)])
    assert check.items == ["art. 1"]


def test_a_range_that_matches_the_lines_and_the_children_passes():
    rows = [row(1, "art. 1", 2, 4), row(2, "art. 1 ust. 1", 2, 4, parent=1)]
    assert _check_page_ranges(rows, 10, [line(1, 2, 1), line(2, 4, 2)]).passed
