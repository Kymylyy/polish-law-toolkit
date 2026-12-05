"""The queue and the batch: planning without duplicates, and doing acts politely."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.fetching import ABSENT, CHANGED, FAILED, FETCHED, FetchResult
from polish_law_toolkit.modules.harvest import budget, catalog, control, work
from harvest_fakes import FakeClient, NoBrake, Shelf, item, provider, request

# The queue stamps rows with the real clock, so a batch run on a clock set
# in the past would find nothing due: the test clock starts ahead of it.  It is
# computed when the file is imported, so how far ahead is how long the suite may
# run before it reaches these tests: a minute was enough for this file alone and
# not for the copy's portion of the suite, which runs two minutes of other tests
# first and then finds every row stamped later than the clock.
NOW = (datetime.now(timezone.utc) + timedelta(hours=2)).replace(microsecond=0)


@pytest.fixture
def settings(tmp_path):
    made = Settings(root=tmp_path)
    made.ensure_dirs()
    made.harvest_pause_s = 0
    made.harvest_batch = 50
    return made


def _catalogue(db, available, *positions):
    catalog.discover_year(db, [item(p) for p in positions], 2025, available,
                          catalog.DiscoveryReport())


def _batch(db, settings, shelf, **kw):
    kw.setdefault("clock", lambda: NOW)
    kw.setdefault("sleep", lambda s: None)
    kw.setdefault("brake", NoBrake())
    return work.run_batch(db, FakeClient(), settings, {"fake-text": provider(shelf)}, **kw)


def test_an_act_we_hold_is_to_be_checked_and_one_we_do_not_is_to_be_fetched(settings):
    shelf = Shelf(held={"DU/2025/1"})
    available = {"fake-text": provider(shelf)}
    with Database(settings.database_url) as db:
        _catalogue(db, available, 1, 2)
        report = work.plan(db, available, settings)
        kinds = {r["eli"]: r["kind"] for r in db.queue_page()}
    assert kinds == {"DU/2025/1": "sprawdz", "DU/2025/2": "pobierz"}
    assert (report.to_check, report.to_fetch) == (1, 1)


def test_a_favorite_the_catalog_does_not_list_is_queued_and_queued_once(settings):
    shelf = Shelf(held={"DU/2025/1"}, favorites={"DU/2025/1", "DU/1999/9"})
    available = {"fake-text": provider(shelf)}
    with Database(settings.database_url) as db:
        _catalogue(db, available, 1)
        work.plan(db, available, settings)
        work.plan(db, available, settings)                # planning again changes nothing
        rows = {r["eli"]: r for r in db.queue_page()}
    assert set(rows) == {"DU/2025/1", "DU/1999/9"}
    assert all(r["priority"] == work.PRIORITY_FAVORITE for r in rows.values())


def test_planning_again_does_not_make_every_act_due_again(settings):
    shelf = Shelf()
    available = {"fake-text": provider(shelf)}
    with Database(settings.database_url) as db:
        _catalogue(db, available, 1)
        work.plan(db, available, settings)
        later = "2999-01-01T00:00:00+00:00"
        db.postpone_queue_row("DU/2025/1", later)
        work.plan(db, available, settings)
        assert db.queue_row("DU/2025/1")["next_try_at"] == later


def test_the_second_wave_stays_out_of_the_queue_until_the_scope_is_widened(settings):
    shelf = Shelf()
    available = {"fake-text": provider(shelf)}
    with Database(settings.database_url) as db:
        catalog.discover_year(db, [item(1)], 2025, available, catalog.DiscoveryReport())
        db.upsert_catalog_entry(catalog.entry_of(item(2)), 2, "fake-text")
        settings.harvest_max_wave = 1
        work.plan(db, available, settings)
        assert [r["eli"] for r in db.queue_page()] == ["DU/2025/1"]
        settings.harvest_max_wave = 2
        work.plan(db, available, settings)
        assert len(db.queue_page()) == 2


def test_favorites_go_first_then_checks_then_the_filling_in(settings):
    shelf = Shelf(held={"DU/2025/2", "DU/2025/3"}, favorites={"DU/2025/3"})
    available = {"fake-text": provider(shelf)}
    with Database(settings.database_url) as db:
        _catalogue(db, available, 1, 2, 3)
        work.plan(db, available, settings)
        db.conn.commit()
        _batch(db, settings, shelf)
    assert [c for c in shelf.calls] == [
        ("sprawdz", "DU/2025/3"), ("sprawdz", "DU/2025/2"), ("pobierz", "DU/2025/1")]


def test_a_done_act_comes_back_after_its_interval_a_favorite_sooner_than_the_rest(settings):
    shelf = Shelf(held={"DU/2025/1", "DU/2025/2"}, favorites={"DU/2025/1"})
    available = {"fake-text": provider(shelf)}
    with Database(settings.database_url) as db:
        _catalogue(db, available, 1, 2)
        work.plan(db, available, settings)
        _batch(db, settings, shelf)
        fav, other = db.queue_row("DU/2025/1"), db.queue_row("DU/2025/2")
    assert control.parse(fav["next_try_at"]) == NOW + timedelta(hours=12)
    assert control.parse(other["next_try_at"]) == NOW + timedelta(hours=24)


def test_nothing_is_done_twice_in_one_interval(settings):
    shelf = Shelf(held={"DU/2025/1"})
    available = {"fake-text": provider(shelf)}
    with Database(settings.database_url) as db:
        _catalogue(db, available, 1)
        work.plan(db, available, settings)
        _batch(db, settings, shelf)
        _batch(db, settings, shelf)
    assert len(shelf.calls) == 1


def test_the_batch_stops_when_the_budget_is_spent_and_says_why(settings):
    shelf = Shelf(held={"DU/2025/1", "DU/2025/2", "DU/2025/3"})
    available = {"fake-text": provider(shelf)}
    settings.harvest_budget_hour = 4
    # The requests the fake makes are counted into the real current hour, so
    # this test reads the real clock.
    with Database(settings.database_url) as db:
        _catalogue(db, available, 1, 2, 3)
        work.plan(db, available, settings)
        db.add_usage(budget.hour_key(control.utcnow()), 1, 0, 0, 0)
        report = _batch(db, settings, shelf, clock=control.utcnow)
    assert report.stopped == "budżet żądań"
    assert len(shelf.calls) == 1                           # 3 left: one check of 2 fits, then 1 is not enough


def test_a_failed_act_is_retried_later_and_the_others_are_not_held_up(settings):
    shelf = Shelf()
    shelf.outcomes["DU/2025/1"] = FetchResult(FAILED, error="HTTP 500")
    available = {"fake-text": provider(shelf)}
    with Database(settings.database_url) as db:
        _catalogue(db, available, 1, 2)
        work.plan(db, available, settings)
        report = _batch(db, settings, shelf)
        row = db.queue_row("DU/2025/1")
    assert len(shelf.calls) == 2
    assert report.fetched == 1 and len(report.failed) == 1
    assert row["attempts"] == 1 and row["last_error"] == "HTTP 500"
    assert control.parse(row["next_try_at"]) == NOW + timedelta(hours=1)


def test_an_act_that_keeps_failing_is_put_aside_until_a_person_resumes_it(settings):
    shelf = Shelf()
    shelf.outcomes["DU/2025/1"] = FetchResult(FAILED, error="HTTP 500")
    available = {"fake-text": provider(shelf)}
    with Database(settings.database_url) as db:
        _catalogue(db, available, 1)
        work.plan(db, available, settings)
        for attempt in range(work.GIVE_UP_AFTER):
            db.postpone_queue_row("DU/2025/1", control.iso(NOW))
            _batch(db, settings, shelf)
        assert db.queue_row("DU/2025/1")["state"] == "wstrzymany"
        shelf.calls.clear()
        _batch(db, settings, shelf)
        assert shelf.calls == []
        assert db.resume_queue("DU/2025/1") == 1
        _batch(db, settings, shelf)
        assert len(shelf.calls) == 1


def test_a_text_the_source_advertised_and_does_not_have_is_looked_for_again_in_a_week(settings):
    shelf = Shelf()
    shelf.outcomes["DU/2025/1"] = FetchResult(ABSENT, "brak")
    available = {"fake-text": provider(shelf)}
    with Database(settings.database_url) as db:
        _catalogue(db, available, 1)
        work.plan(db, available, settings)
        report = _batch(db, settings, shelf)
        row = db.queue_row("DU/2025/1")
    assert report.absent == 1 and not report.failed
    assert control.parse(row["next_try_at"]) == NOW + timedelta(days=7)
    assert row["state"] == "czeka" and row["attempts"] == 0


def test_when_the_source_refuses_the_batch_stops_and_the_work_is_paused_for_longer_each_time(settings):
    shelf = Shelf()
    available = {"fake-text": provider(shelf)}
    inner = available["fake-text"]

    def refused(ctx, eli):
        request(throttled=True, retry_after=120)
        return FetchResult(FAILED, error="HTTP 429")

    with Database(settings.database_url) as db:
        _catalogue(db, available, 1, 2, 3)
        work.plan(db, available, settings)
        from dataclasses import replace
        refusing = {"fake-text": replace(inner, fetch=refused)}
        report = work.run_batch(db, FakeClient(), settings, refusing, clock=lambda: NOW,
                                sleep=lambda s: None, brake=NoBrake())
        assert report.throttled and report.stopped == "odmowa źródła"
        until = control.brake_until(db, NOW)
        assert until == NOW + timedelta(minutes=15)
        # While the pause lasts nothing is even started.
        again = work.run_batch(db, FakeClient(), settings, refusing, clock=lambda: NOW,
                               sleep=lambda s: None, brake=NoBrake())
        assert again.stopped == "przerwa po odmowie źródła" and again.done == 0
        # A refusal does not count against the act as a failure of its own.
        assert db.queue_row(report_first(db))["attempts"] == 0


def report_first(db):
    return db.queue_page(limit=1)[0]["eli"]


def test_an_act_somebody_else_is_working_on_is_left_for_later(settings):
    shelf = Shelf()
    available = {"fake-text": provider(shelf)}
    with Database(settings.database_url) as db:
        _catalogue(db, available, 1)
        work.plan(db, available, settings)
        db.claim_run("DU/2025/1", "DU/2025/1", "U", target="DU/2025/1", kind="update", job="x")
        db.conn.commit()
        report = _batch(db, settings, shelf)
        assert db.queue_row("DU/2025/1")["next_try_at"] == control.iso(NOW + work.BUSY_RETRY)
    assert report.busy == 1 and shelf.calls == []


def test_a_provider_that_raises_costs_only_its_own_act(settings):
    shelf = Shelf()
    inner = provider(shelf)
    from dataclasses import replace

    def boom(ctx, eli):
        if eli == "DU/2025/2":
            raise RuntimeError("zepsuło się")
        return inner.fetch(ctx, eli)

    available = {"fake-text": inner}
    with Database(settings.database_url) as db:
        _catalogue(db, available, 1, 2, 3)
        work.plan(db, available, settings)
        report = work.run_batch(db, FakeClient(), settings, {"fake-text": replace(inner, fetch=boom)},
                                clock=lambda: NOW, sleep=lambda s: None, brake=NoBrake())
    assert report.fetched == 2 and len(report.failed) == 1
    assert "zepsuło się" in report.failed[0]


def test_the_batch_marks_the_client_as_background_work(settings):
    shelf = Shelf()
    client = FakeClient()
    with Database(settings.database_url) as db:
        work.run_batch(db, client, settings, {"fake-text": provider(shelf)}, clock=lambda: NOW,
                       sleep=lambda s: None, brake=NoBrake())
    assert client.background is True


def test_a_change_at_the_source_is_reported_as_one(settings):
    shelf = Shelf(held={"DU/2025/1"})
    shelf.outcomes["DU/2025/1"] = FetchResult(CHANGED)
    available = {"fake-text": provider(shelf)}
    with Database(settings.database_url) as db:
        _catalogue(db, available, 1)
        work.plan(db, available, settings)
        report = _batch(db, settings, shelf)
    assert report.changed == 1 and report.done == 1


def test_a_pause_pressed_while_a_batch_runs_stops_it_before_the_next_act(settings):
    shelf = Shelf()
    available = {"fake-text": provider(shelf)}
    inner = available["fake-text"]
    from dataclasses import replace

    with Database(settings.database_url) as db:
        _catalogue(db, available, 1, 2, 3)
        work.plan(db, available, settings)

        def fetch_then_pause(ctx, eli):
            control.set_paused(db, True)                 # somebody presses the button mid-act
            return inner.fetch(ctx, eli)

        report = work.run_batch(db, FakeClient(), settings,
                                {"fake-text": replace(inner, fetch=fetch_then_pause)},
                                clock=lambda: NOW, sleep=lambda s: None, brake=NoBrake())
    assert report.done == 1 and report.stopped == "wstrzymane"
