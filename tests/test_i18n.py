"""The interface's language: Polish as the source has it, English from the catalogs."""

import pytest

from polish_law_toolkit import i18n, i18n_catalog
from fastapi.testclient import TestClient

from polish_law_toolkit.config import Settings
from polish_law_toolkit.web.app import create_app


@pytest.fixture
def client(tmp_path):
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    return TestClient(create_app(settings))


def test_a_text_without_a_translation_is_shown_as_the_source_has_it():
    token = i18n.CURRENT.set("en")
    try:
        assert i18n.tr("Tego zdania nikt nie przetłumaczył") == "Tego zdania nikt nie przetłumaczył"
    finally:
        i18n.CURRENT.reset(token)


def test_placeholders_are_filled_in_the_chosen_language():
    token = i18n.CURRENT.set("en")
    try:
        assert i18n.tr("Nie działa sam: %(nazwy)s", nazwy="X") == "Does not work on its own: X"
    finally:
        i18n.CURRENT.reset(token)
    assert i18n.tr("Nie działa sam: %(nazwy)s", nazwy="X") == "Nie działa sam: X"


@pytest.mark.parametrize("part", list(i18n_catalog.parts()))
def test_no_catalog_keeps_a_text_nobody_asks_for(part):
    assert i18n_catalog.stale(part, "en") == []


@pytest.mark.parametrize("part", list(i18n_catalog.parts()))
def test_every_text_the_sources_ask_for_has_an_english_translation(part):
    assert i18n_catalog.missing(part, "en") == []


def test_every_translation_keeps_the_placeholders_of_its_source():
    import re

    for part in i18n_catalog.parts():
        for pl, en in i18n_catalog.stored(part, "en").items():
            assert sorted(re.findall(r"%\(\w+\)s", pl)) == sorted(re.findall(r"%\(\w+\)s", en)), pl


def test_the_header_is_drawn_in_english_once_the_reader_chose_it(client):
    polish = client.get("/")
    assert "Przejdź do treści" in polish.text and '<html lang="pl"' in polish.text

    chosen = client.get("/jezyk/en?wroc=/search", follow_redirects=False)
    assert chosen.status_code == 303 and chosen.headers["location"] == "/search"
    english = client.get("/")
    assert "Skip to content" in english.text and '<html lang="en"' in english.text
    assert "Przejdź do treści" not in english.text


def test_the_language_switch_cannot_send_the_reader_to_another_site(client):
    for target in ("//evil.example", "https://evil.example", "/\\evil.example"):
        response = client.get(f"/jezyk/en?wroc={target}", follow_redirects=False)
        assert response.headers["location"] == "/"


def test_a_polish_count_is_declined_in_english_from_the_catalog():
    from polish_law_toolkit.words import plural

    token = i18n.CURRENT.set("en")
    try:
        assert plural(1, "wersja", "wersje", "wersji") == "1 version"
        assert plural(5, "wersja", "wersje", "wersji") == "5 versions"
    finally:
        i18n.CURRENT.reset(token)
    assert plural(5, "wersja", "wersje", "wersji") == "5 wersji"


def test_every_plural_translation_has_a_singular_and_a_plural_form():
    for part in i18n_catalog.parts():
        for pl, en in i18n_catalog.stored(part, "en").items():
            if pl.count("|") == 2:
                assert en.count("|") == 1, (part, pl, en)


def test_a_text_python_produced_is_translated_when_the_page_prints_it(client):
    """A label from a table reaches the page through a bare `{{ x }}`; the engine translates it."""
    token = i18n.CURRENT.set("en")
    try:
        assert i18n.finalize("Zadania") == "Tasks"
        assert i18n.finalize("Tego nikt nie przetłumaczył") == "Tego nikt nie przetłumaczył"
        assert i18n.finalize(5) == 5
    finally:
        i18n.CURRENT.reset(token)
    assert i18n.finalize("Zadania") == "Zadania"
