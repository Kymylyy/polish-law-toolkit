"""The brake, the pause, the window, the first-run question and when a batch starts."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.modules.harvest import budget, catalog, control, jobs, schedule, seed
from harvest_fakes import FakeClient, NoBrake, Shelf, item, provider

NOW = datetime(2026, 10, 13, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def settings(tmp_path):
    made = Settings(root=tmp_path)
    made.ensure_dirs()
    made.harvest_pause_s = 0
    return made


def test_each_refusal_doubles_the_wait_and_a_calm_stretch_lowers_it_a_step(settings):
    with Database(settings.database_url) as db:
        waits = [control.register_throttle(db, NOW) - NOW for _ in range(3)]
        assert waits == [timedelta(minutes=15), timedelta(minutes=30), timedelta(hours=1)]
        control.register_calm(db)
        assert control.brake_level(db) == 2


def test_the_wait_is_never_shorter_than_the_source_asked_and_never_longer_than_a_day(settings):
    with Database(settings.database_url) as db:
        assert control.register_throttle(db, NOW, asked=3600) - NOW == timedelta(hours=1)
        for _ in range(20):
            until = control.register_throttle(db, NOW, asked=10**9)
        assert until - NOW == control.BRAKE_CAP


def test_a_pause_set_in_the_database_outlives_the_process_that_set_it(settings):
    with Database(settings.database_url) as db:
        control.set_paused(db, True)
        db.conn.commit()
    with Database(settings.database_url) as db:
        assert control.is_paused(db)


@pytest.mark.parametrize("window, hour, open_", [
    ("", 3, True), ("1-6", 3, True), ("1-6", 6, False), ("1-6", 0, False),
    ("22-6", 23, True), ("22-6", 2, True), ("22-6", 12, False), ("nonsens", 12, True)])
def test_the_window_of_hours_may_run_across_midnight(window, hour, open_):
    assert control.window_open(window, datetime(2026, 10, 13, hour, 30)) is open_


def test_the_allowance_counts_the_current_hour_and_the_last_twenty_four(settings):
    settings.harvest_budget_hour, settings.harvest_budget_day = 100, 300
    with Database(settings.database_url) as db:
        db.add_usage(budget.hour_key(NOW), 30, 30, 0, 0)
        db.add_usage(budget.hour_key(NOW - timedelta(hours=5)), 100, 100, 0, 0)
        db.add_usage(budget.hour_key(NOW - timedelta(hours=30)), 500, 500, 0, 0)    # out of the day
        got = budget.allowance(db, settings, NOW)
    assert (got.used_hour, got.used_day, got.left_hour, got.left_day) == (30, 130, 70, 170)
    assert got.left == 70


def test_the_buffer_is_written_out_with_the_requests_it_counted(settings):
    counter = budget.Counter()
    from polish_law_toolkit.eli_client import RequestRecord
    counter.record(RequestRecord("u", 200, 5, 0.1, background=True), NOW)
    counter.record(RequestRecord("u", 429, 0, 0.1, throttled=True, retry_after=30), NOW)
    with Database(settings.database_url) as db:
        counter.flush(db)
        row = db.usage_hour(budget.hour_key(NOW))
    assert (row["requests"], row["background_requests"], row["throttled"]) == (2, 1, 1)
    assert counter.retry_after_last == 30


# ------------------------------------------------------------------- the seed


def test_nothing_held_means_there_is_nothing_to_ask_and_the_question_never_comes(settings):
    with Database(settings.database_url) as db:
        assert seed.needs_decision(db, {"fake-text": provider(Shelf())}) is False
        assert seed.decided_at(db)


def test_the_held_acts_are_marked_once_and_a_second_run_marks_nothing_more(settings):
    shelf = Shelf(held={"DU/2025/1", "DU/2025/2"})
    available = {"fake-text": provider(shelf)}
    with Database(settings.database_url) as db:
        assert seed.needs_decision(db, available) is True
        assert seed.preview(db, available) == {"fake-text": 2}
        assert seed.apply(db, available) == {"fake-text": 2}
        assert shelf.marked == "seed"
        shelf.held.add("DU/2025/3")                      # fetched later, by the queue
        assert seed.apply(db, available) == {}
        assert seed.needs_decision(db, available) is False
        assert "DU/2025/3" not in shelf.favorites


def test_saying_no_is_remembered_too(settings):
    shelf = Shelf(held={"DU/2025/1"})
    with Database(settings.database_url) as db:
        seed.skip(db)
        assert seed.needs_decision(db, {"fake-text": provider(shelf)}) is False
        assert shelf.marked is None


# --------------------------------------------------------------- the one pass


@pytest.fixture
def wired(settings, monkeypatch):
    shelf = Shelf()
    available = {"fake-text": provider(shelf)}
    monkeypatch.setattr(catalog, "providers", lambda: available)
    return shelf


def test_a_paused_queue_does_nothing_at_all(settings, wired):
    client = FakeClient()
    with Database(settings.database_url) as db:
        control.set_paused(db, True)
        stats = jobs.run(db, client, settings)
    assert "wstrzymane" in stats["przerwano"] and client.asked == []


def test_the_window_stops_a_scheduled_pass_but_not_one_a_person_asked_for(settings, wired):
    settings.harvest_window = f"{(datetime.now().hour + 2) % 24}-{(datetime.now().hour + 3) % 24}"
    with Database(settings.database_url) as db:
        assert "poza oknem" in jobs.run(db, FakeClient(), settings)["przerwano"]
        assert "przerwano" not in jobs.run(db, FakeClient(), settings, force_window=True)


def test_the_first_pass_reads_the_lists_and_then_waits_for_the_answer_about_favorites(settings, wired):
    settings.harvest_gap_min = 0             # what is asked is why, not how long after
    wired.held.add("DU/2025/1")
    client = FakeClient(listings={("DU", 2025): [item(1), item(2)]})
    with Database(settings.database_url) as db:
        stats = jobs.run(db, client, settings)
        assert "czeka na decyzję" in stats and "pobranych" not in stats
        assert wired.calls == []
        # An unanswered question must not make the schedule start a pass every tick.
        assert schedule.why_not(db, settings) == "nic do zrobienia"
        seed.apply(db, {"fake-text": provider(wired)})
        stats = jobs.run(db, client, settings)
    assert ("sprawdz", "DU/2025/1") in wired.calls and ("pobierz", "DU/2025/2") in wired.calls


# ------------------------------------------------------------ the schedule


def test_a_batch_is_not_started_while_paused_braked_outside_the_window_or_out_of_budget(settings):
    with Database(settings.database_url) as db:
        assert schedule.why_not(db, settings, NOW) is None           # discovery is due
        control.set_paused(db, True)
        assert schedule.why_not(db, settings, NOW) == "wstrzymane"
        control.set_paused(db, False)
        control.register_throttle(db, NOW)
        assert "przerwa" in schedule.why_not(db, settings, NOW)
        db.harvest_set(control.PAUSE_UNTIL, control.iso(NOW - timedelta(hours=1)))
        settings.harvest_window = "3-4"
        assert "poza oknem" in schedule.why_not(db, settings, NOW, datetime(2026, 10, 13, 12))
        settings.harvest_window = ""
        db.add_usage(budget.hour_key(NOW), settings.harvest_budget_hour, 0, 0, 0)
        assert "budżet" in schedule.why_not(db, settings, NOW)


def test_with_nothing_due_and_a_recent_batch_the_schedule_stays_quiet(settings):
    settings.harvest_gap_min = 0             # the gap would answer first
    with Database(settings.database_url) as db:
        db.harvest_set(catalog.KEY_FULL, control.iso(NOW))
        db.harvest_set(catalog.KEY_RECENT, control.iso(NOW))
        db.harvest_set(control.LAST_BATCH, control.iso(NOW))
        assert schedule.why_not(db, settings, NOW) == "nic do zrobienia"
        assert schedule.why_not(db, settings, NOW + timedelta(hours=2)) is None   # time to re-plan


def test_two_ticks_start_one_queue(settings, wired, monkeypatch):
    started = []
    monkeypatch.setattr(jobs, "start_batch_job", lambda s, run_id, **k: started.append(run_id))
    first = schedule.tick(settings)
    second = schedule.tick(settings)
    assert first is not None and second is None and started == [first]



def test_the_gap_between_batches_holds_the_next_scheduled_one_back_but_not_a_persons_click(settings):
    settings.harvest_gap_min = 30
    with Database(settings.database_url) as db:
        db.harvest_set(control.LAST_BATCH, control.iso(NOW - timedelta(minutes=10)))
        assert schedule.why_not(db, settings, NOW) == "odstęp między przebiegami"
        assert schedule.why_not(db, settings, NOW + timedelta(minutes=25)) is None   # discovery is due
        # What the panel is told is the moment from which a batch may start.
        assert "odstęp 30 min" in schedule.next_batch(db, settings, NOW)

    settings.harvest_gap_min = 0
    with Database(settings.database_url) as db:
        assert schedule.why_not(db, settings, NOW) is None


def test_by_default_the_schedule_skips_one_look_after_a_batch_before_it_starts_the_next(settings):
    """Twelve processes an hour for two or three acts each was the cost of no gap."""
    with Database(settings.database_url) as db:
        db.harvest_set(control.LAST_BATCH, control.iso(NOW - timedelta(minutes=3)))
        assert schedule.why_not(db, settings, NOW) == "odstęp między przebiegami"
        db.harvest_set(control.LAST_BATCH, control.iso(NOW - timedelta(minutes=6)))
        assert schedule.why_not(db, settings, NOW) != "odstęp między przebiegami"


def test_the_status_line_says_what_has_to_change_when_no_time_can_be_given(settings):
    with Database(settings.database_url) as db:
        control.set_paused(db, True)
        assert schedule.next_batch(db, settings, NOW) == "po wznowieniu"
        control.set_paused(db, False)
        assert "najbliższym sprawdzeniu" in schedule.next_batch(db, settings, NOW)
