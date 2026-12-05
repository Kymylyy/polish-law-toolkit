"""The "Zmiany" tab: the act's text as tracked changes from a day, with the act that makes each."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from conftest import line
from helpers.acts import store
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.web.app import create_app

PAGE = "/ujednolicone/DU/1992/86/zmiany"

LINES = [
    line(97.0, "Art. 1. [1. Stawka wynosi 20%.]"),
    line(97.0, "<1. Stawka wynosi 19%.>"),
    line(97.0, "2. Ustęp drugi."),
    line(97.0, "Art. 2. Treść bez zmian."),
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


def test_a_change_from_the_day_shows_both_wordings_and_the_act_that_makes_it(client):
    page = client.get(PAGE, params={"od": "2999-01-01"}).text
    assert 'class="zm-del"' in page and "Stawka wynosi 20%" in page
    assert 'class="zm-ins"' in page and "Stawka wynosi 19%" in page
    assert "od 2999-03-01" in page
    assert "Dz. U. 2998 poz. 99" in page


def test_a_change_dated_before_the_day_is_already_part_of_the_text(client):
    page = client.get(PAGE, params={"od": "3000-01-01"}).text
    assert "Stawka wynosi 19%" in page and "Stawka wynosi 20%" not in page
    text = page.split('zm-tekst')[1]
    assert '<ins class="zm-ins">' not in text and '<del class="zm-del">' not in text
    assert "nic nie zmienia się od 3000-01-01" in page


def test_only_changed_provisions_can_be_asked_for(client):
    page = client.get(PAGE, params={"od": "2999-01-01", "tylko": "1"}).text
    assert "Ustęp drugi" not in page and "Treść bez zmian" not in page
    assert "Stawka wynosi 19%" in page


def test_a_bad_day_is_refused(client):
    assert client.get(PAGE, params={"od": "jutro"}).status_code == 400
