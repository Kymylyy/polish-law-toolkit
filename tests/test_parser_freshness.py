"""Whether a text was read by today's parser, asked again at every view.

The stored verdict is true only on the day of import: it said "current" for 83
texts read by an older parser, because nothing recomputed it once the program
moved on.  Four states, and versions compared as numbers.
"""

from __future__ import annotations

import pytest

import polish_law_toolkit.verify.content as content
from polish_law_toolkit import PARSER_VERSION
from polish_law_toolkit.db import Database
from polish_law_toolkit.evidence import checks_with_items
from helpers.acts import store


@pytest.fixture
def db(tmp_path):
    with Database(tmp_path / "acts.sqlite3") as database:
        yield database


def test_a_text_read_by_todays_parser_is_current():
    check = content._check_parser_freshness(PARSER_VERSION)
    assert check.passed and PARSER_VERSION in check.detail


def test_a_text_read_by_an_older_parser_says_so_and_how_to_redo_it(monkeypatch):
    monkeypatch.setattr(content, "PARSER_VERSION", "2.10.0")
    check = content._check_parser_freshness("2.9.0")
    assert not check.passed
    assert "starszą" in check.detail and "Stan i działania" in check.detail


def test_versions_are_compared_as_numbers_not_as_strings(monkeypatch):
    """As strings "2.10.0" sorts before "2.9.0" and would be called older."""
    monkeypatch.setattr(content, "PARSER_VERSION", "2.9.0")
    check = content._check_parser_freshness("2.10.0")
    assert check.passed and "nowszą" in check.detail


def test_a_text_read_by_code_this_program_lacks_is_not_to_be_read_again(monkeypatch):
    monkeypatch.setattr(content, "PARSER_VERSION", "2.6.0")
    check = content._check_parser_freshness("2.7.0")
    assert "innej gałęzi" in check.detail and "cofnęłoby" in check.detail
    assert "Przetwarzanie od nowa" not in check.detail


def test_a_text_with_no_stamp_is_unknown_not_old():
    check = content._check_parser_freshness(None)
    assert not check.passed and "nieznana wersja" in check.detail


def test_the_verdict_on_the_page_follows_the_program_not_the_day_of_import(db, monkeypatch):
    act_id, text_id, _ = store(db)
    db.conn.execute("UPDATE act_texts SET parser_version = %s WHERE id = %s",
                    (PARSER_VERSION, text_id))
    db.conn.commit()

    def freshness():
        rows = {r["name"]: r for r in checks_with_items(db, act_id, text_id)}
        return rows["parser_freshness"]

    assert freshness()["passed"]
    # The program moves on; the stored text has not been touched.
    monkeypatch.setattr(content, "PARSER_VERSION", "99.0.0")
    assert not freshness()["passed"]
