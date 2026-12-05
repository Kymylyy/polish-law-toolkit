"""One page for an act's documents: it exists even for an act the program holds no text of."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from helpers.acts import META, store
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.web.app import create_app

NO_TEXT = dict(META, ELI="DU/2000/1", year=2000, pos=1, displayAddress="Dz.U. 2000 nr 1 poz. 1",
               title="Ustawa bez tekstu", references={})


@pytest.fixture
def settings(tmp_path):
    made = Settings(root=tmp_path)
    made.ensure_dirs()
    return made


@pytest.fixture
def client(settings):
    with Database(settings.database_url) as db:
        store(db, META)
        db.upsert_act(NO_TEXT)
        db.conn.commit()
    return TestClient(create_app(settings))


def test_an_act_with_no_text_opens_its_documents_page_instead_of_a_404(client):
    went = client.get("/ujednolicone/DU/2000/1", follow_redirects=False)
    assert went.status_code == 303 and went.headers["location"] == "/ujednolicone/DU/2000/1/dokumenty"
    page = client.get("/ujednolicone/DU/2000/1/dokumenty")
    assert page.status_code == 200
    assert "Ustawa bez tekstu" in page.text and "Dokumenty i pobieranie" in page.text
    assert "Pobierz tekst ujednolicony" in page.text and "Ten akt nie ma jeszcze tekstu" in page.text


def test_the_list_links_an_act_with_no_text_to_that_page(client):
    assert 'href="/ujednolicone/DU/2000/1/dokumenty"' in client.get("/ujednolicone").text


def test_an_act_with_a_text_still_opens_at_the_text_and_has_the_same_documents_page(client):
    reading = client.get("/ujednolicone/DU/1992/86")
    assert reading.status_code == 200 and "Dokumenty i pobieranie" not in reading.text
    page = client.get("/ujednolicone/DU/1992/86/dokumenty")
    assert page.status_code == 200 and "Tekst ujednolicony" in page.text


def test_an_act_the_program_does_not_know_is_still_not_found(client):
    assert client.get("/ujednolicone/DU/1999/999/dokumenty").status_code == 404


def test_the_bar_offers_the_documents_page(client):
    page = client.get("/ujednolicone/DU/1992/86").text
    assert 'href="/ujednolicone/DU/1992/86/dokumenty"' in page
