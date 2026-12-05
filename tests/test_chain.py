"""Keeping the identity chain in step with the dated versions.

`assign_nodes` reconciles a version against whatever its predecessor was *at
import time*.  These tests provoke the case where that predecessor stops being
true - an older announcement arriving after a newer one, or a version being
re-imported - and check that it is both caught (`verify`'s `chain` check) and
repaired (`reidentify`).
"""

import pytest

from conftest import build, line
from polish_law_toolkit.db import Database
from polish_law_toolkit.verify import verify_identity
from polish_law_toolkit.identity.assign import assign_nodes
from polish_law_toolkit.identity.chain import expected_predecessor, reidentify, stale_versions
from helpers.acts import META


def _version(db, act_id, file_name, lines, valid_from):
    text_id = db.replace_text(
        act_id, text_type="U", text_type_label=f"t.j. {valid_from}",
        file_name=file_name, source_url="", source_format="pdf",
        sha256=file_name * 4, byte_size=1, page_count=1, basis_note=None,
        stats={}, warnings=[], make_primary=False,
    )
    db.insert_units(act_id, text_id, build(lines))
    db.place_version(text_id, kind="official", valid_from=valid_from)
    return text_id


LINES_2010 = [line(97, "Art. 1. Ustawa reguluje opodatkowanie dochodów osób prawnych.")]
LINES_2015 = [line(97, "Art. 1. Ustawa reguluje opodatkowanie dochodów osób prawnych i fizycznych.")]
LINES_2020 = [line(97, "Art. 1. Ustawa reguluje opodatkowanie dochodów, zysków i strat.")]


@pytest.fixture
def db(tmp_path):
    with Database(tmp_path / "acts.sqlite3") as database:
        yield database


def test_an_older_announcement_arriving_later_leaves_the_newer_one_stale(db):
    act_id = db.upsert_act(META)
    # 2020 is imported first - as if it were the only announcement known at
    # the time - so it is reconciled against nothing.
    text_2020 = _version(db, act_id, "2020.pdf", LINES_2020, "2020-01-01")
    assign_nodes(db, act_id, text_2020, db.get_units(text_2020))
    db.conn.commit()

    assert db.get_text(text_2020)["identified_against"] is None

    # 2010 turns up afterwards.  It is chronologically first, so it still has
    # nothing before it - importing it does not touch 2020 at all.
    text_2010 = _version(db, act_id, "2010.pdf", LINES_2010, "2010-01-01")
    assign_nodes(db, act_id, text_2010, db.get_units(text_2010))
    db.conn.commit()

    # But 2020's true predecessor is now 2010, not nothing.
    assert expected_predecessor(db, act_id, text_2020) == text_2010
    stale = stale_versions(db, act_id)
    assert [row["id"] for row, _expected in stale] == [text_2020]


def test_reidentify_repairs_the_chain_and_carries_the_wording_forward(db):
    act_id = db.upsert_act(META)
    text_2020 = _version(db, act_id, "2020.pdf", LINES_2020, "2020-01-01")
    assign_nodes(db, act_id, text_2020, db.get_units(text_2020))
    text_2010 = _version(db, act_id, "2010.pdf", LINES_2010, "2010-01-01")
    assign_nodes(db, act_id, text_2010, db.get_units(text_2010))
    db.conn.commit()
    original_node = db.get_units(text_2020)[0]["node_id"]

    results = reidentify(db, act_id)
    db.conn.commit()

    assert len(results) == 1
    assert not stale_versions(db, act_id)
    assert db.get_text(text_2020)["identified_against"] == text_2010

    # The node changed - it had to, since it was minted against nothing and
    # should have inherited from 2010 - and the reconciliation that produced
    # it is recorded, not merely applied silently.
    repaired_node = db.get_units(text_2020)[0]["node_id"]
    assert repaired_node != original_node
    links = db.get_version_links(text_2020)
    assert links and links[0]["earlier_citation"] == "art. 1"


