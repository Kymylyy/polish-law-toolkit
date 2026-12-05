"""The reader picks light, dark or the system's theme, and the server draws the page in it.

The switch keeps the choice in a cookie rather than in the browser's storage
alone, so the page arrives already in the chosen theme instead of flashing the
system's first.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from polish_law_toolkit.config import Settings
from polish_law_toolkit.web.app import create_app
from polish_law_toolkit.web.routes.home import area_css


@pytest.fixture
def client(tmp_path):
    made = Settings(root=tmp_path)
    made.ensure_dirs()
    return TestClient(create_app(made))


def test_without_a_choice_the_page_follows_the_system_and_offers_the_switch(client):
    page = client.get("/objasnienia").text
    assert "<html lang=\"pl\">" in page
    assert 'id="motyw"' in page


def test_a_chosen_theme_is_on_the_page_from_the_first_paint(client):
    client.cookies.set("motyw", "light")
    assert '<html lang="pl" data-theme="light">' in client.get("/objasnienia").text
    client.cookies.set("motyw", "dark")
    assert '<html lang="pl" data-theme="dark">' in client.get("/objasnienia").text


def test_a_cookie_that_is_not_a_theme_changes_nothing(client):
    client.cookies.set("motyw", '"><script>')
    page = client.get("/objasnienia").text
    assert "data-theme" not in page.split("<head>")[0]


def test_the_stylesheet_honours_the_choice_against_the_system(client):
    css = client.get("/static/base.css").text
    assert ':root:not([data-theme="light"])' in css     # a dark system, unless light was chosen
    assert ':root[data-theme="dark"] {' in css           # dark chosen on a light system


def test_the_area_accents_follow_the_choice_too():
    css = area_css()
    if "body.obszar-" in css:
        assert ':root[data-theme="dark"] body.obszar-' in css
        assert ':root:not([data-theme="light"]) body.obszar-' in css
