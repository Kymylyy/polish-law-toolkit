"""The words on the differences page are the reader's, not the program's.

The page is read by a lawyer who has never seen the importer, so a label that
says "jednostka" (the program's word for a provision), "parser" or "czytnik"
leaves them guessing what is wrong.  The same list of words is kept out of
every text the page prints: the label of a kind, its two explanations and the
headings of the groups.
"""

from __future__ import annotations

import re

from polish_law_toolkit.diffing import KIND_LABELS, WHY
from polish_law_toolkit.diffing.kind_help import CAUSE, WHAT, all_kind_help
from polish_law_toolkit.diffing.model import DIFF_GROUPS, GROUP_LABELS

PROGRAMS_WORDS = re.compile(
    r"jednostk|parser|czytni|winiet|ogon|rodzeństw|wersalik|importer|mebl",
    re.IGNORECASE)


def _texts():
    for table in (KIND_LABELS, WHAT, CAUSE, WHY, GROUP_LABELS):
        yield from table.items()
    for group_id, heading, _kinds in DIFF_GROUPS:
        yield group_id, heading


def test_no_text_on_the_differences_page_uses_a_word_of_the_program():
    assert [(key, text) for key, text in _texts() if PROGRAMS_WORDS.search(text)] == []


def test_every_kind_has_a_label_and_an_explanation():
    assert [k for k in KIND_LABELS if k not in WHAT] == []
    assert all(KIND_LABELS[k].strip() and all_kind_help()[k].strip() for k in KIND_LABELS)


def test_the_two_directions_of_a_missing_text_are_named_apart():
    assert KIND_LABELS["pdf_only"] == "w PDF-ie jest, w programie brakuje"
    assert KIND_LABELS["program_only"] == "w programie jest, w PDF-ie nie ma"
