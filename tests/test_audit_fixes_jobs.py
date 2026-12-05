"""Fixes from the 2026-10-17 audit that concern how jobs are claimed, closed and resumed."""

from __future__ import annotations

import pytest

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from helpers.acts import store


@pytest.fixture
def settings(tmp_path):
    made = Settings(root=tmp_path)
    made.ensure_dirs()
    with Database(made.database_url) as db:
        store(db)
    return made


RELOAD = "wczytanie całej biblioteki od nowa"


def test_a_sweep_of_the_library_waits_for_work_on_a_single_act_and_the_other_way_round(settings):
    """`import_lock` keeps them apart only inside one server; with three servers
    on one database a reload and an import of act X both rewrote X."""
    with Database(settings.database_url) as db:
        single = db.claim_run("DU/1992/86", "DU/1992/86", None, target="DU/1992/86",
                              kind="update", job="import")
        assert single.started
        blocked = db.claim_run(RELOAD, None, None, target=RELOAD, kind="update",
                               job="wczytaj_wszystko")
        assert not blocked.started and blocked.run_id == single.run_id
        db.finish_run(single.run_id, "ok")

        sweep = db.claim_run(RELOAD, None, None, target=RELOAD, kind="update",
                             job="wczytaj_wszystko")
        assert sweep.started
        again = db.claim_run("DU/1992/86", "DU/1992/86", None, target="DU/1992/86",
                             kind="update", job="import")
        assert not again.started and again.run_id == sweep.run_id
        # The modules panel touches no act and is neither held back nor holds back.
        modules_run = db.claim_run("moduły", None, None, target="moduły", kind="update",
                                   job="moduly")
        assert modules_run.started
        db.finish_run(modules_run.run_id, "ok")
        # Another sweep is a different question with a target of its own.
        other = db.claim_run("wszystkie akty", None, None, target="wszystkie akty",
                             kind="update", job="sprawdz")
        assert other.started
        db.finish_run(other.run_id, "ok")
        db.finish_run(sweep.run_id, "ok")


def test_closing_a_run_keeps_what_others_wrote_to_it_meanwhile(settings):
    """`finish_run(stats=…)` used to replace the whole text: the notes of the
    form, the link to the run that took it over and the schedule's mark were lost."""
    with Database(settings.database_url) as db:
        run_id = db.start_run("DU/1992/86", None, None, kind="update", job="import")
        db.merge_run_stats(run_id, {"harmonogram": True, "wznowione z": 3, "x": 1})
        db.finish_run(run_id, "ok", stats={"x": 2, "etapy": []})
        import json
        stats = json.loads(db.get_run(run_id)["stats_json"])
    assert stats == {"harmonogram": True, "wznowione z": 3, "x": 2, "etapy": []}


def test_a_thread_whose_accounting_raises_still_closes_the_run(settings):
    from polish_law_toolkit.jobs import runner

    with Database(settings.database_url) as db:
        run_id = db.start_run("DU/1992/86", None, None, kind="update", job="import")

    def broken():
        raise RuntimeError("baza padła")

    runner._closing_on_failure(settings, run_id, broken)

    with Database(settings.database_url) as db:
        row = db.get_run(run_id)
    assert row["status"] == "error" and "baza padła" in row["error"]


def test_a_run_that_waits_in_the_queue_carries_what_it_was_asked_for(settings, monkeypatch):
    """Written when the job is started, not when its body begins: a run that
    stood in the queue at a restart had no options and was dropped."""
    from polish_law_toolkit.jobs import runner
    from polish_law_toolkit.jobs.acts import whole

    monkeypatch.setattr(runner, "start", lambda *a, **kw: None)
    with Database(settings.database_url) as db:
        run_id = db.start_run("DU/1992/86", None, None, kind="full", job="import")
    whole.start_full_import_job(settings, run_id, "DU/1992/86", refresh=True)

    with Database(settings.database_url) as db:
        import json
        stats = json.loads(db.get_run(run_id)["stats_json"])
    assert stats["opcje"]["refresh"] is True


def test_a_sweep_cut_short_by_a_restart_is_not_counted_as_finished_but_a_stopped_one_is(settings):
    with Database(settings.database_url) as db:
        interrupted = db.start_run("sprawdzenie", None, None, kind="update",
                                   job="sprawdz_ujednolicone")
        db.finish_run(interrupted, "error",
                      error="Przerwano: serwer został zrestartowany w trakcie importu.")
        assert db.last_finished_unified_run() is None
        stopped = db.start_run("sprawdzenie", None, None, kind="update",
                               job="sprawdz_ujednolicone")
        db.finish_run(stopped, "stopped")
        assert db.last_finished_unified_run()["id"] == stopped


def test_the_metadata_kept_on_an_act_is_used_without_asking_the_api():
    from polish_law_toolkit.reprocess import _stored_metadata

    assert _stored_metadata({"metadata_json": '{"ELI": "DU/1/1"}'}) == {"ELI": "DU/1/1"}
    assert _stored_metadata({"metadata_json": None}) is None
    assert _stored_metadata({"metadata_json": "not json"}) is None
    assert _stored_metadata({}) is None


def test_a_schedule_that_cannot_start_its_sweep_releases_the_claim(settings, monkeypatch):
    from polish_law_toolkit.modules.unified import jobs, schedule

    monkeypatch.setattr(schedule, "schedule_state", lambda *a, **kw: type(
        "S", (), {"enabled": True, "overdue": True})())

    def refuse(*a, **kw):
        raise RuntimeError("nie da się wystartować")

    monkeypatch.setattr(jobs, "start_check_job", refuse)
    with pytest.raises(RuntimeError):
        schedule.tick(settings)
    with Database(settings.database_url) as db:
        assert db.running_run_for_target(jobs.LIBRARY_TARGET, None) is None
