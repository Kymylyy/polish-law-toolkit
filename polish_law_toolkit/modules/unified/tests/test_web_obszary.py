"""The area of the interface for the tekst ujednolicony, and the line between it and the others.

The area is the act-reading handlers mounted a second time, so what these tests
have to establish is not that the pages work (the rest of the suite does that)
but that they work *as a place of their own*: addressed by publication number,
naming the version being read, and never leading into another area except
through the one switch that is meant to.
"""

import re

import pytest
from fastapi.testclient import TestClient

from conftest import build, line
from helpers.acts import TREE_LINES, store
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.modules.unified import registry
from polish_law_toolkit.web.app import create_app

NEWER_LINES = [
    line(97, "Art. 1. 1. Ustawa reguluje opodatkowanie dochodów osób prawnych i fizycznych."),
    *TREE_LINES[1:],
]


class NothingCached:
    def cached(self, *_args):
        return None


def _publish(db, act_id, sha, lines):
    text_id = db.replace_text(
        act_id, text_type="U", text_type_label="tekst ujednolicony",
        file_name="D19920086Lj.pdf", source_url="https://example/x.pdf",
        source_format="pdf", sha256=sha, byte_size=10, page_count=4,
        basis_note=None, stats={}, warnings=[])
    db.insert_units(act_id, text_id, build(lines))
    db.conn.commit()
    return text_id


@pytest.fixture
def world(tmp_path):
    """An act with two publications, both read, the first now archived."""
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        act_id, first_text, _ = store(db)
        db.conn.execute("UPDATE act_texts SET parsed_at = '2026-10-01T06:00:00' WHERE id = %s",
                        (first_text,))
        act = db.get_act_by_id(act_id)
        registry.backfill(db, NothingCached(), settings, act)
        seen = registry.register_sighting(
            db, settings, act, digest="def456", payload=b"%PDF-second",
            file_name="D19920086Lj.pdf", source_url="https://example/x.pdf",
            seen_at="2026-10-02T06:00:00")
        second_text = _publish(db, act_id, "def456", NEWER_LINES)
        db.link_unified_publication(seen.publication_id, second_text)
        db.record_unified_check(act_id, "nowa", publication_id=seen.publication_id,
                                checked_at="2026-10-02T06:00:00")
        db.conn.commit()
        yield settings, db, act_id, first_text, second_text


@pytest.fixture
def client(world):
    return TestClient(create_app(world[0]))


def test_the_front_page_offers_the_unified_texts_with_a_link_to_their_list(client):
    r = client.get("/", follow_redirects=False)

    if r.status_code in (301, 302, 303, 307):
        # With one area only the front page is that area's list.
        assert r.headers["location"].startswith("/ujednolicone")
        return
    assert r.status_code == 200
    assert 'href="/ujednolicone"' in r.text and "Teksty ujednolicone" in r.text
    assert "Polskie akty prawne" in r.text


def test_choosing_an_older_version_shows_it_and_says_it_is_archival(client, world):
    _settings, db, act_id, first_text, second_text = world

    current = client.get("/ujednolicone/DU/1992/86").text
    older = client.get("/ujednolicone/DU/1992/86?wersja=1").text

    assert "i fizycznych" in current and "i fizycznych" not in older
    assert "wersja <strong>2</strong> z 2" in current
    assert "wersja <strong>1</strong> z 2" in older
    assert "Czytasz wersję archiwalną — najnowsza to wersja 2" in older
    assert "archiwalną" not in current
    # The choice survives a click: links of the page keep naming version 1.
    assert "/ujednolicone/DU/1992/86/kontrola?wersja=1" in older


def test_the_archived_versions_own_pdf_is_served_from_the_archive(client, world):
    first = client.get("/ujednolicone/DU/1992/86/wersje/2/pdf")

    assert first.status_code == 200 and first.content == b"%PDF-second"
    # Version 1 was registered from a text read before the archive existed.
    assert client.get("/ujednolicone/DU/1992/86/wersje/1/pdf").status_code == 404


def test_a_newer_unread_publication_is_announced_with_a_read_button(client, world):
    settings, db, act_id, _first, _second = world
    act = db.get_act_by_id(act_id)
    registry.register_sighting(
        db, settings, act, digest="ccc789", payload=b"%PDF-third",
        file_name="D19920086Lj.pdf", source_url="https://example/x.pdf",
        seen_at="2026-10-03T06:00:00")
    db.conn.commit()

    page = client.get("/ujednolicone/DU/1992/86").text

    assert "Odczytaj teraz" in page
    assert 'action="/ujednolicone/DU/1992/86/odczytaj"' in page
    assert "Źródło udostępnia wersję 3" in page


def test_the_source_page_shows_when_the_status_was_last_checked(client):
    page = client.get("/ujednolicone/DU/1992/86/zrodlo").text

    assert "2026-10-02 06:00" in page
    assert "nowa wersja" in page
    assert 'action="/ujednolicone/DU/1992/86/sprawdz"' in page


def test_a_new_version_at_the_source_is_news_not_a_warning(client):
    page = client.get("/ujednolicone/DU/1992/86/zrodlo").text
    last = page.split("Ostatnie sprawdzenie", 1)[1].split("</p>", 1)[0]

    assert "badge warn" not in last
    assert "changeDate</th>" not in page and "Zmiana w ELI" in page


def test_the_versions_page_lists_every_publication_with_its_periods(client):
    page = client.get("/ujednolicone/DU/1992/86/wersje").text

    assert "bieżąca" in page
    assert "2026-10-02 06:00" in page
    assert "data odczytu" in page, "publication 1 was rebuilt from a text on file"
    assert "to nie jest data ogłoszenia" in page


