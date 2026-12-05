"""The tekst ujednolicony as something to be fetched in bulk and kept current."""

from __future__ import annotations

import pytest

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.fetching import ABSENT, CHANGED, FAILED, FETCHED, UNCHANGED, FetchContext
from polish_law_toolkit.modules.unified import jobs, provider
from helpers.acts import store


@pytest.fixture
def settings(tmp_path):
    made = Settings(root=tmp_path)
    made.ensure_dirs()
    return made


def entry(**fields):
    return {"status": "akt posiada tekst jednolity", "act_type": "Ustawa", **fields}


def test_a_statute_with_a_text_of_its_own_is_in_the_first_wave():
    assert provider.PROVIDER.wants(entry()) == provider.WAVE_STATUTES


def test_other_acts_with_a_text_of_their_own_come_in_the_second_wave():
    assert provider.PROVIDER.wants(entry(act_type="Rozporządzenie")) == provider.WAVE_OTHER_ACTS


def test_an_act_with_no_text_of_its_own_is_not_wanted_here(settings):
    """Covered by somebody else's text, or with no status: there is no tekst ujednolicony to fetch;
    what else the source has of it is for the module that fetches the other texts."""
    assert provider.PROVIDER.wants(entry(status="akt objęty tekstem jednolitym")) is None
    assert provider.PROVIDER.wants(entry(status=None)) is None


def test_an_act_held_only_by_another_text_is_not_held_here(settings):
    with Database(settings.database_url) as db:
        act_id, text_id, _nodes = store(db)
        db.conn.execute("UPDATE act_texts SET kind = 'original' WHERE id = %s", (text_id,))
        db.conn.commit()
        assert provider.PROVIDER.have(db, "DU/1992/86") is False
        assert provider.PROVIDER.held(db) == set()


def test_a_fetched_text_is_announced_so_that_another_module_may_take_the_rest_of_the_act(
        settings, monkeypatch):
    told: list[dict] = []
    monkeypatch.setattr(jobs, "fetch_one", lambda *a: (None, None))
    monkeypatch.setattr(provider.hooks, "notify", lambda point, **payload: told.append((point, payload)))
    with Database(settings.database_url) as db:
        assert provider.PROVIDER.fetch(FetchContext(db, None, settings), "DU/1992/86").outcome == FETCHED
    assert [(point, payload["eli"]) for point, payload in told] == [("unified.po_pobraniu", "DU/1992/86")]


def test_a_kind_of_document_that_is_no_act_is_not_wanted():
    assert provider.PROVIDER.wants(entry(act_type="Obwieszczenie")) is None
    assert provider.PROVIDER.wants(entry(act_type=None)) is None


def test_an_act_is_held_when_its_own_text_is_stored(settings):
    with Database(settings.database_url) as db:
        assert provider.PROVIDER.have(db, "DU/1992/86") is False
        store(db)
        assert provider.PROVIDER.have(db, "DU/1992/86") is True
        assert provider.PROVIDER.held(db) == {"DU/1992/86"}
        assert provider.PROVIDER.held_count(db) == 1


def test_marking_what_is_held_as_favorites_names_its_source_and_touches_nothing_else(settings):
    with Database(settings.database_url) as db:
        store(db)
        db.add_unified_favorite("DU/2000/1", "reczne")
        assert provider.PROVIDER.mark_held_as_favorites(db, "seed") == 1
        db.conn.commit()
        sources = {r["eli"]: r["source"] for r in db.unified_favorites()}
    assert sources == {"DU/1992/86": "seed", "DU/2000/1": "reczne"}


def test_fetching_reports_what_the_source_did(settings, monkeypatch):
    with Database(settings.database_url) as db:
        ctx = FetchContext(db, None, settings)
        for answer, outcome in (((None, None), FETCHED),
                                (("select_rendition: brak", "select_rendition"), ABSENT),
                                (("HTTP 500", "download"), FAILED)):
            monkeypatch.setattr(jobs, "fetch_one", lambda *a, _r=answer: _r)
            assert provider.PROVIDER.fetch(ctx, "DU/1992/86").outcome == outcome


class Report:
    def __init__(self, **fields):
        self.failed, self.no_unified, self.read_failed = [], 0, []
        self.deferred = self.new = self.returned = 0
        self.__dict__.update(fields)


@pytest.mark.parametrize("fields, outcome", [
    ({}, UNCHANGED), ({"new": 1}, CHANGED), ({"returned": 1}, CHANGED),
    ({"no_unified": 1}, ABSENT), ({"failed": ["x: HTTP 500"]}, FAILED),
    ({"read_failed": ["x wersja 2"]}, FAILED), ({"deferred": 1, "new": 1}, CHANGED)])
def test_a_check_is_judged_by_what_the_sweep_found(settings, monkeypatch, fields, outcome):
    monkeypatch.setattr(jobs, "sweep", lambda *a, **k: Report(**fields))
    with Database(settings.database_url) as db:
        assert provider.PROVIDER.check(FetchContext(db, None, settings), "DU/1992/86").outcome == outcome


def test_a_check_makes_two_requests_and_a_first_fetch_three():
    assert (provider.PROVIDER.requests_per_check, provider.PROVIDER.requests_per_fetch) == (2, 3)


class OnlyOriginalClient:
    """An ELI that lists an act as having a consolidated text but offers only `O` and `I`."""

    def act_metadata(self, act):
        return {"address": "WDU19440040017", "publisher": "DU", "year": 1944, "pos": 17,
                "texts": [{"fileName": "D19440017.pdf", "type": "O"},
                          {"fileName": "D19440017.pdf", "type": "I"}]}

    def renditions(self, act, metadata):
        from polish_law_toolkit.eli_client import TextRendition
        return [TextRendition(t["type"], t["fileName"], f"https://x/{t['type']}")
                for t in metadata["texts"]]


def test_an_act_the_source_lists_without_a_unified_text_is_absent_and_leaves_no_failed_run(settings):
    with Database(settings.database_url) as db:
        problem, stage = jobs.fetch_one(db, OnlyOriginalClient(), "DU/1944/17")
        runs = db.conn.execute("SELECT COUNT(*) FROM import_runs").fetchone()[0]
    assert stage == "select_rendition" and "I, O" in problem
    assert runs == 0
