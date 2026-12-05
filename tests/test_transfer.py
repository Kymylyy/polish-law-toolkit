"""The one-off move of an SQLite database into PostgreSQL (`polish_law_toolkit.transfer`).

The source is built from rows the application wrote - `store` puts an act, its
units and its source lines through the same code the importer uses - mirrored
into an SQLite file, and moved into a second, fresh database of the run.  What is
asserted is what the tool promises: every table arrives row for row, the
indexes and constraints that came off for the load are back, the sequences stand
past the ids that were kept, and a transfer that cannot be trusted refuses
instead of starting.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import psycopg
import pytest

from helpers.acts import store
from helpers.sqlite_mirror import mirror
from polish_law_toolkit.db import Database
from polish_law_toolkit.memwatch import Brake, Memory, MemoryExhausted
from polish_law_toolkit.transfer import STATE, TransferRefused, transfer

GIB = 1024 ** 3


def _ample() -> Memory:
    return Memory(16 * GIB, 8 * GIB, 8 * GIB, 4 * GIB)


def _brake() -> Brake:
    return Brake(read=_ample, say=lambda _line: None)


@pytest.fixture
def source(tmp_path, postgres_for_the_suite):
    """An SQLite file holding what `store` wrote, and the rows it holds."""
    with Database(tmp_path / "source.sqlite3") as db:
        store(db, source_lines=True)
        db.conn.commit()
        url = db.url
    path = tmp_path / "old.sqlite3"
    counts = mirror(postgres_for_the_suite.ensure(), path)
    assert counts["units"] > 0 and counts["source_lines"] > 0
    return path, counts


@pytest.fixture
def target(tmp_path):
    """A second, empty database of the run, migrated."""
    return Database.path_resolver(tmp_path / "target.sqlite3")


def _count(url: str, table: str) -> int:
    from polish_law_toolkit.db.engine import get_engine

    with get_engine(url).connect() as conn:
        return conn.exec_driver_sql(f'SELECT COUNT(*) FROM "{table}"').scalar()


def _catalogue(url: str) -> tuple[set[str], int]:
    with Database(url) as db:
        indexes = {r[0] for r in db.conn.execute(
            "SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")}
        constraints = db.conn.execute(
            "SELECT COUNT(*) FROM pg_constraint WHERE contype = 'f' "
            "AND connamespace = 'public'::regnamespace").fetchone()[0]
    return indexes, constraints


def test_every_table_arrives_row_for_row_and_is_verified(source, target):
    path, counts = source
    report = transfer(path, target, brake=_brake(), say=lambda _l: None)

    assert report.ok
    assert all(t.verified for t in report.tables)
    for table, rows in counts.items():
        assert _count(target, table) == rows, table


def test_the_indexes_and_constraints_that_came_off_are_put_back(source, target):
    path, _counts = source
    with Database(target) as db:
        before = _catalogue(target)
    transfer(path, target, brake=_brake(), say=lambda _l: None)

    assert _catalogue(target) == before
    with Database(target) as db:
        assert db.conn.execute("SELECT to_regclass(%s)", (STATE,)).fetchone()[0] is None


def test_the_sequences_stand_past_the_ids_that_were_kept(source, target):
    path, _counts = source
    transfer(path, target, brake=_brake(), say=lambda _l: None)

    with Database(target) as db:
        largest = db.conn.execute("SELECT MAX(id) FROM units").fetchone()[0]
        fresh = db.conn.execute(
            "SELECT nextval(pg_get_serial_sequence('units', 'id'))").fetchone()[0]
    assert fresh == largest + 1


def test_a_target_that_is_not_empty_is_refused_before_anything_is_written(source, target):
    path, _counts = source
    with Database(target) as db:
        store(db)
        db.conn.commit()
    with pytest.raises(TransferRefused, match="nie jest pusta"):
        transfer(path, target, brake=_brake(), say=lambda _l: None)
    with Database(target) as db:
        assert db.conn.execute("SELECT to_regclass(%s)", (STATE,)).fetchone()[0] is None


def test_a_file_of_another_version_is_refused(source, target):
    path, _counts = source
    with sqlite3.connect(path) as lite:
        lite.execute("PRAGMA user_version = 19")
    with pytest.raises(TransferRefused, match="user_version 19"):
        transfer(path, target, brake=_brake(), say=lambda _l: None)


def test_a_value_the_column_cannot_hold_is_refused_and_named(source, target):
    """SQLite stores text in an integer column; PostgreSQL would fail half way."""
    path, _counts = source
    with sqlite3.connect(path) as lite:
        lite.execute("UPDATE units SET seq = 'abc' WHERE id = (SELECT MIN(id) FROM units)")
    with pytest.raises(TransferRefused, match=r"units\.seq: 1 wartości niewłaściwego typu \(1x text\)"):
        transfer(path, target, brake=_brake(), say=lambda _l: None)


def test_a_row_that_breaks_a_foreign_key_in_the_file_is_refused(source, target):
    path, _counts = source
    with sqlite3.connect(path) as lite:
        lite.execute("UPDATE units SET text_id = 99999 WHERE id = (SELECT MIN(id) FROM units)")
    with pytest.raises(TransferRefused, match="klucz obcy"):
        transfer(path, target, brake=_brake(), say=lambda _l: None)


def test_a_nul_byte_in_the_text_is_taken_out_and_the_table_still_verifies(source, target):
    path, _counts = source
    with sqlite3.connect(path) as lite:
        lite.execute("UPDATE units SET text = ? WHERE id = (SELECT MIN(id) FROM units)",
                     ("before" + chr(0) + "after",))
    report = transfer(path, target, brake=_brake(), say=lambda _l: None)

    assert report.ok
    assert sum(t.nul_removed for t in report.tables) == 1


def test_an_interrupted_transfer_resumes_at_the_first_unfinished_table(source, target):
    path, counts = source

    class Dies(Brake):
        calls = 0

        def checkpoint(self):
            Dies.calls += 1
            if Dies.calls == 4:
                raise MemoryExhausted("test")
            return _ample()

    with pytest.raises(MemoryExhausted):
        transfer(path, target, brake=Dies(read=_ample, say=lambda _l: None),
                 say=lambda _l: None, batch=1)
    # A fresh start is refused: the state of the first one is still there.
    with pytest.raises(TransferRefused, match="nie skończyło"):
        transfer(path, target, brake=_brake(), say=lambda _l: None)

    report = transfer(path, target, brake=_brake(), resume=True, say=lambda _l: None)
    assert report.ok
    for table, rows in counts.items():
        assert _count(target, table) == rows, table


def test_the_source_file_is_not_changed_by_being_read(source, target):
    path, _counts = source
    before = path.read_bytes()
    transfer(path, target, brake=_brake(), say=lambda _l: None)
    assert path.read_bytes() == before


def test_a_single_precision_value_is_the_same_datum_in_the_file_and_in_the_column():
    """A `real` column hands back what four bytes can hold; the file holds the
    double it was written from.  They must digest alike, or a verified
    transfer of such a table would report a difference that is not one."""
    import struct

    from polish_law_toolkit import transfer

    in_the_file = 0.1
    in_the_column = struct.unpack("f", struct.pack("f", in_the_file))[0]

    assert in_the_file != in_the_column
    assert transfer._canonical(in_the_file, "real") == transfer._canonical(in_the_column, "real")
    assert transfer._ACCEPTS["real"]
