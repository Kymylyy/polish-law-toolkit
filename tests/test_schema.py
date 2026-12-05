"""The schema as a history per part: what a fresh database gets, and that migrating is idempotent.

The schema is the core's history plus one per module, each with its own
version table (`db/schema.py`).  A fresh database gets the basic installation
and no more - no table of a module somebody has not installed - and a second
`migrate` changes nothing.  The old single history (`migrations/legacy/`) is
not part of every copy of the code, so a copy without it must migrate just as
well.  What concerns a database in the old arrangement is in
`test_schema_old_arrangement.py`, which a published copy does not carry.
"""

from __future__ import annotations

from helpers.postgres import catalogue, rows as _rows
from polish_law_toolkit import modules
from polish_law_toolkit.db import schema


def test_a_fresh_database_gets_the_basic_installation_and_nothing_else(blank_database):
    url = blank_database()
    state = schema.migrate(url)
    base = {m.name for m in modules.present() if m.base}
    assert set(state) == {"core", *base}
    tables = {r[0] for r in _rows(url, "SELECT tablename FROM pg_tables "
                                       "WHERE schemaname = 'public'")}
    assert {"acts", "units"} <= tables
    for module in modules.present():
        if module.tables:                  # a module with no tables has nothing to be absent
            assert (set(module.tables) <= tables) == module.base, module.name
    installed = {r[0]: r[1] for r in _rows(url, "SELECT name, active FROM app_modules")}
    assert installed == {name: True for name in base}


def test_migrating_twice_changes_nothing(blank_database):
    url = blank_database()
    schema.migrate(url, install="all")
    first = catalogue(url), schema.read_state(url)
    schema.migrate(url)
    assert (catalogue(url), schema.read_state(url)) == first


def test_a_copy_without_the_old_history_migrates_a_fresh_database_all_the_same(
        blank_database, tmp_path, monkeypatch):
    """The old history is the one directory a fresh installation never reads;
    its absence - a published copy has none - must not be what stops it."""
    monkeypatch.setattr(schema, "LEGACY_DIR", tmp_path / "not-there")
    assert not schema.legacy_history_present()
    url = blank_database()
    state = schema.migrate(url)
    assert state["core"] == schema.head("core")



def test_every_column_pointing_at_the_units_tree_has_an_index_to_find_its_rows_by(blank_database):
    """Deleting an act deletes its `act_nodes`; for each deleted row the database
    looks for the rows pointing at it, and without an index on the pointing
    column that is a scan of the whole table per row - hours for an act of a
    million units, which is what stopped a package import."""
    url = blank_database()
    schema.migrate(url, install="all")
    unindexed = _rows(url, """
        SELECT c.conrelid::regclass::text, a.attname
          FROM pg_constraint c
          JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
         WHERE c.contype = 'f' AND c.confrelid = 'act_nodes'::regclass
           AND NOT EXISTS (SELECT 1 FROM pg_index i
                            WHERE i.indrelid = c.conrelid AND i.indkey[0] = c.conkey[1])""")
    assert unindexed == []
