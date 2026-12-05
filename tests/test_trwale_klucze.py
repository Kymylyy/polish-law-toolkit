"""Trwałe klucze, znacznik zmiany i nagrobki (`c0014`, `db/stability.py`): numery wierszy nie są adresem."""

import hashlib
import uuid

import pytest

from conftest import build, line
from helpers.acts import META
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database

pytestmark = pytest.mark.core

OLD = [line(97, "Art. 1. Ustawa reguluje opodatkowanie dochodów osób prawnych."),
       line(97, "Art. 2. Przepisy ogólne.")]


@pytest.fixture
def db(tmp_path):
    with Database(Settings(root=tmp_path).database_url) as database:
        database.act_id = database.upsert_act(META)
        database.conn.commit()
        yield database


def _read(db, lines, sha="a" * 20, file_name="U.pdf", text_type="U"):
    text_id = db.replace_text(
        db.act_id, text_type=text_type, text_type_label="t.j.", file_name=file_name,
        source_url="", source_format="pdf", sha256=sha, byte_size=1, page_count=1,
        basis_note=None, stats={}, warnings=[], make_primary=False)
    ids = db.insert_units(db.act_id, text_id, build(lines))
    db.conn.commit()
    return text_id, ids


def _key(db, text_id):
    return db.conn.execute("SELECT text_key FROM act_texts WHERE id = %s", (text_id,)).fetchone()[0]


def test_reading_the_same_pdf_again_gives_the_same_key_under_another_number(db):
    first, _ = _read(db, OLD)
    before = _key(db, first)
    second, _ = _read(db, OLD)

    assert first != second
    assert _key(db, second) == before == "DU/1992/86|U|U.pdf|" + "a" * 16


def test_a_different_pdf_under_the_same_name_is_a_different_text(db):
    first, _ = _read(db, OLD, sha="a" * 20)
    key = _key(db, first)
    second, _ = _read(db, OLD, sha="b" * 20)

    assert _key(db, second) != key


def test_the_map_says_where_a_text_and_its_units_went_after_a_reread(db):
    first, first_units = _read(db, OLD)
    old_unit_ids = sorted(first_units.values())
    second, second_units = _read(db, OLD)

    moved = db.id_remap_for("act_texts", first)
    assert (moved["new_id"], moved["method"]) == (second, "ten_sam_klucz")
    assert sorted(db.id_remap_for("units", old)["new_id"] for old in old_unit_ids) \
        == sorted(second_units.values())
    assert db.id_remap_for("units", old_unit_ids[0])["method"] == "ta_sama_sciezka"


def test_the_map_follows_a_text_through_several_readings_in_one_step(db):
    first, _ = _read(db, OLD)
    _read(db, OLD)
    third, _ = _read(db, OLD)

    assert db.id_remap_for("act_texts", first)["new_id"] == third
    rows = db.conn.execute(
        "SELECT count(*) FROM id_remap WHERE table_name = 'act_texts'").fetchone()[0]
    assert rows == 2          # not one row more per reading: the chain is shortened


def test_a_first_reading_writes_no_map(db):
    _read(db, OLD)

    assert db.conn.execute("SELECT count(*) FROM id_remap").fetchone()[0] == 0


def test_a_provision_node_gets_an_address_from_where_it_first_stood(db):
    text_id, ids = _read(db, OLD)
    units = db.conn.execute(
        "SELECT id, path FROM units WHERE text_id = %s ORDER BY seq", (text_id,)).fetchall()
    nodes = db.mint_nodes(db.act_id, len(units))
    db.set_node_ids({unit["id"]: node for unit, node in zip(units, nodes)})

    got = db.conn.execute("SELECT uid FROM act_nodes WHERE id = %s", (nodes[0],)).fetchone()[0]
    expected = uuid.UUID(hashlib.md5(
        f"DU/1992/86|{_key(db, text_id)}|{units[0]['path']}".encode()).hexdigest())
    assert got == str(expected)


def test_a_node_keeps_its_address_when_the_text_is_read_again(db):
    text_id, _ = _read(db, OLD)
    unit = db.conn.execute("SELECT id FROM units WHERE text_id = %s ORDER BY seq", (text_id,)).fetchone()
    (node,) = db.mint_nodes(db.act_id, 1)
    db.set_node_ids({unit["id"]: node})
    before = db.conn.execute("SELECT uid FROM act_nodes WHERE id = %s", (node,)).fetchone()[0]

    second, _ = _read(db, OLD)
    again = db.conn.execute("SELECT id FROM units WHERE text_id = %s ORDER BY seq", (second,)).fetchone()
    db.set_node_ids({again["id"]: node})

    assert db.conn.execute("SELECT uid FROM act_nodes WHERE id = %s", (node,)).fetchone()[0] == before


def test_any_change_to_a_text_raises_its_version(db):
    text_id, _ = _read(db, OLD)
    low = db.conn.execute("SELECT row_version FROM act_texts WHERE id = %s", (text_id,)).fetchone()[0]
    db.conn.execute("UPDATE act_texts SET page_count = 9 WHERE id = %s", (text_id,))
    row = db.conn.execute(
        "SELECT row_version, changed_at FROM act_texts WHERE id = %s", (text_id,)).fetchone()

    assert row["row_version"] > low and row["changed_at"]


def test_any_change_to_an_act_raises_its_version(db):
    low = db.conn.execute("SELECT row_version FROM acts WHERE id = %s", (db.act_id,)).fetchone()[0]
    db.conn.execute("UPDATE acts SET title = 'Inny tytuł' WHERE id = %s", (db.act_id,))

    assert db.conn.execute(
        "SELECT row_version FROM acts WHERE id = %s", (db.act_id,)).fetchone()[0] > low


def test_a_text_that_disappears_leaves_a_tombstone_and_a_replaced_one_does_not(db):
    _read(db, OLD, file_name="stay.pdf")
    _read(db, OLD, file_name="stay.pdf")                       # replaced under the same key
    gone, _ = _read(db, OLD, file_name="gone.pdf")
    key = _key(db, gone)
    db.conn.execute("DELETE FROM act_texts WHERE id = %s", (gone,))

    tombs = db.conn.execute(
        "SELECT key, act_eli FROM deleted_rows WHERE table_name = 'act_texts'").fetchall()
    assert [(t["key"], t["act_eli"]) for t in tombs] == [(key, "DU/1992/86")]


def test_a_text_that_comes_back_under_its_key_takes_the_tombstone_away(db):
    gone, _ = _read(db, OLD, file_name="back.pdf")
    db.conn.execute("DELETE FROM act_texts WHERE id = %s", (gone,))
    assert db.conn.execute("SELECT count(*) FROM deleted_rows").fetchone()[0] == 1
    _read(db, OLD, file_name="back.pdf")

    assert db.conn.execute("SELECT count(*) FROM deleted_rows").fetchone()[0] == 0


def test_a_deleted_act_is_a_tombstone_under_its_address(db):
    db.conn.execute("DELETE FROM acts WHERE id = %s", (db.act_id,))

    row = db.conn.execute(
        "SELECT key FROM deleted_rows WHERE table_name = 'acts'").fetchone()
    assert row["key"] == "DU/1992/86"
