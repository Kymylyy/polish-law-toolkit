"""A superseded tekst ujednolicony is kept, and nothing that asks what the act's
text *is* may see it.

The archive lives in `act_texts` (it has to: units, checks and differences hang
off a text id), so every query over that table is a place the old publication
could leak into a count or a list.  These tests compare an act with an archived
version against the same act without one - the audit of those queries stays
honest only while this does.
"""

import pytest

from helpers.acts import META, TREE_LINES, store
from conftest import build
from polish_law_toolkit.db import Database
from polish_law_toolkit.identity.dated import UNIFIED_ARCHIVE_KIND


@pytest.fixture
def db(tmp_path):
    with Database(tmp_path / "acts.sqlite3") as database:
        yield database


def _publish(db, act_id, sha, lines=TREE_LINES):
    """What `import_act` does when the source serves a PDF: replace and fill."""
    text_id = db.replace_text(
        act_id, text_type="U", text_type_label="tekst ujednolicony",
        file_name="D19920086Lj.pdf", source_url="https://example/x.pdf",
        source_format="pdf", sha256=sha, byte_size=10, page_count=4,
        basis_note=None, stats={}, warnings=[])
    db.insert_units(act_id, text_id, build(lines))
    db.conn.commit()
    return text_id


def test_two_unified_rows_with_one_file_name_can_coexist_once_one_is_archived(db):
    act_id, first, _ = store(db)
    second = _publish(db, act_id, "def456")

    kinds = {r["id"]: r["kind"] for r in db.conn.execute(
        "SELECT id, kind FROM act_texts WHERE act_id = %s", (act_id,))}
    assert kinds == {first: UNIFIED_ARCHIVE_KIND, second: None}
    assert db.conn.execute(
        "SELECT is_primary FROM act_texts WHERE id = %s", (first,)).fetchone()[0] == 0
    # The old reading is kept whole, not just its row.
    assert db.conn.execute(
        "SELECT COUNT(*) FROM units WHERE text_id = %s", (first,)).fetchone()[0] > 0


def test_a_reread_of_the_same_pdf_rebuilds_in_place_and_archives_nothing(db):
    act_id, first, _ = store(db)
    _publish(db, act_id, "abc123")

    rows = db.conn.execute(
        "SELECT kind FROM act_texts WHERE act_id = %s", (act_id,)).fetchall()
    assert [r["kind"] for r in rows] == [None]


def test_a_third_publication_archives_the_second_beside_the_first(db):
    act_id, first, _ = store(db)
    second = _publish(db, act_id, "def456")
    third = _publish(db, act_id, "789aaa")

    archived = {r["id"] for r in db.conn.execute(
        "SELECT id FROM act_texts WHERE act_id = %s AND kind = %s",
        (act_id, UNIFIED_ARCHIVE_KIND))}
    assert archived == {first, second}
    assert db.unified_text(act_id)["id"] == third


def test_the_archive_is_invisible_to_the_readers_of_the_current_text(db):
    plain_id, _, _ = store(db, META)
    plain = {
        "texts": [r["id"] for r in db.get_texts(plain_id)],
        "summary": dict(db.act_summary(plain_id)),
        "inventory": [dict(r) for r in db.list_unified_texts()],
        "hits": [r["id"] for r in db.search("Ustawa reguluje")],
    }

    act_id, first, _ = store(db, {**META, "ELI": "DU/1992/87", "pos": 87,
                                  "address": "WDU19920210087",
                                  "displayAddress": "Dz.U. 1992 nr 21 poz. 87"})
    current = _publish(db, act_id, "def456")

    assert [r["id"] for r in db.get_texts(act_id)] == [current]
    assert db.unified_text(act_id)["id"] == current

    summary = dict(db.act_summary(act_id))
    base = plain["summary"]
    for key in ("unified_units", "versions_incomplete", "checks_total",
                "checks_failed", "diffs_pending", "texts_republished",
                "republished_unified", "version_count"):
        assert summary[key] == base[key], key
    assert summary["unified_text_id"] == current

    [row] = [dict(r) for r in db.list_unified_texts() if r["act_id"] == act_id]
    assert row["text_id"] == current

    hits = db.search("Ustawa reguluje", act_id=act_id)
    assert hits
    assert all(r["text_id"] == current for r in hits)
    assert first not in {r["text_id"] for r in
                         db.search("Ustawa reguluje", act_id=act_id, every_version=True)}
