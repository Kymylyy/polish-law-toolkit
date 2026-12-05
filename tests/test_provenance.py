"""The register of stages, and the promise that unknown stays unknown.

`polish_law_toolkit.provenance` is a table of six rows naming tables and columns it does
not own, so the thing most worth pinning is that the names still resolve: a
column renamed in `schema.sql` leaves a stage pointing at nothing, and the only
symptom would be a stamp that silently never gets written.

The rest is the rule the whole feature rests on - an artefact with no stamp is
one whose provenance we do not know, which is neither "current" nor "old".  It
is one `is None` away from being lost in every predicate that touches it, so it
is asserted here rather than left to be rediscovered.
"""

from __future__ import annotations

import pytest

from polish_law_toolkit import PARSER_VERSION, modules, provenance
from polish_law_toolkit.db import Database
from polish_law_toolkit.provenance import (STAGES, UNKNOWN_VERSION, consequence, current,
                                 is_stale, stage_order)


@pytest.fixture
def db(tmp_path):
    with Database(tmp_path / "acts.sqlite3") as database:
        yield database


def _columns(db, table):
    return {row[0] for row in db.conn.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = 'public' AND table_name = %s", (table,))}


@pytest.mark.parametrize("stage", list(STAGES))
def test_every_stage_names_a_real_column(db, stage):
    """A stage that cannot be stamped is a stage nobody will notice is unstamped."""
    entry = STAGES[stage]
    columns = _columns(db, entry.table)
    assert columns, f"{entry.table} does not exist"
    assert entry.column in columns
    assert entry.act_column in columns


@pytest.mark.parametrize("stage", list(STAGES))
def test_every_stage_is_described(stage):
    entry = STAGES[stage]
    assert entry.name == stage
    assert entry.label and entry.note and entry.scope
    assert entry.version.count(".") == 2


def test_the_pdf_stage_reuses_the_parsers_own_constant():
    """One version, not a copy of it: two numbers would drift apart in a week."""
    assert current("tekst") == PARSER_VERSION


def test_the_stages_do_not_share_one_number():
    """Six histories.  If they were meant to move together there would be one."""
    assert STAGES["tekst"].version != STAGES["kontrola"].version


def test_unknown_is_stale_but_is_not_the_same_question():
    """NULL needs doing again - and the reason is not that it is out of date."""
    assert is_stale("kontrola", None) is True
    assert is_stale("kontrola", "0.0.1") is True
    assert is_stale("kontrola", current("kontrola")) is False


def test_unknown_has_one_wording():
    assert UNKNOWN_VERSION == "nieznana wersja programu"
    assert UNKNOWN_VERSION not in {"—", "?", ""}


def test_stage_order_follows_the_register_not_the_caller():
    """`kontrola` before `tekst` would check what is about to be replaced."""
    assert stage_order({"kontrola", "tekst"}) == ("tekst", "kontrola")
    assert stage_order("tekst") == ("tekst",)
    assert stage_order({"nie-ma-takiego"}) == ()


def test_without_a_module_only_the_cores_stages_are_registered(monkeypatch):
    """A stage names a table and a column; one whose module is not here would
    name a table that is not there either."""
    monkeypatch.setenv(modules.ENV, "")
    modules.reset()
    try:
        assert list(STAGES) == ["tekst", "tozsamosc", "kontrola"]
        assert provenance.DESTRUCTIVE == frozenset()
        assert provenance.DEFAULT_STAGES == ("tekst", "tozsamosc", "kontrola")
    finally:
        monkeypatch.undo()
        modules.reset()


def test_an_unstamped_artefact_is_never_described_as_an_old_one():
    """The sentence a reader gets must not claim what we cannot know.

    Both statuses lead to the same button, so it is tempting to give them the
    same sentence - and the first draft did, which had the panel saying
    "odczytano starszą gramatyką" over rows carrying no stamp at all.  That is
    the application asserting exactly the knowledge these stamps exist to stop
    it faking: a missing record means we cannot say what produced the row, and
    for all anyone knows it was today's code.
    """
    note = STAGES["kontrola"].note
    stale = consequence("nieaktualna", note)
    unknown = consequence("nieznana", note)

    assert "starszą" in stale
    assert "starszą" not in unknown
    assert unknown.startswith("Nie wiadomo")
    # The consequence is the same in both; only the claim about provenance
    # differs, so the note itself must carry no claim of its own.
    assert note in stale and note in unknown
    assert "starsz" not in note

    # Nothing to say where there is nothing to report.
    assert consequence("aktualna", note) == ""
    assert consequence("brak", note) == ""