def test_reidentify_propagates_through_a_three_version_chain(db):
    act_id = db.upsert_act(META)
    # Imported out of order: 2020 first (against nothing), then 2010 (against
    # nothing, correctly - it is first), then 2015 (against 2020, which was
    # all that existed at the time - wrong, it should be reconciled against
    # 2010 and precede 2020).
    text_2020 = _version(db, act_id, "2020.pdf", LINES_2020, "2020-01-01")
    assign_nodes(db, act_id, text_2020, db.get_units(text_2020))
    text_2010 = _version(db, act_id, "2010.pdf", LINES_2010, "2010-01-01")
    assign_nodes(db, act_id, text_2010, db.get_units(text_2010))
    text_2015 = _version(db, act_id, "2015.pdf", LINES_2015, "2015-01-01")
    assign_nodes(db, act_id, text_2015, db.get_units(text_2015),
                 db.get_units(text_2020), text_2020)
    db.conn.commit()

    assert {row["id"] for row, _e in stale_versions(db, act_id)} == {text_2015, text_2020}

    reidentify(db, act_id)
    db.conn.commit()

    assert not stale_versions(db, act_id)
    assert db.get_text(text_2015)["identified_against"] == text_2010
    assert db.get_text(text_2020)["identified_against"] == text_2015


def test_the_chain_check_fails_while_stale_and_passes_once_repaired(db):
    act_id = db.upsert_act(META)
    text_2020 = _version(db, act_id, "2020.pdf", LINES_2020, "2020-01-01")
    assign_nodes(db, act_id, text_2020, db.get_units(text_2020))
    text_2010 = _version(db, act_id, "2010.pdf", LINES_2010, "2010-01-01")
    assign_nodes(db, act_id, text_2010, db.get_units(text_2010))
    db.conn.commit()

    checks = verify_identity(db, act_id, text_2020)
    chain = next(c for c in checks if c.name == "chain")
    assert not chain.passed
    assert chain.applicable
    # Pointed at the button that repairs it, not at a terminal command.
    assert "Stan i działania" in chain.detail
    assert "polish_law_toolkit" not in chain.detail

    reidentify(db, act_id)
    db.conn.commit()

    checks = verify_identity(db, act_id, text_2020)
    chain = next(c for c in checks if c.name == "chain")
    assert chain.passed


def test_a_repeat_import_of_a_middle_version_is_detected(db):
    act_id = db.upsert_act(META)
    text_2010 = _version(db, act_id, "2010.pdf", LINES_2010, "2010-01-01")
    assign_nodes(db, act_id, text_2010, db.get_units(text_2010))
    text_2015 = _version(db, act_id, "2015.pdf", LINES_2015, "2015-01-01")
    assign_nodes(db, act_id, text_2015, db.get_units(text_2015),
                 db.get_units(text_2010), text_2010)
    text_2020 = _version(db, act_id, "2020.pdf", LINES_2020, "2020-01-01")
    assign_nodes(db, act_id, text_2020, db.get_units(text_2020),
                 db.get_units(text_2015), text_2015)
    db.conn.commit()
    assert not stale_versions(db, act_id)

    # 2015 is re-imported (same file_name - `replace_text` drops the old row
    # and inserts a fresh one), without anything re-reconciling 2020 against
    # it.  2020's `identified_against` pointed at the old row, which is now
    # gone - the foreign key clears it, which by itself already disagrees
    # with 2020's real, current predecessor.
    text_2015_new = _version(db, act_id, "2015.pdf", LINES_2015, "2015-01-01")
    assign_nodes(db, act_id, text_2015_new, db.get_units(text_2015_new),
                 db.get_units(text_2010), text_2010)
    db.conn.commit()

    assert text_2015_new != text_2015
    stale = {row["id"] for row, _e in stale_versions(db, act_id)}
    assert text_2020 in stale


def _unplaced(db, act_id, file_name, text_type, lines):
    """A rendition on file but placed on no date: `kind` unset."""
    text_id = db.replace_text(
        act_id, text_type=text_type, text_type_label=text_type,
        file_name=file_name, source_url="", source_format="pdf",
        sha256=file_name * 4, byte_size=1, page_count=1, basis_note=None,
        stats={}, warnings=[], make_primary=False,
    )
    db.insert_units(act_id, text_id, build(lines))
    return text_id


