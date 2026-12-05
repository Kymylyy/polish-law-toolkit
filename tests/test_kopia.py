"""The copy that replaces the hand-made `.bak` files: `kopia` and `kopia --przywroc`.

Run against the real server on a database of its own - a dump and a restore are
what they are only against one - and that database is dropped by the test, never
the run's.  Slow by this suite's standard (seconds), so one round trip proves
the whole thing and the rest is the rotation, which needs no server.
"""

from __future__ import annotations

import os
import time

import pytest

from polish_law_toolkit.db import schema

from helpers import postgres as pg
from helpers.acts import store
from polish_law_toolkit.cli.commands.database import make_backup, restore_backup, rotate
from polish_law_toolkit.db import Database
from polish_law_toolkit.memwatch import Brake, Memory

GIB = 1024 ** 3


def _brake() -> Brake:
    return Brake(read=lambda: Memory(16 * GIB, 8 * GIB, 8 * GIB, 4 * GIB), say=lambda _l: None)


def test_only_the_newest_dumps_are_kept(tmp_path):
    for n in range(8):
        (tmp_path / f"sejm-20261003-10000{n}.dump").write_bytes(b"x")
    (tmp_path / "other.txt").write_text("not a dump")

    gone = rotate(tmp_path, keep=3)

    assert [p.name for p in gone] == [f"sejm-20261003-10000{n}.dump" for n in range(5)]
    assert sorted(p.name for p in tmp_path.glob("sejm-*.dump")) == [
        f"sejm-20261003-10000{n}.dump" for n in (5, 6, 7)]
    assert (tmp_path / "other.txt").exists()


@pytest.fixture
def scratch(tmp_path, postgres_for_the_suite):
    """A database of its own, cloned from the template, dropped afterwards."""
    server = postgres_for_the_suite
    server.ensure()
    name = pg.unique_name("kopia")
    pg.create_database(server.server, name, template=server.template)
    url = pg.with_database(server.server, name)
    yield url
    from polish_law_toolkit.db.engine import forget_engine

    forget_engine(url)
    pg.drop_database(server.server, name)


def test_a_dump_restores_what_was_in_the_database_and_nothing_else(scratch, tmp_path):
    with Database(scratch) as db:
        store(db)
        db.conn.commit()
        before = db.conn.execute("SELECT COUNT(*) FROM units").fetchone()[0]
    assert before > 0

    dump = make_backup(scratch, tmp_path, brake=_brake())
    assert dump.stat().st_size > 0

    with Database(scratch) as db:                  # change it after the dump
        db.conn.execute("DELETE FROM acts")
        db.conn.commit()
        assert db.conn.execute("SELECT COUNT(*) FROM units").fetchone()[0] == 0

    from polish_law_toolkit.db.engine import forget_engine

    forget_engine(scratch)                          # its pooled sessions block a DROP
    restore_backup(scratch, dump, brake=_brake())

    with Database(scratch) as db:
        assert db.conn.execute("SELECT COUNT(*) FROM units").fetchone()[0] == before
        # The locale came back too: the sort order of the texts depends on it.
        assert db.conn.execute(
            "SELECT datcollate FROM pg_database WHERE datname = current_database()"
        ).fetchone()[0] == "C"
        assert (db.conn.execute("SELECT version_num FROM alembic_version_core").fetchone()[0]
                == schema.head("core"))


def test_pg_dump_is_found_in_a_homebrew_keg_that_is_not_on_the_path(tmp_path, monkeypatch):
    # Homebrew's `postgresql@16` is keg-only: `brew install` leaves `pg_dump`
    # off PATH, which is what a Mac that installed it via the setup script saw.
    from polish_law_toolkit.cli.commands import database

    keg = tmp_path / "opt" / "postgresql@16" / "bin"
    keg.mkdir(parents=True)
    (keg / "pg_dump").write_text("")
    monkeypatch.delenv("POLISH_LAW_TOOLKIT_PG_BIN", raising=False)
    monkeypatch.setattr(database.shutil, "which", lambda _name: None)
    monkeypatch.setattr(database, "PG_BIN_GLOBS", (f"{tmp_path.as_posix()}/opt/postgresql*/bin",))

    assert database.pg_tool("pg_dump") == str(keg / "pg_dump")
