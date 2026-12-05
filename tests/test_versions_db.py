"""Storing an act as several versions rather than one.

Three things the database used to do assumed one text per act, and each of them
would have gone quietly wrong rather than failing: search, the act list's
verification badge, and which version the act opens at.
"""

import pytest

from conftest import build, line
from polish_law_toolkit.db import Database
from polish_law_toolkit.verify import Check, Report

META = {
    "ELI": "DU/1992/86", "publisher": "DU", "year": 1992, "pos": 86, "volume": 21,
    "address": "WDU19920210086", "displayAddress": "Dz.U. 1992 nr 21 poz. 86",
    "title": "Ustawa o podatku dochodowym od osób prawnych", "type": "Ustawa",
    "status": "akt posiada tekst jednolity", "inForce": "IN_FORCE",
}

LINES = [
    line(97, "Art. 1. Ustawa reguluje opodatkowanie dochodów osób prawnych."),
    line(97, "Art. 2. Zwalnia się od podatku dochody z gospodarki leśnej."),
]


@pytest.fixture
def db(tmp_path):
    with Database(tmp_path / "acts.sqlite3") as database:
        yield database


def add_version(db, act_id, *, name, valid_from, lines=LINES, kind="official"):
    text_id = db.replace_text(
        act_id, text_type="T", text_type_label=f"t.j. {valid_from}",
        file_name=name, source_url=f"https://example/{name}",
        source_format="pdf", sha256=name, byte_size=10, page_count=90,
        basis_note=None, stats={}, warnings=[], make_primary=False,
    )
    db.insert_units(act_id, text_id, build(lines))
    db.place_version(text_id, kind=kind, valid_from=valid_from)
    return text_id


def _report(*, passed: bool) -> Report:
    return Report(checks=[Check(name="coverage", label="pokrycie", passed=passed,
                                detail="" if passed else "brakuje przepisów")])


def test_a_checks_full_item_list_round_trips_through_storage(db, act):
    """`detail` only samples a failing check's findings; `items` carries the
    rest, so it must survive a save and reload just as faithfully."""
    import json

    act_id, texts = act
    report = Report(checks=[Check(
        name="article_order", label="Numeracja artykułów", passed=False,
        detail="1 spadek numeracji, np. Art. 5 → Art. 4",
        items=["Art. 5 → Art. 4"],
    )])
    db.replace_checks(act_id, texts[0], report)
    db.conn.commit()
    [stored] = db.get_checks(texts[0])
    assert json.loads(stored["items"]) == ["Art. 5 → Art. 4"]


@pytest.fixture
def act(db):
    act_id = db.upsert_act(META)
    first = add_version(db, act_id, name="a.pdf", valid_from="1993-01-01")
    second = add_version(db, act_id, name="b.pdf", valid_from="2011-03-15")
    third = add_version(db, act_id, name="c.pdf", valid_from="2019-07-01")
    db.conn.commit()
    return act_id, [first, second, third]


# ------------------------------------------------------- many versions at all


def test_importing_one_version_does_not_wipe_another(db, act):
    act_id, texts = act
    assert len(db.get_texts(act_id)) == 3
    for text_id in texts:
        assert db.get_units(text_id), "a version lost its units"


def test_each_version_keeps_its_own_units(db, act):
    act_id, texts = act
    assert len({tuple(u["id"] for u in db.get_units(t)) for t in texts}) == 3


# --------------------------------------------------- search across versions


def test_search_returns_a_provision_once_not_once_per_version(db, act):
    """Three versions hold three copies of an unchanged provision."""
    act_id, texts = act
    db.mark_in_force(act_id, today="2026-08-29")
    db.conn.commit()
    hits = db.search("gospodarki", act_id=act_id)
    assert len(hits) == 1
    assert hits[0]["text_id"] == texts[-1], "the version in force should answer"


def test_search_can_be_pointed_at_one_version(db, act):
    act_id, texts = act
    hits = db.search("gospodarki", act_id=act_id, text_id=texts[0])
    assert [h["text_id"] for h in hits] == [texts[0]]


