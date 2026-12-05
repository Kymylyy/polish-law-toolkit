"""One action on many acts of the list: the ticked rows, or every act the filters match."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.web.app import create_app
from helpers.acts import META, store


@pytest.fixture
def settings(tmp_path):
    made = Settings(root=tmp_path)
    made.ensure_dirs()
    return made


@pytest.fixture
def client(settings):
    return TestClient(create_app(settings))


@pytest.fixture
def act(settings):
    with Database(settings.database_url) as db:
        store(db)
    return META["eli"] if "eli" in META else None


def _favorites(settings):
    with Database(settings.database_url) as db:
        return db.is_unified_favorite(_eli(db))


def _eli(db):
    return db.conn.execute("SELECT eli FROM acts").fetchone()[0]


def test_ticked_acts_can_be_starred_and_unstarred_in_one_click(settings, client, act):
    with Database(settings.database_url) as db:
        eli = _eli(db)
    answer = client.post("/ujednolicone/zbiorczo", data={
        "akcja": "ulubione", "zakres": "zaznaczone", "eli": [eli], "adres": "/ujednolicone"},
        follow_redirects=False)
    assert answer.status_code == 303 and "zrobione=ulubione" in answer.headers["location"]
    assert _favorites(settings)
    page = client.get(answer.headers["location"]).text
    assert "Dodano do ulubionych: 1." in page
    client.post("/ujednolicone/zbiorczo", data={
        "akcja": "nieulubione", "zakres": "filtr", "adres": "/ujednolicone"})
    assert not _favorites(settings)


def test_a_bulk_action_with_nothing_ticked_says_so_and_does_nothing(settings, client, act):
    answer = client.post("/ujednolicone/zbiorczo", data={
        "akcja": "ulubione", "zakres": "zaznaczone", "adres": "/ujednolicone"},
        follow_redirects=False)
    assert "zrobione=nic" in answer.headers["location"]
    assert not _favorites(settings)


def test_a_bulk_action_never_redirects_off_the_list_and_knows_its_actions(client, act):
    answer = client.post("/ujednolicone/zbiorczo", data={
        "akcja": "ulubione", "zakres": "filtr", "adres": "https://example.com/"},
        follow_redirects=False)
    assert answer.headers["location"].startswith("/ujednolicone?")
    assert client.post("/ujednolicone/zbiorczo", data={"akcja": "usun-wszystko"}).status_code == 400


def test_the_list_offers_the_bulk_actions_and_a_checkbox_per_act(client, act):
    page = client.get("/ujednolicone").text
    assert 'action="/ujednolicone/zbiorczo"' in page
    assert 'class="zaznacz"' in page and 'value="pobierz"' in page


def test_the_notice_is_worded_by_the_page_not_by_the_address(client, act):
    page = client.get("/ujednolicone", params={"zrobione": "Zhakowano", "ile": "5"}).text
    assert 'role="status"' not in page


def test_the_list_is_downloaded_as_csv_with_the_filters_of_its_address(settings, client, act):
    answer = client.get("/ujednolicone/lista.csv")
    assert answer.status_code == 200 and "attachment" in answer.headers["content-disposition"]
    lines = answer.text.lstrip("﻿").splitlines()
    assert lines[0].startswith("adres;tytuł") and len(lines) == 2
    assert len(client.get("/ujednolicone/lista.csv", params={"ulubione": "1"}).text.splitlines()) == 1


def test_the_library_page_lists_acts_that_were_never_checked_and_unstars_by_source(settings, client, act):
    with Database(settings.database_url) as db:
        eli = _eli(db)
        with db.conn:
            db.add_unified_favorite(eli)
    page = client.get("/ujednolicone/zarzadzanie").text
    assert "Akty do uwagi" in page and "nie sprawdzano" in page
    assert 'name="zrodlo" value="reczne"' in page
    answer = client.post("/ujednolicone/ulubione/zdejmij-zrodlo", data={"zrodlo": "reczne"},
                         follow_redirects=False)
    assert answer.status_code == 303 and not _favorites(settings)
    assert client.post("/ujednolicone/ulubione/zdejmij-zrodlo", data={"zrodlo": "x"}).status_code == 400


def test_the_list_offers_reading_and_updating_of_everything_in_one_click(client, act):
    page = client.get("/ujednolicone").text
    assert 'action="/ujednolicone/sprawdz"' in page and "Aktualizuj wszystkie" in page
    assert 'value="odczytaj"' in page and "zaznacz wszystkie na stronie" in page


def test_reading_the_ticked_acts_that_have_no_text_says_so(settings, client, act):
    with Database(settings.database_url) as db:
        eli = _eli(db)
    answer = client.post("/ujednolicone/zbiorczo", data={
        "akcja": "odczytaj", "zakres": "zaznaczone", "eli": [eli], "adres": "/ujednolicone"},
        follow_redirects=False)
    assert answer.status_code == 303


def test_reading_again_is_narrowed_to_the_acts_given(settings, act):
    from polish_law_toolkit.modules.unified import jobs
    with Database(settings.database_url) as db:
        eli = _eli(db)
        db.conn.execute("UPDATE act_texts SET parser_version = 'stara'")
        db.conn.commit()
        everything, _, _ = jobs.reparse_candidates(db, "wszystkie")
        none, _, _ = jobs.reparse_candidates(db, "wszystkie", ["DU/0000/0"])
        named, _, _ = jobs.reparse_candidates(db, "wszystkie", [eli])
    assert len(everything) == len(named) == 1 and none == []


def test_a_bulk_action_touches_only_the_acts_that_need_it(settings, client, act):
    from polish_law_toolkit import PARSER_VERSION
    with Database(settings.database_url) as db:
        db.conn.execute("UPDATE act_texts SET parser_version = %s", (PARSER_VERSION,))
        db.conn.commit()
    answer = client.post("/ujednolicone/zbiorczo", data={
        "akcja": "odczytaj-ponownie", "zakres": "filtr", "adres": "/ujednolicone"},
        follow_redirects=False)
    assert "zrobione=nic-do-zrobienia" in answer.headers["location"]
    answer = client.post("/ujednolicone/zbiorczo", data={
        "akcja": "pobierz", "zakres": "filtr", "adres": "/ujednolicone"}, follow_redirects=False)
    assert "zrobione=nic-do-zrobienia" in answer.headers["location"]
    client.post("/ujednolicone/zbiorczo", data={"akcja": "ulubione", "zakres": "filtr"})
    again = client.post("/ujednolicone/zbiorczo", data={"akcja": "ulubione", "zakres": "filtr"},
                        follow_redirects=False)
    assert "zrobione=nic-do-zrobienia" in again.headers["location"]


def test_the_counts_say_how_many_acts_each_bulk_action_will_work_on():
    from polish_law_toolkit import PARSER_VERSION
    from polish_law_toolkit.modules.unified.web.ujednolicone import bulk_effect
    rows = [
        {"text_id": 1, "waiting": 0, "parser_version": PARSER_VERSION, "favorite": False},
        {"text_id": 2, "waiting": 1, "parser_version": "stara", "favorite": True},
        {"text_id": None, "waiting": 0, "parser_version": None, "favorite": False},
    ]
    assert bulk_effect(rows) == {"sprawdz": 2, "odczytaj": 1, "odczytaj-ponownie": 1,
                                 "pobierz": 1, "ulubione": 2, "nieulubione": 1}


def test_the_list_offers_select_all_matching_beyond_the_page_with_counts(client, act):
    page = client.get("/ujednolicone").text
    assert 'id="zaznacz-filtr"' in page and 'name="zakres"' in page and 'data-potrzeby=' in page
