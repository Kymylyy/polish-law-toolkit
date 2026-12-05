"""Finding an act with a tekst ujednolicony by its name instead of its Dz.U. address.

The source's title search matches words anywhere and lists the newest first, so
for a phrase like "od osób prawnych" the act that is meant is buried among
amendments.  These tests pin the filter and the order, with the source stubbed.
"""

from __future__ import annotations

import argparse

import pytest
from fastapi.testclient import TestClient

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.eli_client import EliClient, EliError
from polish_law_toolkit.modules.unified import find
from polish_law_toolkit.modules.unified.cli import cmd_ujednolicone_szukaj
from polish_law_toolkit.web.app import create_app
from helpers.acts import META, store


def hit(pub, year, pos, title, status="obowiązujący", kind="Ustawa", texts="OIU"):
    return {"publisher": pub, "year": year, "pos": pos, "title": title, "status": status,
            "type": kind, "displayAddress": f"Dz.U. {year} poz. {pos}",
            "texts": [{"type": t} for t in texts]}


CIT = hit("DU", 1992, 86, "Ustawa z dnia 15 lutego 1992 r. o podatku dochodowym od osób prawnych",
          status="akt posiada tekst jednolity")
AMENDMENT = hit("DU", 2022, 2180, "Ustawa z dnia 7 października 2022 r. o zmianie ustawy o "
                "podatku dochodowym od osób prawnych oraz niektórych innych ustaw")
NOTICE = hit("DU", 2026, 554, "Obwieszczenie Marszałka Sejmu w sprawie ogłoszenia jednolitego "
             "tekstu ustawy o podatku dochodowym od osób prawnych", kind="Obwieszczenie")
NO_UNIFIED = hit("DU", 2026, 7, "Rozporządzenie w sprawie osób prawnych", texts="OI",
                 kind="Rozporządzenie")
CONSTITUTION = hit("DU", 1997, 483, "Konstytucja Rzeczypospolitej Polskiej z dnia 2 kwietnia 1997 r.")
TREATY = hit("DU", 1948, 308, "Konstytucja Międzynarodowej Organizacji Pracy.", kind="Umowa międzynarodowa",
             texts="OI")


class Source:
    """Stands in for the source: newest first, as it answers."""

    def __init__(self, items):
        self.items, self.asked = items, []

    def search(self, **params):
        self.asked.append(params)
        return {"items": self.items, "count": len(self.items), "totalCount": len(self.items)}


def test_the_base_act_comes_before_its_amendments_though_the_source_lists_it_last():
    found = find.search_unified(Source([AMENDMENT, NOTICE, NO_UNIFIED, CIT]), "od osób prawnych")
    assert [c.eli for c in found] == ["DU/1992/86", "DU/2022/2180"]
    assert found[1].modifies and not found[0].modifies


def test_acts_without_a_unified_text_and_announcements_are_left_out():
    found = find.search_unified(Source([NOTICE, NO_UNIFIED, TREATY]), "osób prawnych")
    assert found == []


def test_a_short_name_finds_the_main_act_whose_title_does_not_start_with_it():
    found = find.search_unified(Source([TREATY, CONSTITUTION]), "konstytucja")
    assert [c.eli for c in found] == ["DU/1997/483"]


def test_diacritics_and_case_do_not_matter_for_ranking():
    found = find.search_unified(Source([AMENDMENT, CIT]), "OSOB PRAWNYCH")
    assert found[0].eli == "DU/1992/86"


def test_an_abbreviation_is_asked_of_the_source_as_the_title_says_it():
    source = Source([])
    find.search_unified(source, "KPC")
    assert source.asked[0]["title"] == "kodeks postępowania cywilnego"


def test_a_phrase_too_short_to_name_an_act_asks_nothing():
    source = Source([CIT])
    assert find.search_unified(source, "ab") == []
    assert source.asked == []


def test_later_pages_are_read_until_the_source_has_no_more(monkeypatch):
    calls = []

    class Paged:
        def search(self, **params):
            calls.append(params["offset"])
            items = [AMENDMENT] if params["offset"] == 0 else [CIT]
            return {"items": items, "totalCount": find.PAGE + 1}

    found = find.search_unified(Paged(), "osób prawnych")
    assert calls == [0, find.PAGE]
    assert found[0].eli == "DU/1992/86"