def test_search_across_every_version_is_available_when_asked_for(db, act):
    act_id, texts = act
    hits = db.search("gospodarki", act_id=act_id, every_version=True)
    assert sorted(h["text_id"] for h in hits) == sorted(texts)


# ------------------------------------------------------- which one opens first


def test_the_act_opens_at_the_version_in_force_today(db, act):
    act_id, texts = act
    assert db.mark_in_force(act_id, today="2026-08-29") == texts[-1]
    assert db.primary_text(act_id)["id"] == texts[-1]


def test_importing_the_oldest_text_last_still_opens_at_the_current_one(db, act):
    """`is_primary` used to mean "the last one imported", which is not a fact."""
    act_id, texts = act
    add_version(db, act_id, name="z.pdf", valid_from="1994-01-01")
    db.conn.commit()
    db.mark_in_force(act_id, today="2026-08-29")
    assert db.primary_text(act_id)["id"] == texts[-1]


def test_a_future_version_does_not_become_the_one_in_force(db, act):
    act_id, texts = act
    add_version(db, act_id, name="f.pdf", valid_from="2028-01-01")
    db.conn.commit()
    assert db.mark_in_force(act_id, today="2026-08-29") == texts[-1]


def test_an_act_with_no_dated_version_has_nothing_to_open_at(db):
    act_id = db.upsert_act(META)
    db.conn.commit()
    assert db.mark_in_force(act_id, today="2026-08-29") is None


# --------------------------------------------------- the badge on the act list


def test_a_broken_version_is_reported_even_when_the_current_one_is_clean(db, act):
    """Fourteen clean texts and one broken one is a broken act."""
    act_id, texts = act
    db.mark_in_force(act_id, today="2026-08-29")
    db.replace_checks(act_id, texts[-1], _report(passed=True))
    db.replace_checks(act_id, texts[0], _report(passed=False))
    db.conn.commit()
    listed = {row["eli"]: row for row in db.list_acts()}["DU/1992/86"]
    assert listed["checks_total"] == 2
    assert listed["checks_failed"] == 1


def test_the_list_counts_the_versions_it_holds(db, act):
    act_id, _ = act
    db.mark_in_force(act_id, today="2026-08-29")
    db.conn.commit()
    listed = {row["eli"]: row for row in db.list_acts()}["DU/1992/86"]
    assert listed["version_count"] == 3
    assert listed["in_force_from"] == "2019-07-01"


def test_an_unverified_act_never_reads_as_a_pass(db, act):
    listed = {row["eli"]: row for row in db.list_acts()}["DU/1992/86"]
    assert listed["checks_total"] == 0


def test_a_version_that_could_not_be_built_is_counted_as_such(db, act):
    act_id, texts = act
    db.place_version(texts[1], kind="derived", valid_from="2011-03-15",
                     incomplete=True, incomplete_note="Nie odczytano ustawy zmieniającej.")
    db.conn.commit()
    listed = {row["eli"]: row for row in db.list_acts()}["DU/1992/86"]
    assert listed["versions_incomplete"] == 1


# -------------------------------------------------------------- node identity


def test_nodes_are_minted_per_act_and_are_distinct(db, act):
    act_id, _ = act
    ids = db.mint_nodes(act_id, 5)
    assert len(set(ids)) == 5
    assert len(set(db.mint_nodes(act_id, 5)) & set(ids)) == 0


def test_a_provision_is_found_by_its_node_in_any_version(db, act):
    act_id, texts = act
    node = db.mint_nodes(act_id, 1)[0]
    first = db.get_units(texts[0])[0]
    last = db.get_units(texts[-1])[0]
    db.set_node_ids({first["id"]: node, last["id"]: node})
    db.conn.commit()
    assert db.unit_by_node(texts[0], node)["id"] == first["id"]
    assert db.unit_by_node(texts[-1], node)["id"] == last["id"]
