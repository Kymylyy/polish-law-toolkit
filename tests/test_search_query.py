"""What is typed in the search box becomes a `to_tsquery` expression (`_prepare_fts_query`).

The box takes plain words and a little syntax, and every input - including the
broken ones - has to become a query that parses: after a failed statement
PostgreSQL refuses everything else on the connection, and the page still has to
list the acts under the results.  So the table below is about what comes out, and
the last test is about the server accepting all of it.
"""

from __future__ import annotations

import pytest

from polish_law_toolkit.db import Database
from polish_law_toolkit.db._shared import _prepare_fts_query

CASES = [
    ("podatek", "'podatek'"),
    ("Art. 7", "'Art.' & '7'"),
    ("podatek dochodowy", "'podatek' & 'dochodowy'"),
    ('"podatek dochodowy"', "('podatek' <-> 'dochodowy')"),
    ('"art. 15 ust. 1"', "('art.' <-> '15' <-> 'ust.' <-> '1')"),
    ("dochod*", "'dochod':*"),
    ("a OR b", "'a' | 'b'"),
    ("a AND b", "'a' & 'b'"),
    ("a NOT b", "'a' & !'b'"),
    ("a NEAR b", "'a' & 'b'"),
    ("(a OR b) c", "('a' | 'b') & 'c'"),
    ("a b OR c d", "'a' & 'b' | 'c' & 'd'"),
    ("o'brien", "'o''brien'"),
    ("back\\slash", "'back\\\\slash'"),
    # What cannot be searched for is dropped, not an error.
    ("", ""),
    ("   ", ""),
    ('"', ""),
    ("!!!", ""),
    ("*", ""),
    ("AND", ""),
    ("OR OR", ""),
    (")", ""),
    ("a )", "'a'"),
    ('a "unclosed phrase', "'a' & ('unclosed' <-> 'phrase')"),
    ("((a", "(('a'))"),
]


@pytest.mark.parametrize("typed, expected", CASES)
def test_what_is_typed_becomes_the_query_it_means(typed, expected):
    assert _prepare_fts_query(typed) == expected


@pytest.fixture
def db(tmp_path):
    with Database(tmp_path / "acts.sqlite3") as database:
        yield database


@pytest.mark.parametrize("typed", [t for t, _ in CASES])
def test_the_server_accepts_every_one_of_them(db, typed):
    db.search(typed)                       # must not raise
    # and the connection is still good for the next statement
    assert db.conn.execute("SELECT 1").fetchone()[0] == 1
