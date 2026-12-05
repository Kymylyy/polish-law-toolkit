"""A refusal reaches a browser as a page in Polish, and everyone else as JSON.

Before this every `HTTPException` rendered as a bare `{"detail": ...}` - and
several of the details were in English - so a person who followed a stale
link got a blank page of JSON with no header and no way back.
"""

from fastapi.testclient import TestClient

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.web.app import create_app
from helpers.acts import store

BROWSER = {"accept": "text/html,application/xhtml+xml,*/*;q=0.8"}


def _client(tmp_path) -> TestClient:
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        store(db)
    return TestClient(create_app(settings))


def test_an_act_nobody_imported_is_explained_on_a_page_in_polish(tmp_path):
    r = _client(tmp_path).get("/act/DU/2001/1", headers=BROWSER)
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("text/html")
    assert "Nie znaleziono" in r.text
    assert "Tego aktu nie ma jeszcze w programie" in r.text
    assert "not been imported" not in r.text
    # The layout around it, so there is a way onward.
    assert 'href="/"' in r.text


def test_a_provision_the_act_does_not_have_is_refused_in_polish(tmp_path):
    r = _client(tmp_path).get("/act/DU/1992/86/unit/art_99", headers=BROWSER)
    assert r.status_code == 404
    assert "nie ma takiego przepisu" in r.text
    assert "No unit" not in r.text


def test_a_client_that_does_not_ask_for_html_still_gets_json(tmp_path):
    r = _client(tmp_path).get("/act/DU/2001/1")
    assert r.status_code == 404
    assert "Tego aktu nie ma jeszcze" in r.json()["detail"]


def test_the_json_api_keeps_its_json_even_for_a_browser(tmp_path):
    r = _client(tmp_path).get("/api/acts/DU/2001/1", headers=BROWSER)
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/json")
