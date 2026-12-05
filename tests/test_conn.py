"""What `db.conn` promises, which is what `sqlite3` did and psycopg does not.

The package was written against `sqlite3.Connection` and `sqlite3.Row`, and
leans on their particulars in a few hundred places.  Each test here is one
particular, stated so that the next change of driver cannot lose it quietly.
"""

from __future__ import annotations

import pytest

from polish_law_toolkit.db import Database
from polish_law_toolkit.db._row import Row


@pytest.fixture
def db(tmp_path):
    with Database(tmp_path / "acts.sqlite3") as database:
        yield database


def _run(db, requested="DU/1/1"):
    return db.conn.execute(
        "INSERT INTO import_runs (requested, status, started_at, kind) "
        "VALUES (%s, 'done', '2026-01-01', 'single') RETURNING id", (requested,)).fetchone()[0]


# --------------------------------------------------------------------- Row


def test_a_row_is_read_by_position_and_by_name(db):
    row = db.conn.execute("SELECT 7 AS seven, 'x' AS letter").fetchone()
    assert isinstance(row, Row)
    assert (row[0], row[1]) == (7, "x")
    assert (row["seven"], row["letter"]) == (7, "x")


def test_a_row_iterates_its_values_not_its_names(db):
    row = db.conn.execute("SELECT 1 AS a, 2 AS b").fetchone()
    assert tuple(row) == (1, 2)
    assert list(row) == [1, 2]
    assert len(row) == 2


def test_a_row_makes_a_dict_by_dict_and_by_unpacking(db):
    row = db.conn.execute("SELECT 1 AS a, 2 AS b").fetchone()
    assert dict(row) == {"a": 1, "b": 2}
    assert {**row, "c": 3} == {"a": 1, "b": 2, "c": 3}
    assert row.keys() == ["a", "b"]


def test_a_name_the_row_does_not_carry_is_an_index_error(db):
    """`rows.get`, `course.py` and `diffing/model.py` catch exactly this to mean
    "this row predates that column"."""
    row = db.conn.execute("SELECT 1 AS a").fetchone()
    with pytest.raises(IndexError):
        row["missing"]


def test_a_row_has_no_methods_that_could_shadow_a_column(db):
    """A template that writes `row.items` means the column `items` of
    `import_checks`; a method of that name would be returned instead."""
    row = db.conn.execute("SELECT 1 AS items").fetchone()
    for name in ("items", "values", "get", "count", "index"):
        assert not hasattr(row, name), name


# -------------------------------------------------------------- transactions


def test_with_the_connection_commits_and_does_not_close_it(db):
    """psycopg's own `with conn:` closes; the twenty-odd call sites mean sqlite3's."""
    with db.conn:
        run_id = _run(db)
    # Still usable, and what was written is visible from another connection.
    assert db.conn.execute("SELECT 1").fetchone()[0] == 1
    with Database(db.url) as other:
        assert other.get_run(run_id) is not None


def test_with_the_connection_rolls_back_when_the_block_raises(db):
    with pytest.raises(RuntimeError):
        with db.conn:
            run_id = _run(db)
            raise RuntimeError("boom")
    assert db.get_run(run_id) is None
    assert db.conn.execute("SELECT 1").fetchone()[0] == 1


def test_a_read_does_not_leave_a_transaction_open(db):
    """Otherwise every page's read-only connection would sit `idle in
    transaction` holding locks that stop a migration or a `TRUNCATE`."""
    db.conn.execute("SELECT COUNT(*) FROM acts").fetchone()
    assert not db.conn.in_transaction


def test_the_first_write_opens_one_and_commit_ends_it(db):
    _run(db)
    assert db.conn.in_transaction
    db.conn.commit()
    assert not db.conn.in_transaction


def test_a_connection_closed_with_work_pending_leaves_nothing_behind(db):
    other = Database(db.url)
    run_id = _run(other)
    other.close()                                    # not committed
    assert db.get_run(run_id) is None


def test_commit_and_rollback_with_nothing_open_are_harmless(db):
    db.conn.commit()
    db.conn.rollback()
    assert db.conn.execute("SELECT 1").fetchone()[0] == 1


# ------------------------------------------------------------------- values


def test_a_bool_is_stored_as_the_number_the_flag_columns_hold(db):
    """The flag columns are INTEGER 0/1; a bare `True` would be a boolean."""
    assert db.conn.execute("SELECT %s + 1", (True,)).fetchone()[0] == 2


def test_a_nul_byte_in_text_is_taken_out_instead_of_refused(db):
    """A PDF's text layer sometimes carries one; PostgreSQL will not store it."""
    db.conn.execute(
        "INSERT INTO acts (eli, publisher, year, position, title, display_address, imported_at) "
        "VALUES (%s, 'DU', 2020, 1, %s, 'Dz.U. 2020 poz. 1', '2026-01-01')",
        ("DU/2020/1", "Ustawa" + chr(0) + " o czymś"))
    db.conn.commit()
    assert db.get_act("DU/2020/1")["title"] == "Ustawa o czymś"


def test_a_percent_sign_in_a_parameter_is_not_a_placeholder(db):
    assert db.conn.execute("SELECT %s", ("50% of it",)).fetchone()[0] == "50% of it"


# ----------------------------------------------------------------- the path


def test_a_path_is_an_error_outside_the_suite():
    from polish_law_toolkit.db.connection import Connection

    saved, Connection.path_resolver = Connection.path_resolver, None
    try:
        with pytest.raises(TypeError, match="not the path"):
            Database(__import__("pathlib").Path("acts.sqlite3"))
    finally:
        Connection.path_resolver = saved
