"""Small holes in the web layer: redirects, a sweep, searches, files, ids.

Each of these was a request the page itself never makes but anyone can send.
"""

import pytest
from fastapi.testclient import TestClient

from helpers.acts import META, line, store
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.web import export as export_mod
from polish_law_toolkit.web.app import create_app
from polish_law_toolkit.web.export import export_act
from polish_law_toolkit.web.navigation import act_url
from polish_law_toolkit.web.rendering import snippet_html

KONTROLA = "/act/DU/1992/86/kontrola"


@pytest.fixture
def settings(tmp_path):
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    return settings


@pytest.fixture
def client(settings):
    with Database(settings.database_url) as db:
        store(db)
    return TestClient(create_app(settings))


@pytest.mark.parametrize("target", ["https://elsewhere.example/", "//elsewhere.example/x",
                                    "/\\elsewhere.example"])
def test_a_review_button_cannot_redirect_off_the_site(client, target):
    for path, data in (("/kontrola/approve", {"kind": "x", "back": target}),
                       ("/kontrola/unapprove", {"fingerprint": "f", "back": target}),
                       ("/kontrola/kontrola-zbadana", {"fingerprint": "f", "back": target}),
                       ("/kontrola/kontrola-cofnij", {"fingerprint": "f", "back": target})):
        r = client.post("/act/DU/1992/86" + path, data=data, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == KONTROLA, path


def test_a_review_button_still_goes_back_to_the_page_it_was_on(client):
    back = "/act/DU/1992/86/roznice?kind=x#w3"
    r = client.post("/act/DU/1992/86/kontrola/unapprove",
                    data={"fingerprint": "f", "back": back}, follow_redirects=False)
    assert r.headers["location"] == back


def test_a_correction_form_cannot_redirect_off_the_site(client):
    r = client.post("/act/DU/1992/86/poprawka/cofnij",
                    data={"poprawka": 1, "back": "https://elsewhere.example/"},
                    follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/")
    assert not r.headers["location"].startswith("//")


def test_exporting_does_not_mark_other_running_imports_as_interrupted(settings, tmp_path,
                                                                      monkeypatch):
    monkeypatch.setattr(export_mod.EliClient, "download",
                        lambda self, act, rend: (b"%PDF", None))
    with Database(settings.database_url) as db:
        store(db)
        run_id = db.start_run("DU/1992/86", "DU/1992/86", None)
    export_act(settings, "DU/1992/86", tmp_path / "out")
    with Database(settings.database_url) as db:
        status = db.conn.execute("SELECT status FROM import_runs WHERE id = %s",
                                 (run_id,)).fetchone()[0]
    assert status == "running"


def test_approving_a_kind_on_a_rendition_we_do_not_hold_is_a_404(client):
    """`wydanie` selects which text the approval is for; ignoring it settled
    the current text's differences under a button rendered on another."""
    r = client.post("/act/DU/1992/86/kontrola/approve?wydanie=T",
                    data={"kind": "x"}, follow_redirects=False)
    assert r.status_code == 404


def test_setting_aside_a_pattern_keeps_the_rendition_and_encodes_the_date(client):
    r = client.post("/act/DU/1992/86/pominiete/zatwierdz?wydanie=ujednolicony",
                    data={"fingerprint": "f", "na": "2020-01-01&x=1"},
                    follow_redirects=False)
    assert r.headers["location"] == ("/act/DU/1992/86/pominiete"
                                     "?na=2020-01-01%26x%3D1&wydanie=ujednolicony")


@pytest.mark.parametrize("view", ["/strona/1", "/pominiete", "/cytaty", "/wizualna",
                                  "/poprawka", "/poprawka/podglad"])
def test_the_views_of_one_text_keep_its_rendition_in_their_links(view):
    assert "wydanie=O" in act_url("/act/DU/1992/86", None, view, "O")


def test_a_snippet_shows_the_hit_and_escapes_everything_else(settings):
    lines = [line(97, "Art. 1. Ustawa o 5 > 3 oraz a&b przy hodowli w lasach.")]
    with Database(settings.database_url) as db:
        store(db, META, lines)
    client = TestClient(create_app(settings))
    html = client.get("/search", params={"q": "hodowli"}).text
    assert "a&amp;b przy <mark>hodowli</mark>" in html
    assert str(snippet_html("a <b> \x01c\x02")) == "a &lt;b&gt; <mark>c</mark>"


def test_the_json_search_rejects_a_malformed_act_and_a_missing_one(client):
    assert client.get("/api/search", params={"q": "hodowli", "act": "nonsense"}).status_code == 400
    assert client.get("/api/search", params={"q": "hodowli", "act": "DU/2000/1"}).status_code == 404


@pytest.mark.parametrize("limit", [0, -1, 100000])
def test_a_search_limit_is_bounded(client, limit):
    assert client.get("/api/search", params={"q": "hodowli", "limit": limit}).status_code == 422
    assert client.get("/search", params={"q": "hodowli", "limit": limit}).status_code == 422


def test_a_non_numeric_text_id_is_refused_before_a_run_is_claimed(client, settings):
    r = client.post("/act/DU/1992/86/aktualizuj",
                    data={"przetworz_tekst": "abc"}, follow_redirects=False)
    assert r.status_code == 400
    with Database(settings.database_url) as db:
        assert db.conn.execute(
            "SELECT count(*) FROM import_runs WHERE status = 'running'").fetchone()[0] == 0


def test_a_version_with_no_pdf_says_so_instead_of_blaming_a_missing_file(client, settings):
    with Database(settings.database_url) as db:
        db.conn.execute("UPDATE act_texts SET file_name = NULL")
        db.conn.commit()
    r = client.get("/act/DU/1992/86/pdf")
    assert r.status_code == 404 and "nie ma pliku PDF" in r.text
