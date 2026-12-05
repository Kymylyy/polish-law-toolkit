"""Reviewing what the identity matcher proposed, and recording what a person
decided about it.

Mirrors `tests/test_web_zmiana.py`'s concerns for nowelizacja: a pairing the
matcher was not confident of must be stored, not merely counted; a verdict on
it must survive a re-import; and a verdict that overrides the matcher's own
reading must actually change the node a provision ends up with.
"""

import pytest

from conftest import build, line
from polish_law_toolkit.db import Database
from polish_law_toolkit.identity.assign import assign_nodes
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


@pytest.fixture
def db(tmp_path):
    with Database(tmp_path / "acts.sqlite3") as database:
        yield database


#: Same path (art. 7), completely unrelated wording - the pattern
#: `test_identity.py::test_a_replaced_provision_at_the_same_path_is_not_forced_to_match`
#: shows scores at exactly the "same place, no shared words" floor: 0.25,
#: below `CONFIDENT` (0.60) and so a pairing a person has to confirm.
EARLIER_LINES = [line(97, "Art. 7. Zwalnia się od podatku dochody z gospodarki leśnej.")]
LATER_LINES = [line(97, "Art. 7. Minister właściwy do spraw finansów określi wzór.")]


@pytest.fixture
def doubtful(db):
    """A version whose one pairing is doubtful, and the version it followed."""
    act_id = db.upsert_act(META)
    text_a = _version(db, act_id, "a.pdf", EARLIER_LINES, "2010-01-01")
    assign_nodes(db, act_id, text_a, db.get_units(text_a))
    text_b = _version(db, act_id, "b.pdf", LATER_LINES, "2020-01-01")
    assign_nodes(db, act_id, text_b, db.get_units(text_b), db.get_units(text_a), text_a)
    db.conn.commit()
    return act_id, text_a, text_b


def test_a_doubtful_pairing_is_stored_and_not_merely_counted(doubtful, db):
    act_id, text_a, text_b = doubtful
    links = db.get_version_links(text_b)
    assert len(links) == 1
    pairing = links[0]
    assert pairing["how"] == "kept"
    assert not pairing["confident"]
    assert pairing["verdict"] is None
    assert "gospodarki" in pairing["earlier_text"]
    assert "Minister" in pairing["later_text"]
    assert pairing["earlier_citation"] and pairing["later_citation"]


def test_the_provision_is_marked_in_the_reading_view(doubtful, db):
    act_id, text_a, text_b = doubtful
    later_unit = db.get_units(text_b)[0]
    unconfirmed = db.units_with_unconfirmed_identity(text_b)
    assert unconfirmed == {later_unit["id"]: 1}


def test_a_confirmed_pairing_survives_a_reimport(doubtful, db):
    act_id, text_a, text_b = doubtful
    fingerprint = db.get_version_links(text_b)[0]["fingerprint"]
    db.resolve_link(act_id, fingerprint, "confirmed")
    db.conn.commit()

    # A re-import replaces `text_b` outright (same file_name), then
    # reconciles it against `text_a` again - exactly as `graph.py`'s
    # `persist` stage would.
    text_b2 = _version(db, act_id, "b.pdf", LATER_LINES, "2020-01-01")
    assign_nodes(db, act_id, text_b2, db.get_units(text_b2), db.get_units(text_a), text_a)
    db.conn.commit()

    links = db.get_version_links(text_b2)
    assert links[0]["verdict"] == "confirmed"
    assert links[0]["fingerprint"] == fingerprint
    assert not db.units_with_unconfirmed_identity(text_b2)


def test_a_pairing_whose_wording_changed_comes_back_unconfirmed(doubtful, db):
    act_id, text_a, text_b = doubtful
    fingerprint = db.get_version_links(text_b)[0]["fingerprint"]
    db.resolve_link(act_id, fingerprint, "confirmed")
    db.conn.commit()

    # A re-import where the PDF now reads differently at the same path - the
    # evidence the verdict was given no longer exists.
    changed_lines = [line(97, "Art. 7. Zupełnie inna, trzecia treść przepisu.")]
    text_b2 = _version(db, act_id, "b.pdf", changed_lines, "2020-01-01")
    assign_nodes(db, act_id, text_b2, db.get_units(text_b2), db.get_units(text_a), text_a)
    db.conn.commit()

    links = db.get_version_links(text_b2)
    assert links[0]["fingerprint"] != fingerprint
    assert links[0]["verdict"] is None
    assert db.units_with_unconfirmed_identity(text_b2)


