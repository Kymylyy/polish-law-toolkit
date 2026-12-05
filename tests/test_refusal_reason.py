"""The parser says why it turned a marker down, and the database keeps lines unique (K13.1, K5.3)."""

from __future__ import annotations

from polish_law_toolkit.db.conn import UniqueViolation

import pytest

from helpers.pdf import built, line, numbered
from helpers.acts import store
from polish_law_toolkit.db import Database


def test_a_marker_the_numbering_guard_turned_down_carries_the_reason():
    _, builder = built(numbered([
        line(97.0, "Art. 1. 1. Pierwszy ustęp."),
        line(97.0, "2. Drugi ustęp."),
        line(97.0, "2. Powtórzony drugi."),
        line(97.0, "1. Cofnięty pierwszy."),
    ]))
    reasons = [a.refused_because for a in builder.assignments if a.role == "swallowed"]
    assert any("powtarza" in r for r in reasons)
    assert any("nie następuje po" in r for r in reasons)
    assert all(a.refused_because == "" for a in builder.assignments if a.role != "swallowed")


def test_the_reason_is_stored_with_the_line_and_comes_back_in_the_finding(tmp_path):
    from polish_law_toolkit.graph import read_source_lines

    with Database(tmp_path / "acts.sqlite3") as db:
        act_id, text_id, _ = store(db, source_lines=True)
        db.conn.execute("UPDATE source_lines SET role = 'swallowed', refused_because = 'numer 2 powtarza poprzedni' "
                        "WHERE text_id = %s AND ordinal = 1", (text_id,))
        stored = [ln for ln in read_source_lines(db, text_id) if ln.role == "swallowed"]
    assert stored and stored[0].refused_because == "numer 2 powtarza poprzedni"


def test_the_database_refuses_two_lines_with_the_same_ordinal_in_one_text(tmp_path):
    with Database(tmp_path / "acts.sqlite3") as db:
        act_id, text_id, _ = store(db, source_lines=True)
        with pytest.raises(UniqueViolation):
            db.conn.execute(
                "INSERT INTO source_lines (act_id, text_id, ordinal, role, text) VALUES (%s, %s, 0, 'text', 'x')",
                (act_id, text_id))


def test_a_marker_inside_a_quotation_says_so_while_staying_text():
    _, builder = built(numbered([
        line(97.0, "Art. 1. Wstawia się art. 2 w brzmieniu: „"),
        line(97.0, "Art. 2. Cudzy przepis, który ustawa tylko cytuje."),
    ]))
    reasons = [(a.role, a.refused_because) for a in builder.assignments if a.refused_because]
    assert reasons and "cytacie" in reasons[0][1] and reasons[0][0] == "text"