def test_a_version_not_read_yet_is_refused_in_polish(client, world):
    settings, db, act_id, *_ = world
    registry.register_sighting(
        db, settings, db.get_act_by_id(act_id), digest="ccc789", payload=b"%PDF-third",
        file_name="D19920086Lj.pdf", source_url="https://example/x.pdf",
        seen_at="2026-10-03T06:00:00")
    db.conn.commit()

    r = client.get("/ujednolicone/DU/1992/86?wersja=3", headers={"accept": "text/html"})

    assert r.status_code == 404 and "nieodczytana" in r.text


@pytest.mark.parametrize("page", ["/kontrola", "/roznice", "/pominiete", "/cytaty",
                                  "/poprawki", "/wizualna"])
def test_every_page_of_the_kontrola_keeps_its_second_row_with_itself_marked(client, page):
    """`/pominiete` and `/cytaty` are tabs of that row, and used to be drawn
    without it: the reader standing on one had no way to the next."""
    html = client.get(f"/ujednolicone/DU/1992/86{page}").text
    row = html.split('<div class="bar sub">', 1)[1].split("</div>", 1)[0]
    assert f'href="/ujednolicone/DU/1992/86{page}" class="on"' in row


def test_a_post_from_the_unified_area_returns_to_it(client, world, monkeypatch):
    from polish_law_toolkit.modules.unified import jobs as unified_jobs

    started = []
    monkeypatch.setattr(unified_jobs, "start_check_job",
                        lambda settings, run_id, refs, **k: started.append((run_id, refs)))

    r = client.post("/ujednolicone/DU/1992/86/sprawdz", follow_redirects=False)

    assert r.status_code == 303 and r.headers["location"].startswith("/importy/")
    assert started and started[0][1] == ["DU/1992/86"]


def test_approving_a_difference_in_the_unified_area_returns_to_the_unified_area(client, world):
    r = client.post("/act/DU/1992/86/kontrola/approve",
                    data={"fingerprint": "x", "back": "/ujednolicone/DU/1992/86/kontrola?wersja=1"},
                    follow_redirects=False)

    assert r.status_code == 303
    assert r.headers["location"] == "/ujednolicone/DU/1992/86/kontrola?wersja=1"


def _row_badges(html: str) -> dict[str, int]:
    """`{label: badge}` of the second row, a tab with no badge counting as 0."""
    row = html.split('<div class="bar sub">', 1)[1].split("</div>", 1)[0]
    return {label: int(badge or 0) for label, badge in re.findall(
        r'>([^<>]+?)(?:<span class="badge[^"]*">(\d+)</span>)?</a>', row)}


def test_the_second_row_of_the_kontrola_names_every_page_the_way_it_is_called(client):
    row = client.get("/ujednolicone/DU/1992/86/kontrola").text.split(
        '<div class="bar sub">', 1)[1].split("</div>", 1)[0]
    for label in ("Podsumowanie", "Różnice z PDF", "Pominięte", "Urwane cytaty",
                  "Poprawki użytkownika", "OCR"):
        assert label in row
    assert "Kontrola wizualna" not in row and ">Cytaty<" not in row and ">Poprawki<" not in row


def test_the_badge_of_the_kontrola_is_the_sum_of_the_badges_of_its_tabs(client):
    html = client.get("/ujednolicone/DU/1992/86/kontrola").text
    top = re.search(r'/ujednolicone/DU/1992/86/kontrola"[^>]*>Kontrola(?:<span class="badge[^"]*">(\d+)</span>)?',
                    html.split('<div class="bar sub">', 1)[0])
    assert top is not None
    assert int(top.group(1) or 0) == sum(_row_badges(html).values())


def test_the_kontrola_summary_does_not_link_to_itself_from_the_version_bar(client, world):
    from types import SimpleNamespace

    _settings, db, act_id, _first_text, second_text = world
    failing = SimpleNamespace(name="ciaglosc", label="Ciągłość", passed=False, value=1,
                              detail="jedna luka", fingerprint="f1")
    db.replace_checks(act_id, second_text, SimpleNamespace(checks=[failing]))
    db.conn.commit()
    text = client.get("/ujednolicone/DU/1992/86").text
    summary = client.get("/ujednolicone/DU/1992/86/kontrola").text

    assert "Kontrola tej wersji" in text and "zobacz kontrolę" in text
    assert "Kontrola tej wersji" in summary and "zobacz kontrolę" not in summary


def test_the_one_number_to_review_says_what_it_is_made_of(client, world, monkeypatch):
    """"73 do przejrzenia" stood beside "wymaga uwagi 72" with nothing to say
    that the 73 was the 72 differences and one check."""
    from types import SimpleNamespace

    from polish_law_toolkit.modules.unified.web import view

    _settings, db, act_id, _first_text, second_text = world
    failing = SimpleNamespace(name="ciaglosc", label="Ciągłość", passed=False, value=1,
                              detail="jedna luka", fingerprint="f1")
    db.replace_checks(act_id, second_text, SimpleNamespace(checks=[failing]))
    db.conn.commit()
    real = view.asked_of_a_person
    monkeypatch.setattr(view, "asked_of_a_person",
                        lambda *a, **k: {**real(*a, **k), "/roznice": 2})

    page = client.get("/ujednolicone/DU/1992/86").text

    assert "3 do przejrzenia" in page
    assert "(2 różnice z PDF, 1 sprawdzenie)" in page