def test_a_corrected_verdict_changes_the_node_actually_written(db):
    """A person can name a different provision than the one the matcher picked."""
    act_id = db.upsert_act(META)
    earlier_lines = [
        line(97, "Art. 1. Zwalnia się od podatku dochody z gospodarki leśnej."),
        line(97, "Art. 2. Minister właściwy do spraw finansów określi wzór."),
    ]
    text_a = _version(db, act_id, "a.pdf", earlier_lines, "2010-01-01")
    assign_nodes(db, act_id, text_a, db.get_units(text_a))
    earlier = {u["citation"]: u for u in db.get_units(text_a)}
    node_art1 = earlier["art. 1"]["node_id"]
    node_art2 = earlier["art. 2"]["node_id"]

    # Later has only one article, at art. 1's path, worded like neither -
    # matched to art. 1 on position alone (doubtful).
    later_lines = [line(97, "Art. 1. Zupełnie inna, trzecia treść przepisu.")]
    text_b = _version(db, act_id, "b.pdf", later_lines, "2020-01-01")
    assign_nodes(db, act_id, text_b, db.get_units(text_b), db.get_units(text_a), text_a)
    db.conn.commit()
    later_unit = db.get_units(text_b)[0]
    assert later_unit["node_id"] == node_art1        # the matcher's own reading

    fingerprint = db.get_version_links(text_b)[0]["fingerprint"]
    db.resolve_link(act_id, fingerprint, "corrected", node_id=node_art2)
    db.conn.commit()
    assign_nodes(db, act_id, text_b, db.get_units(text_b), db.get_units(text_a), text_a)
    db.conn.commit()

    later_unit = db.get_units(text_b)[0]
    assert later_unit["node_id"] == node_art2
    links = db.get_version_links(text_b)
    assert links[0]["verdict"] == "corrected"
    assert links[0]["confident"]


def test_a_split_verdict_mints_a_fresh_node_and_leaves_the_earlier_one_gone(doubtful, db):
    act_id, text_a, text_b = doubtful
    earlier_node = db.get_units(text_a)[0]["node_id"]
    fingerprint = db.get_version_links(text_b)[0]["fingerprint"]

    db.resolve_link(act_id, fingerprint, "split")
    db.conn.commit()
    assign_nodes(db, act_id, text_b, db.get_units(text_b), db.get_units(text_a), text_a)
    db.conn.commit()

    later_unit = db.get_units(text_b)[0]
    assert later_unit["node_id"] != earlier_node
    # The earlier node has no representative in this version at all.
    assert earlier_node not in {u["node_id"] for u in db.get_units(text_b)}
    links = db.get_version_links(text_b)
    assert links[0]["how"] == "split"
    assert links[0]["verdict"] == "split"


def test_every_link_is_stored_additions_and_removals_included(db):
    act_id = db.upsert_act(META)
    earlier_lines = [
        line(97, "Art. 1. Ustawa reguluje opodatkowanie dochodów osób prawnych."),
        line(97, "Art. 2. Podatnikami są osoby prawne mające siedzibę w kraju."),
    ]
    text_a = _version(db, act_id, "a.pdf", earlier_lines, "2010-01-01")
    assign_nodes(db, act_id, text_a, db.get_units(text_a))

    later_lines = [
        line(97, "Art. 1. Ustawa reguluje opodatkowanie dochodów osób prawnych."),
        line(97, "Art. 3. Minister właściwy do spraw finansów określi "
                 "rozporządzeniem wzór formularza."),
    ]
    text_b = _version(db, act_id, "b.pdf", later_lines, "2020-01-01")
    assign_nodes(db, act_id, text_b, db.get_units(text_b), db.get_units(text_a), text_a)
    db.conn.commit()

    # `get_version_links` deliberately excludes one-sided `removed` rows -
    # there is no later provision to review - so storage completeness is
    # checked against the table directly, the way `replace_diffs` is trusted
    # to store every difference even though the review page filters them.
    all_rows = db.conn.execute(
        "SELECT * FROM version_links WHERE text_id = %s", (text_b,)
    ).fetchall()
    assert {r["how"] for r in all_rows} == {"kept", "removed", "added"}
    assert len(all_rows) == 3
    kept = next(r for r in all_rows if r["how"] == "kept")
    assert kept["confident"]

    # And the reviewable listing shows exactly the two pairings with a later
    # provision to confirm.
    reviewable = db.get_version_links(text_b)
    assert {l["how"] for l in reviewable} == {"kept", "added"}


