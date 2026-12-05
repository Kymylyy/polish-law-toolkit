"""Favorites: an act somebody wants kept current goes first, everywhere it can."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.modules.unified import jobs
from polish_law_toolkit.web.app import create_app
from helpers.acts import META, store

OTHER = dict(META, ELI="DU/2000/1", year=2000, pos=1,
             displayAddress="Dz.U. 2000 nr 1 poz. 1",
             title="Ustawa o czymś innym", references={})


@pytest.fixture
def settings(tmp_path):
    made = Settings(root=tmp_path)
    made.ensure_dirs()
    return made


@pytest.fixture
def client(settings):
    return TestClient(create_app(settings))


def test_marking_an_act_twice_keeps_one_row_and_the_first_source(settings):
    with Database(settings.database_url) as db:
        assert db.add_unified_favorite("DU/1992/86", "seed") is True
        assert db.add_unified_favorite("DU/1992/86", "reczne") is False
        db.conn.commit()
        rows = db.unified_favorites()
    assert [(r["eli"], r["source"]) for r in rows] == [("DU/1992/86", "seed")]


def test_an_act_that_is_not_in_the_database_yet_can_be_a_favorite(settings):
    with Database(settings.database_url) as db:
        db.add_unified_favorite("DU/1997/483")
        db.conn.commit()
        assert db.is_unified_favorite("DU/1997/483")
        assert db.get_act("DU/1997/483") is None


def test_taking_back_one_source_leaves_the_favorites_somebody_chose(settings):
    with Database(settings.database_url) as db:
        db.add_unified_favorite("DU/1992/86", "seed")
        db.add_unified_favorite("DU/2000/1", "reczne")
        removed = db.remove_unified_favorites_from("seed")
        db.conn.commit()
        assert removed == 1
        assert db.unified_favorite_set() == {"DU/2000/1"}


def test_favorites_stand_first_in_the_inventory_whatever_their_year(settings):
    with Database(settings.database_url) as db:
        db.upsert_act(OTHER)
        store(db, META)
        db.add_unified_favorite("DU/1992/86")
        db.conn.commit()
        order = [r["eli"] for r in db.list_unified_texts()]
        only = [r["eli"] for r in db.list_unified_texts(favorites_only=True)]
    assert order == ["DU/1992/86", "DU/2000/1"]
    assert only == ["DU/1992/86"]


def test_a_sweep_visits_the_favorites_before_the_rest(settings):
    with Database(settings.database_url) as db:
        db.upsert_act(OTHER)
        store(db, META)
        db.add_unified_favorite("DU/1992/86")
        db.conn.commit()
        visited = [act["eli"] for act in jobs._acts(db, [])]
    assert visited == ["DU/1992/86", "DU/2000/1"]


def test_marking_every_held_act_skips_the_acts_without_a_text(settings):
    with Database(settings.database_url) as db:
        db.upsert_act(OTHER)
        store(db, META)
        added = db.favorite_all_held_unified("seed")
        again = db.favorite_all_held_unified("seed")
        db.conn.commit()
        assert db.unified_favorite_set() == {"DU/1992/86"}
    assert (added, again) == (1, 0)


def test_the_star_toggles_an_act_whatever_spelling_the_address_has(settings, client):
    with Database(settings.database_url) as db:
        store(db, META)
    for spelling in ("Dz.U. 1992 nr 21 poz. 86", "DU/1992/86"):
        client.post("/ujednolicone/ulubione", data={"eli": spelling}, follow_redirects=False)
        with Database(settings.database_url) as db:
            expected = {"DU/1992/86"} if spelling.startswith("Dz") else set()
            assert db.unified_favorite_set() == expected


def test_the_star_does_not_send_the_reader_to_another_site(client):
    response = client.post("/ujednolicone/ulubione",
                           data={"eli": "DU/1992/86", "wroc": "//example.com/x"},
                           follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/ujednolicone"


def test_the_list_shows_the_star_and_filters_to_favorites(settings, client):
    with Database(settings.database_url) as db:
        db.upsert_act(OTHER)
        store(db, META)
        db.add_unified_favorite("DU/1992/86")
        db.conn.commit()
    body = client.get("/ujednolicone").text
    assert "★" in body and "☆" in body
    filtered = client.get("/ujednolicone?ulubione=1").text
    assert "Ustawa o czymś innym" not in filtered
    assert "Ustawa o podatku dochodowym" in filtered



def test_the_address_column_header_switches_the_favorites_filter_and_keeps_the_search(settings, client):
    with Database(settings.database_url) as db:
        store(db, META)
        db.add_unified_favorite("DU/1992/86")
        db.conn.commit()
    plain = client.get("/ujednolicone?q=podatku").text
    assert 'name="ulubione"' in plain
    filtered = client.get("/ujednolicone?q=podatku&ulubione=1").text
    # The chip of the switched-on filter leads back to the list with the search kept.
    assert 'href="/ujednolicone?q=podatku"' in filtered and "Tylko ulubione" in filtered


REGULATION = dict(META, ELI="DU/2001/5", year=2001, pos=5,
                  displayAddress="Dz.U. 2001 nr 5 poz. 5",
                  title="Rozporządzenie Ministra Finansów w sprawie czegoś", references={})


def test_the_title_column_filters_statutes_and_regulations_and_keeps_the_other_filters(settings, client):
    with Database(settings.database_url) as db:
        db.upsert_act(OTHER)
        db.upsert_act(REGULATION)
        store(db, META)
        db.add_unified_favorite("DU/1992/86")
        db.conn.commit()
    plain = client.get("/ujednolicone?q=o").text
    assert 'name="rodzaj" value="rozporzadzenie"' in plain
    regulations = client.get("/ujednolicone?rodzaj=rozporzadzenie").text
    assert "Rozporządzenie Ministra Finansów" in regulations
    assert "Ustawa o czymś innym" not in regulations
    # The chosen kind is a chip that links back to the whole list.
    assert 'href="/ujednolicone"' in regulations
    assert "Ustawa o czymś innym" in client.get("/ujednolicone?rodzaj=ustawa").text
    # A value we do not offer shows the whole list.
    assert "Rozporządzenie Ministra Finansów" in client.get("/ujednolicone?rodzaj=bzdura").text
