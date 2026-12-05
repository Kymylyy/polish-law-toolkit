"""Saved views of the list of acts live in the database, not in one browser.

A view is a name and the address of the list: the address already holds every
filter and the order, so a view opened on another machine on the same database
shows the same list.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.web.app import create_app


@pytest.fixture
def settings(tmp_path):
    made = Settings(root=tmp_path)
    made.ensure_dirs()
    return made


@pytest.fixture
def client(settings):
    return TestClient(create_app(settings))


def test_a_saved_view_is_listed_on_the_page_and_can_be_removed(settings, client):
    address = "/ujednolicone?stan=w-mocy&sortuj=tytul"
    saved = client.post("/ujednolicone/widoki", data={"nazwa": "  Ustawy w mocy ", "adres": address},
                        follow_redirects=False)
    assert saved.status_code == 303 and saved.headers["location"] == address

    with Database(settings.database_url) as db:
        views = db.saved_views()
    assert [(v["name"], v["address"]) for v in views] == [("Ustawy w mocy", address)]

    page = client.get("/ujednolicone").text
    assert "Zapisane widoki" in page
    assert f'href="{address.replace("&", "&amp;")}"' in page
    assert f'action="/ujednolicone/widoki/{views[0]["id"]}/usun"' in page

    removed = client.post(f"/ujednolicone/widoki/{views[0]['id']}/usun", data={"wroc": address},
                          follow_redirects=False)
    assert removed.status_code == 303 and removed.headers["location"] == address
    with Database(settings.database_url) as db:
        assert db.saved_views() == []


def test_a_view_keeps_only_an_address_of_the_list(settings, client):
    """A form field is not a place to take a redirect from."""
    for address in ("https://example.com/", "/ustawienia", ""):
        answer = client.post("/ujednolicone/widoki", data={"nazwa": "x", "adres": address},
                             follow_redirects=False)
        assert answer.status_code in (400, 422)
    answer = client.post("/ujednolicone/widoki", data={"nazwa": "   ", "adres": "/ujednolicone"},
                         follow_redirects=False)
    assert answer.status_code == 400
    with Database(settings.database_url) as db:
        assert db.saved_views() == []


def test_removing_a_view_never_redirects_off_the_list(settings, client):
    with Database(settings.database_url) as db:
        with db.conn:
            view = db.save_view("a", "/ujednolicone")
    answer = client.post(f"/ujednolicone/widoki/{view}/usun", data={"wroc": "https://example.com/"},
                         follow_redirects=False)
    assert answer.headers["location"] == "/ujednolicone"