def test_a_first_version_has_nothing_to_reconcile_against(db):
    act_id = db.upsert_act(META)
    text_a = _version(db, act_id, "a.pdf", EARLIER_LINES, "2010-01-01")
    assign_nodes(db, act_id, text_a, db.get_units(text_a))
    db.conn.commit()

    assert db.get_version_links(text_a) == []
    text = db.get_text(text_a)
    assert text["identified_against"] is None
    assert text["identified_at"] is not None


def _node_at(db, text_id, path):
    return db.get_unit_by_path(text_id, path)["node_id"]


def test_a_renumbered_provision_in_a_new_text_keeps_its_node(db):
    """A new `ust. 1` pushes the old two down to 2 and 3.  Each keeps the node
    it had under its old number; only the new one is minted."""
    act_id = db.upsert_act(META)
    text_a = _version(db, act_id, "a.pdf", [
        line(97, "Art. 5. 1. Podatnikami są osoby prawne mające siedzibę w kraju."),
        line(97, "2. Minister właściwy określi wzór zeznania rocznego."),
    ], "2010-01-01")
    assign_nodes(db, act_id, text_a, db.get_units(text_a))
    old_1, old_2 = (_node_at(db, text_a, "art_5/ust_1"),
                    _node_at(db, text_a, "art_5/ust_2"))

    text_b = _version(db, act_id, "b.pdf", [
        line(97, "Art. 5. 1. Ustawa stosuje się także do fundacji rodzinnych."),
        line(97, "2. Podatnikami są osoby prawne mające siedzibę w kraju."),
        line(97, "3. Minister właściwy określi wzór zeznania rocznego."),
    ], "2020-01-01")
    done = assign_nodes(db, act_id, text_b, db.get_units(text_b),
                        db.get_units(text_a), text_a)
    db.conn.commit()

    assert _node_at(db, text_b, "art_5/ust_2") == old_1
    assert _node_at(db, text_b, "art_5/ust_3") == old_2
    assert _node_at(db, text_b, "art_5/ust_1") not in (old_1, old_2)
    assert len(done.renumbered) == 2
    # The article kept its place and its node too; the two ustępy are the
    # renumbered ones, and one provision is new.
    assert done.inherited == 3 and done.minted == 1


def test_a_demoted_wording_records_where_it_came_from(db):
    """`dotychczasową treść oznacza się jako ust. 1`: the new ustęp is minted a
    node of its own, and that node says which provision handed it the words."""
    act_id = db.upsert_act(META)
    text_a = _version(db, act_id, "a.pdf", [
        line(97, "Art. 15. Podatnikami są osoby prawne mające siedzibę w kraju."),
    ], "2010-01-01")
    assign_nodes(db, act_id, text_a, db.get_units(text_a))
    article = _node_at(db, text_a, "art_15")

    text_b = _version(db, act_id, "b.pdf", [
        line(97, "Art. 15. 1. Podatnikami są osoby prawne mające siedzibę w kraju."),
        line(97, "2. Minister właściwy określi wzór zeznania rocznego."),
    ], "2020-01-01")
    done = assign_nodes(db, act_id, text_b, db.get_units(text_b),
                        db.get_units(text_a), text_a)
    db.conn.commit()

    demoted = _node_at(db, text_b, "art_15/ust_1")
    assert [l.how for l in done.demoted] == ["demoted"]
    assert demoted != article and _node_at(db, text_b, "art_15") == article
    provenance = db.node_provenance(demoted)
    assert provenance["derived_from"] == article
    assert "oznaczona jako" in provenance["note"]
    # An ordinary new provision has no such ancestry.
    assert db.node_provenance(_node_at(db, text_b, "art_15/ust_2"))["derived_from"] is None
