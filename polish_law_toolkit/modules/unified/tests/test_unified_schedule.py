"""The twice-a-day sweep: when the server starts one, and when it must not."""

from datetime import datetime, timedelta, timezone

import pytest

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.modules.unified import jobs, schedule

NOW = datetime(2026, 10, 3, 12, 0, tzinfo=timezone.utc)


priorities: list = []


@pytest.fixture(autouse=True)
def own_schedule(monkeypatch):
    """These are about this module's own timer, which another module's schedule would replace."""
    from polish_law_toolkit import modules

    monkeypatch.setattr(modules, "fetching_is_scheduled", lambda: False)


@pytest.fixture
def env(tmp_path, monkeypatch):
    settings = Settings(root=tmp_path, unified_check_hours=12)
    started: list[int] = []
    monkeypatch.setattr(jobs, "start_check_job",
                        lambda _settings, run_id, *a, **k: (started.append(run_id),
                                                            priorities.append(k.get("priority"))))
    with Database(settings.database_url) as db:
        yield settings, db, started


def _finished_sweep(db, hours_ago, status="ok"):
    stamp = (NOW - timedelta(hours=hours_ago)).isoformat(timespec="seconds")
    db.conn.execute(
        "INSERT INTO import_runs (requested, status, started_at, finished_at, kind, "
        "target, job) VALUES ('x', %s, %s, %s, 'update', %s, 'sprawdz_ujednolicone')",
        (status, stamp, stamp, jobs.LIBRARY_TARGET))
    db.conn.commit()


def test_the_scheduler_starts_a_check_when_the_last_one_is_older_than_the_interval(env):
    settings, db, started = env
    _finished_sweep(db, hours_ago=13)

    run_id = schedule.tick(settings, NOW)

    assert run_id is not None and started == [run_id]
    run = db.conn.execute("SELECT job, target, status FROM import_runs WHERE id = %s",
                          (run_id,)).fetchone()
    assert (run["job"], run["target"], run["status"]) == (
        "sprawdz_ujednolicone", jobs.LIBRARY_TARGET, "running")


def test_the_scheduler_does_nothing_while_the_last_check_is_fresh(env):
    settings, db, started = env
    _finished_sweep(db, hours_ago=3)

    assert schedule.tick(settings, NOW) is None
    assert started == []
    state = schedule.schedule_state(db, settings, NOW)
    assert not state.overdue and state.next_due == NOW + timedelta(hours=9)


def test_a_failed_sweep_still_counts_as_the_last_one(env):
    settings, db, started = env
    _finished_sweep(db, hours_ago=2, status="error")

    assert schedule.tick(settings, NOW) is None


def test_a_second_server_cannot_start_a_parallel_check(env):
    settings, db, started = env
    _finished_sweep(db, hours_ago=20)

    first = schedule.tick(settings, NOW)
    second = schedule.tick(settings, NOW)

    assert first is not None and second is None
    assert started == [first]


def test_a_library_never_swept_is_due_at_once_and_a_disabled_schedule_never_is(env):
    settings, db, started = env
    assert schedule.schedule_state(db, settings, NOW).overdue

    off = Settings(root=settings.root, unified_check_hours=0)
    assert schedule.tick(off, NOW) is None
    assert not schedule.schedule_state(db, off, NOW).enabled


def test_a_schedule_twice_the_interval_behind_is_called_late(env):
    settings, db, _ = env
    _finished_sweep(db, hours_ago=30)

    state = schedule.schedule_state(db, settings, NOW)

    assert state.overdue and state.late
    assert round(state.overdue_hours) == 18


def test_a_check_of_several_named_acts_does_not_count_as_a_library_pass(env):
    settings, db, started = env

    claim = jobs.claim(db, ["DU/1992/86", "DU/2004/535"])

    assert claim.started
    run = db.conn.execute("SELECT job, target FROM import_runs WHERE id = %s",
                          (claim.run_id,)).fetchone()
    assert run["target"] != jobs.LIBRARY_TARGET
    assert run["job"] != "sprawdz_ujednolicone"
    db.finish_run(claim.run_id, "ok")
    db.conn.commit()
    assert db.last_finished_unified_run() is None
    assert jobs.claim(db).started, "the library can still be claimed"


def test_a_scheduled_check_goes_to_the_front_of_the_queue(env):
    from polish_law_toolkit.jobs import runner

    settings, db, started = env
    _finished_sweep(db, hours_ago=13)
    priorities.clear()

    schedule.tick(settings, NOW)

    assert priorities == [runner.HIGH]


def test_run_now_that_cannot_start_the_sweep_leaves_the_library_free(env, monkeypatch):
    """The button on the schedule page claims as the timer does, and must let go as it does."""
    from polish_law_toolkit.modules.unified import plans

    settings, db, _started = env

    def broken(*_a, **_k):
        raise RuntimeError("nie ma wątku")

    monkeypatch.setattr(jobs, "start_check_job", broken)
    run_id, why = plans.start(settings, True)
    assert run_id is None and "nie ma wątku" in why
    assert db.running_run_for_target(jobs.LIBRARY_TARGET, None) is None
