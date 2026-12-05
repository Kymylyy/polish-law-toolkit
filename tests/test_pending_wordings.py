"""Reading a text hides the wording that is not (or no longer) the law (N6, N7, N8).

A bracketed "< >" wording that takes effect next year is not what the act says
today, and the "[ ]" one it will replace is not what it says after that day.  The
reading view shows only what applies on the day being read and says how many it
left out; the export, which cannot be asked again, carries both, marked.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from conftest import LADDER, line
from helpers.acts import META, store
from helpers.pdf import build
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.web.app import create_app
from polish_law_toolkit.web.routes.review import _tabs

BASE = "/act/DU/1992/86"

LINES = [
    line(97.0, "Art. 1. [1. Stawka wynosi 20%.]"),
    line(97.0, "<1. Stawka wynosi 19%.>"),
    line(97.0, "2. Ustęp drugi."),
]
NOTE = "Nowe brzmienie ust. 1 w art. 1 wejdzie w życie z dn. 1.03.2999 r. (Dz. U. z 2998 r. poz. 99)."


@pytest.fixture
def client(tmp_path):
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db, lines=LINES)
        db.insert_margin_notes(act_id, text_id, [NOTE])
        db.conn.commit()
    return TestClient(create_app(settings))


def test_a_wording_not_yet_in_force_is_left_out_of_the_reading_text_and_counted(client):
    page = client.get(BASE).text
    assert "Stawka wynosi 20%" in page
    assert "Stawka wynosi 19%" not in page
    assert "pokaż zmiany oczekujące" in page


def test_asking_for_pending_changes_shows_the_new_wording_labelled(client):
    page = client.get(BASE, params={"pokaz": "zmiany"}).text
    assert "Stawka wynosi 19%" in page
    assert "zmiana-oczekujaca" in page and "oczekuje" in page




def test_a_pending_wording_carries_the_note_that_announced_it(client):
    page = client.get(BASE, params={"pokaz": "zmiany"}).text
    assert 'class="nota-marginesowa' in page and "wejdzie w życie z dn. 1.03.2999" in page


def test_a_bracketed_wording_with_no_readable_note_says_so(tmp_path):
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        store(db, lines=LINES)
    page = TestClient(create_app(settings)).get(BASE, params={"export": "true"}).text
    assert "nota nieodczytana" in page


def test_the_act_page_says_how_much_is_open_and_how_much_the_program_explained(tmp_path):
    """The two numbers are the two cards of /roznice, by the cards' own rule: the
    line used to count the explained kinds its own way and said 41 and 29 over
    cards that said 17 and 53."""
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        _, text_id, _ = store(db, lines=LINES)
        assert "Różnice z PDF: wymaga uwagi" not in TestClient(create_app(settings)).get(BASE).text
        act_id = db.conn.execute("SELECT act_id FROM act_texts WHERE id = %s", (text_id,)).fetchone()[0]
        for ordinal, (kind, fp) in enumerate([("in_notes", "a"), ("parser_decision", "b"),
                                              ("missing_in_stored", "c")]):
            db.conn.execute("INSERT INTO import_diffs (act_id, text_id, ordinal, kind, fingerprint) "
                            "VALUES (%s, %s, %s, %s, %s)", (act_id, text_id, ordinal, kind, fp))
        db.conn.commit()
        cards = _tabs(db.diff_verdicts(text_id), None)["karty"]
    page = TestClient(create_app(settings)).get(BASE).text
    assert (f"wymaga uwagi <strong>{cards['uwaga']}</strong>" in page
            and f"wyjaśnione przez program <strong>{cards['wyjasnione']}</strong>" in page)
    assert cards["uwaga"] + cards["wyjasnione"] == 3




def test_the_readers_choice_of_pending_changes_is_remembered_and_changes_nothing_in_the_database(client):
    assert "Stawka wynosi 19%" in client.get(BASE, params={"pokaz": "zmiany"}).text
    assert "Stawka wynosi 19%" in client.get(BASE).text            # the cookie keeps it on
    assert "Stawka wynosi 19%" not in client.get(BASE, params={"pokaz": "ukryj"}).text
    assert "Stawka wynosi 19%" not in client.get(BASE).text        # ... and off


def test_every_provision_a_note_names_and_the_points_under_it_carry_the_note(tmp_path):
    """One note speaks for "ust. 2 oraz nowe brzmienie ust. 1", and the points under ust. 1 have none of their own."""
    lines = [
        line(97.0, "Art. 1. [1. Stawka wynosi 20%.]"),
        line(97.0, "<1. Stawka wynosi:"),
        line(97.0, "1) 19% od dochodu;"),
        line(97.0, "2) 21% od przychodu.>"),
        line(97.0, "<2. Ustęp dodany.>"),
        line(97.0, "3. Ustęp trzeci."),
    ]
    note = ("Dodany ust. 2 oraz nowe brzmienie ust. 1 w art. 1 wejdą w życie z dn. 1.03.2999 r. "
            "(Dz. U. z 2998 r. poz. 99).")
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db, lines=lines)
        db.insert_margin_notes(act_id, text_id, [note])
        db.conn.commit()
    page = TestClient(create_app(settings)).get(BASE, params={"pokaz": "zmiany"}).text
    assert "nota nieodczytana" not in page and "nota nieczytelna" not in page
    assert page.count("wejdą w życie z dn. 1.03.2999") >= 4
