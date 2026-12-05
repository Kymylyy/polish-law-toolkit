"""The catalog: what the source's yearly lists say, and which of it somebody wants."""

from __future__ import annotations

import pytest

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.modules.harvest import catalog, control
from harvest_fakes import FakeClient, Shelf, item, provider


@pytest.fixture
def settings(tmp_path):
    made = Settings(root=tmp_path)
    made.ensure_dirs()
    made.harvest_pause_s = 0
    return made


@pytest.fixture
def available():
    return {"fake-text": provider(Shelf())}


def test_an_act_is_stored_under_its_canonical_address_whatever_the_listing_calls_it(settings, available):
    spelled = dict(item(7), ELI="Dz.U. 2025 nr 3 poz. 7")
    with Database(settings.database_url) as db:
        catalog.discover_year(db, [spelled], 2025, available, catalog.DiscoveryReport())
        db.conn.commit()
        assert db.catalog_entry("DU/2025/7") is not None
        assert db.catalog_size() == 1


def test_an_act_no_provider_wants_is_not_stored(settings, available):
    report = catalog.DiscoveryReport()
    with Database(settings.database_url) as db:
        catalog.discover_year(
            db, [item(1), item(2, status="akt jednorazowy")], 2025, available, report)
        db.conn.commit()
        assert db.catalog_size() == 1
    assert (report.acts_seen, report.wanted, report.new) == (2, 1, 1)


def test_an_item_with_no_readable_address_is_counted_and_skipped(settings, available):
    report = catalog.DiscoveryReport()
    with Database(settings.database_url) as db:
        catalog.discover_year(db, [dict(item(1), ELI="nonsens")], 2025, available, report)
        assert db.catalog_size() == 0
    assert report.unreadable == 1


def test_an_act_that_is_no_longer_wanted_leaves_every_wave_but_keeps_its_row(settings, available):
    with Database(settings.database_url) as db:
        catalog.discover_year(db, [item(1), item(2)], 2025, available, catalog.DiscoveryReport())
        catalog.discover_year(
            db, [item(1), item(2, status="akt jednorazowy")], 2025, available,
            catalog.DiscoveryReport())
        db.conn.commit()
        assert [r["eli"] for r in db.catalog_entries(2)] == ["DU/2025/1"]
        assert db.catalog_entry("DU/2025/2")["wave"] is None


def test_reading_the_lists_twice_adds_nothing_new(settings, available, monkeypatch):
    monkeypatch.setattr(catalog, "providers", lambda: available)
    client = FakeClient(listings={("DU", 2025): [item(1), item(2)]})
    with Database(settings.database_url) as db:
        first = catalog.discover(db, client, settings, "pelny", sleep=lambda s: None)
        second = catalog.discover(db, client, settings, "pelny", sleep=lambda s: None)
        assert (first.new, second.new) == (2, 0)
        assert db.catalog_size() == 2


def test_a_year_the_source_would_not_give_is_reported_and_the_rest_are_read(settings, available, monkeypatch):
    monkeypatch.setattr(catalog, "providers", lambda: available)
    client = FakeClient(listings={("DU", 2024): [item(5, year=2024)]}, fail_years={2025})
    with Database(settings.database_url) as db:
        report = catalog.discover(db, client, settings, "pelny", sleep=lambda s: None)
        assert report.years_done == 1 and len(report.failed) == 1
        assert db.catalog_size() == 1


def test_a_pass_cut_short_by_the_budget_goes_on_from_where_it_was(settings, available, monkeypatch):
    monkeypatch.setattr(catalog, "providers", lambda: available)
    client = FakeClient(years={"DU": [2023, 2024, 2025]},
                        listings={("DU", y): [item(1, year=y)] for y in (2023, 2024, 2025)})
    settings.harvest_budget_hour = 1
    with Database(settings.database_url) as db:
        first = catalog.discover(db, client, settings, "pelny", sleep=lambda s: None)
        assert first.stopped == "budżet żądań" and first.years_done == 1
        assert catalog.discovery_due(db, control.utcnow()) == "pelny"     # not counted as done
        settings.harvest_budget_hour = 600
        second = catalog.discover(db, client, settings, "pelny", sleep=lambda s: None)
        assert second.years_done == 2 and not second.stopped
        assert db.catalog_size() == 3
        assert [y for _p, y in client.asked] == [2025, 2024, 2023]        # none read twice
        assert catalog.discovery_due(db, control.utcnow()) is None


def test_the_newest_years_are_read_first_so_a_cut_pass_misses_the_old_ones(settings, available, monkeypatch):
    monkeypatch.setattr(catalog, "providers", lambda: available)
    client = FakeClient(years={"DU": [2023, 2024, 2025]})
    with Database(settings.database_url) as db:
        catalog.discover(db, client, settings, "pelny", sleep=lambda s: None)
    assert [y for _p, y in client.asked] == [2025, 2024, 2023]


def test_after_a_full_pass_only_the_recent_one_is_due_until_the_week_is_up(settings, available, monkeypatch):
    monkeypatch.setattr(catalog, "providers", lambda: available)
    client = FakeClient()
    now = control.utcnow()
    with Database(settings.database_url) as db:
        assert catalog.discovery_due(db, now) == "pelny"
        catalog.discover(db, client, settings, "pelny", now=now, sleep=lambda s: None)
        assert catalog.discovery_due(db, now) is None
        later = now.replace(year=now.year + 1)
        assert catalog.discovery_due(db, later) == "pelny"
        from datetime import timedelta
        assert catalog.discovery_due(db, now + timedelta(hours=25)) == "ostatnie"


def test_the_progress_note_counts_up_to_a_total_that_does_not_shrink(settings, available, monkeypatch):
    monkeypatch.setattr(catalog, "providers", lambda: available)
    notes = []
    client = FakeClient(years={"DU": [2023, 2024, 2025]})
    with Database(settings.database_url) as db:
        catalog.discover(db, client, settings, "pelny", sleep=lambda s: None,
                         on_progress=notes.append)
    assert [n.split("(")[1] for n in notes] == ["1 z 3)", "2 z 3)", "3 z 3)"]


def test_a_pause_stops_a_pass_over_the_lists_and_leaves_it_resumable(settings, available, monkeypatch):
    monkeypatch.setattr(catalog, "providers", lambda: available)
    client = FakeClient(years={"DU": [2024, 2025]})
    with Database(settings.database_url) as db:
        control.set_paused(db, True)
        report = catalog.discover(db, client, settings, "pelny", sleep=lambda s: None)
        assert report.stopped == "wstrzymane" and client.asked == []
        control.set_paused(db, False)
        catalog.discover(db, client, settings, "pelny", sleep=lambda s: None)
        assert len(client.asked) == 2