def test_a_parked_rendition_is_not_taken_for_the_tekst_ujednolicony(db):
    """`import_original` reads a `T` and parks it with `kind` unset when a
    cleaner rendition wins.  That is exactly the shape the tekst ujednolicony
    has - except for the type - and taking the parked one for it
    re-reconciled it against the newest dated version on every pass."""
    act_id = db.upsert_act(META)
    text_2010 = _version(db, act_id, "2010.pdf", LINES_2010, "2010-01-01")
    assign_nodes(db, act_id, text_2010, db.get_units(text_2010))
    parked = _unplaced(db, act_id, "parked-T.pdf", "T", LINES_2015)
    unified = _unplaced(db, act_id, "current-U.pdf", "U", LINES_2020)
    db.conn.commit()

    stale = [row["id"] for row, _expected in stale_versions(db, act_id)]
    assert unified in stale
    assert parked not in stale


def test_redoing_every_pairing_also_repairs_the_ones_that_are_not_stale(db):
    """`every=True` is "match again", not "repair": a chain whose pointers are
    all sound still gets every version re-paired, because the rule that made
    the pairing may have changed since.  Without it the identity stage could
    never be brought current."""
    act_id = db.upsert_act(META)
    text_2010 = _version(db, act_id, "2010.pdf", LINES_2010, "2010-01-01")
    assign_nodes(db, act_id, text_2010, db.get_units(text_2010))
    text_2015 = _version(db, act_id, "2015.pdf", LINES_2015, "2015-01-01")
    assign_nodes(db, act_id, text_2015, db.get_units(text_2015),
                 db.get_units(text_2010), text_2010)
    db.conn.commit()
    assert not stale_versions(db, act_id)
    assert reidentify(db, act_id) == [], "nothing stale, nothing to repair"

    seen = []
    results = reidentify(db, act_id, every=True,
                         on_each=lambda row, _assignment: seen.append(row["id"]))
    db.conn.commit()
    assert seen == [text_2010, text_2015]
    assert len(results) == 2
    assert results[1].inherited == 1, "re-paired against its predecessor"
    assert db.get_text(text_2015)["identified_against"] == text_2010


def test_repairing_a_version_also_re_pairs_the_one_identified_against_it(db):
    act_id = db.upsert_act(META)
    # 2015 is imported before 2010 is known, so it is identified against
    # nothing; 2020 is then reconciled against 2015 - correctly, as far as
    # its pointer goes.
    text_2015 = _version(db, act_id, "2015.pdf", LINES_2015, "2015-01-01")
    assign_nodes(db, act_id, text_2015, db.get_units(text_2015))
    text_2020 = _version(db, act_id, "2020.pdf", LINES_2020, "2020-01-01")
    assign_nodes(db, act_id, text_2020, db.get_units(text_2020),
                 db.get_units(text_2015), text_2015)
    text_2010 = _version(db, act_id, "2010.pdf", LINES_2010, "2010-01-01")
    assign_nodes(db, act_id, text_2010, db.get_units(text_2010))
    db.conn.commit()
    assert {row["id"] for row, _e in stale_versions(db, act_id)} == {text_2015}

    repaired = reidentify(db, act_id)
    db.conn.commit()

    # 2015 got new node ids from 2010, so what 2020 inherited from it is out
    # of date: 2020 has to be re-paired in the same pass.
    nodes = lambda t: [u["node_id"] for u in db.get_units(t)]
    assert len(repaired) == 2
    assert nodes(text_2010) == nodes(text_2015) == nodes(text_2020)


def test_a_predecessor_without_units_is_recorded_as_the_one_identified_against(db):
    act_id = db.upsert_act(META)
    empty = _version(db, act_id, "2010.pdf", [], "2010-01-01")
    assign_nodes(db, act_id, empty, db.get_units(empty))
    later = _version(db, act_id, "2015.pdf", LINES_2015, "2015-01-01")
    assign_nodes(db, act_id, later, db.get_units(later), db.get_units(empty), empty)
    db.conn.commit()

    assert db.get_text(later)["identified_against"] == empty
    assert not stale_versions(db, act_id)