@pytest.fixture
def settings(tmp_path):
    made = Settings(root=tmp_path)
    made.ensure_dirs()
    return made


def stub_source(monkeypatch, items=None, error=None):
    def search(self, **params):
        if error:
            raise error
        return {"items": items, "totalCount": len(items)}
    monkeypatch.setattr(EliClient, "search", search)


def test_the_page_lists_hits_with_an_add_button_posting_the_one_text(settings, monkeypatch):
    stub_source(monkeypatch, [AMENDMENT, CIT])
    body = TestClient(create_app(settings)).get("/ujednolicone/szukaj?nazwa=od osób prawnych").text
    assert 'name="reference" value="DU/1992/86"' in body
    assert 'value="tekst-ujednolicony"' in body and 'value="tylko-tekst"' not in body
    assert body.index("DU/1992/86") < body.index("DU/2022/2180")
    assert "dotyczy innego aktu" in body


def test_adding_a_found_act_queues_it_instead_of_waiting_on_the_import_lock(settings, monkeypatch):
    from polish_law_toolkit import jobs

    started = []
    monkeypatch.setattr(jobs, "start_unified_job",
                        lambda _settings, run_id, reference, **kw: started.append((run_id, reference)))
    client = TestClient(create_app(settings), follow_redirects=False)
    response = client.post("/import", data={"reference": "DU/1992/86", "zakres": "tekst-ujednolicony",
                                            "wroc": "/ujednolicone"})
    assert response.status_code == 303
    run_id, reference = started[0]
    assert response.headers["location"] == f"/importy/{run_id}"
    assert reference == "DU/1992/86"


def test_an_act_already_held_links_to_its_page_instead_of_offering_to_add_it(settings, monkeypatch):
    stub_source(monkeypatch, [CIT])
    with Database(settings.database_url) as db:
        store(db, META)                      # DU/1992/86
    body = TestClient(create_app(settings)).get("/ujednolicone/szukaj?nazwa=osób prawnych").text
    assert "już w bazie" in body
    assert 'name="reference"' not in body


def test_a_source_that_cannot_be_asked_is_said_on_the_page(settings, monkeypatch):
    stub_source(monkeypatch, error=EliError("Giving up on x"))
    response = TestClient(create_app(settings)).get("/ujednolicone/szukaj?nazwa=konstytucja")
    assert response.status_code == 200
    assert "Nie udało się zapytać źródła" in response.text


def test_the_inventory_page_offers_the_search_by_name(settings):
    body = TestClient(create_app(settings)).get("/ujednolicone").text
    assert 'action="/ujednolicone/szukaj"' in body


def cli_args(settings, **extra):
    return argparse.Namespace(data_dir=str(settings.root), fraza=["osób", "prawnych"],
                              dodaj=None, limit=10, **extra)


def test_the_command_prints_numbered_hits_and_how_to_add_one(settings, monkeypatch, capsys):
    stub_source(monkeypatch, [AMENDMENT, CIT])
    assert cmd_ujednolicone_szukaj(cli_args(settings)) == 0
    out = capsys.readouterr().out
    assert " 1. Dz.U. 1992 poz. 86" in out and "--dodaj NUMER" in out


def test_the_command_adds_the_chosen_hit_as_a_single_unified_text(settings, monkeypatch, capsys):
    stub_source(monkeypatch, [AMENDMENT, CIT])
    imported = []
    monkeypatch.setattr("polish_law_toolkit.cli.commands.imports.cmd_import",
                        lambda a: imported.append(a) or 0)
    args = cli_args(settings)
    args.dodaj = 1
    assert cmd_ujednolicone_szukaj(args) == 0
    assert imported[0].act == ["DU/1992/86"]
    assert imported[0].text_type == "U" and imported[0].tylko_tekst


def test_choosing_a_number_beyond_the_list_imports_nothing(settings, monkeypatch, capsys):
    stub_source(monkeypatch, [CIT])
    args = cli_args(settings)
    args.dodaj = 5
    assert cmd_ujednolicone_szukaj(args) == 1

