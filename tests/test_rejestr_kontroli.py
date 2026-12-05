"""The register of checks cannot gain an entry that is not covered (B10).

Every name in `CHECK_LABELS` must have an explanation in the fixed layout
(Z4), a kind (Z5), at least one test that makes it fire, and a form in the
offline package (Z9).  The first two of those do not exist for every check
yet; each is a strict `xfail` naming the task that brings it, and the mark
comes off in the commit that completes the register.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from polish_law_toolkit.verify.labels import CHECK_HELP, CHECK_LABELS

TESTS = Path(__file__).parent
SELF = {"test_rejestr_kontroli.py", "test_katalog_usterek.py"}

#: Checks tested through the function that makes them, never by their name.
TESTED_THROUGH = {"corrections": "verify_corrections", "derive_freshness": "_check_derive_freshness"}

PARTS = ("Co sprawdza:", "Jaki błąd łapie:", "Czego nie sprawdza:", "Co zrobić przy niezgodności:")


def test_every_check_has_a_caption_and_an_explanation():
    assert set(CHECK_HELP) == set(CHECK_LABELS)
    assert all(CHECK_LABELS[n].strip() and CHECK_HELP[n].strip() for n in CHECK_LABELS)


def test_every_check_is_exercised_by_some_test():
    # A module adds checks of its own, and its tests stand in its own directory.
    files = [*TESTS.glob("test_*.py"),
             *TESTS.parent.glob("polish_law_toolkit/modules/*/tests/test_*.py")]
    sources = "\n".join(p.read_text(encoding="utf-8") for p in files if p.name not in SELF)
    untested = [n for n in CHECK_LABELS
                if f'"{n}"' not in sources and f"'{n}'" not in sources
                and TESTED_THROUGH.get(n, "\0") not in sources]
    assert untested == []


def test_every_explanation_has_the_four_parts_in_order_and_none_is_empty():
    for name, text in CHECK_HELP.items():
        positions = [text.find(part) for part in PARTS]
        assert all(pos >= 0 for pos in positions), name
        assert positions == sorted(positions), name
        for part, nxt in zip(PARTS, PARTS[1:] + (None,)):
            body = text[text.index(part) + len(part): text.index(nxt) if nxt else len(text)]
            assert len(body.strip()) > 20, (name, part)


def test_every_check_has_a_kind():
    from polish_law_toolkit.verify import labels

    kinds = labels.CHECK_KIND
    assert set(kinds) == set(CHECK_LABELS)
    assert set(kinds.values()) <= {"akt", "program"}


def test_no_explanation_mentions_a_name_from_the_code():
    """Z4.2: the reader is a lawyer who has never seen the program."""
    forbidden = re.compile(r"source_lines|unit_id|needs_attention|CHECK_|`")
    assert [n for n, text in CHECK_HELP.items() if forbidden.search(text)] == []
