"""Offline mode: jobs that go out to the network stay home, the others carry on."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from polish_law_toolkit import offline
from polish_law_toolkit.config import Settings, read_overrides, save_overrides
from polish_law_toolkit.db import Database
from polish_law_toolkit.jobs import runner
from polish_law_toolkit.plans import scheduler, spec
from polish_law_toolkit.web.app import create_app


@pytest.fixture
def settings(tmp_path):
    made = Settings(root=tmp_path)
    made.ensure_dirs()
    return made


def _claim(settings, job, reference):
    with Database(settings.database_url) as db:
        claim = db.claim_run(reference, None, None, kind="update", job=job, target=reference)
        db.conn.commit()
        return claim.run_id


def _status(settings, run_id):
    with Database(settings.database_url) as db:
        return db.get_run(run_id)


def test_a_fresh_installation_is_online(settings):
    assert not offline.is_offline(settings)


def test_the_stored_value_is_read_afresh_by_every_holder_of_the_settings(settings):
    other = Settings(root=settings.root)            # another server on the same data directory
    save_overrides(settings, {"offline": 1})

    assert offline.is_offline(other)
    save_overrides(settings, {"offline": 0})
    assert not offline.is_offline(other)


def test_the_core_and_the_modules_name_the_jobs_that_go_out(settings):
    assert {"import", "wczytaj_wszystko", "sprawdz_ujednolicone"} <= offline.network_jobs()
    # What works on stored texts is not held back.
    assert not {"przetworz", "przetworz_wszystko", "eksport_aktu", "odczytaj_ujednolicone"} & offline.network_jobs()


def test_a_job_that_goes_out_is_not_started_while_offline_and_says_why(settings, monkeypatch):
    save_overrides(settings, {"offline": 1})
    monkeypatch.setattr(runner, "IN_PROCESS", True)
    ran = []
    monkeypatch.setattr("polish_law_toolkit.jobs.worker.build_body",
                        lambda *a, **k: ran.append(1))
    run_id = _claim(settings, "import", "DU/1992/86")

    runner.start(settings, run_id, "import", "DU/1992/86")

    row = _status(settings, run_id)
    assert row["status"] == "cancelled" and "offline" in row["error"].lower()
    assert not ran
    # The target is free again: nothing is left claimed by a job that never ran.
    assert _claim(settings, "import", "DU/1992/86") != run_id


def test_a_job_on_stored_texts_still_runs_while_offline(settings, monkeypatch):
    save_overrides(settings, {"offline": 1})
    monkeypatch.setattr(runner, "IN_PROCESS", True)
    ran = []

    def body(db, client):
        ran.append(1)
        db.finish_run(run_id, "ok")

    monkeypatch.setattr("polish_law_toolkit.jobs.worker.build_body", lambda *a, **k: body)
    monkeypatch.setattr(runner, "EliClient", lambda _settings: None)
    run_id = _claim(settings, "przetworz", "DU/1992/86")

    runner.start(settings, run_id, "przetworz", "DU/1992/86")
    for thread in __import__("threading").enumerate():
        if thread.daemon and thread is not __import__("threading").current_thread():
            thread.join(10)

    assert ran and _status(settings, run_id)["status"] == "ok"


def test_a_job_that_stood_in_line_while_the_switch_went_on_is_declined_at_its_turn(settings):
    run_id = _claim(settings, "import", "DU/1992/86")
    save_overrides(settings, {"offline": 1})

    runner._run(settings, run_id, lambda db, client: pytest.fail("must not run"), "import")  # noqa: SLF001

    assert _status(settings, run_id)["status"] == "cancelled"


def test_a_request_is_refused_with_the_reason_while_offline(settings):
    from polish_law_toolkit.eli_client import EliClient

    save_overrides(settings, {"offline": 1})

    with pytest.raises(offline.OfflineError, match="offline"):
        EliClient(settings)._request("https://api.sejm.gov.pl/eli/", "application/json")  # noqa: SLF001


def test_the_schedule_does_not_start_a_plan_that_goes_out_while_offline(settings, monkeypatch):
    started = []
    plan = spec.Plan(key="x.net", title="x", detail="x", network=True,
                     tick=lambda s: started.append(1), every_s=0)
    local = spec.Plan(key="x.local", title="y", detail="y", tick=lambda s: started.append(2), every_s=0)
    monkeypatch.setattr(spec, "declared", lambda: [plan, local])
    save_overrides(settings, {"offline": 1})

    scheduler.tick(settings, throttle=False)
    assert started == [2]

    save_overrides(settings, {"offline": 0})
    scheduler.tick(settings, throttle=False)
    assert sorted(started) == [1, 2, 2]


def test_a_repetition_of_a_plan_that_goes_out_waits_and_says_why(settings):
    plan = spec.Plan(key="x.net", title="x", detail="x", network=True,
                     state=lambda db, s: spec.PlanState())
    assert scheduler._off_because(plan, settings) is None          # noqa: SLF001
    save_overrides(settings, {"offline": 1})
    assert "offline" in scheduler._off_because(plan, settings)     # noqa: SLF001


def test_the_page_switches_it_on_and_off_and_every_page_says_so(settings):
    client = TestClient(create_app(settings), follow_redirects=False)
    assert "tryb-offline" not in client.get("/ustawienia/kolejka").text

    answer = client.post("/ustawienia/kolejka/offline", data={"offline": "1"})

    assert answer.status_code == 303 and "zapisano=" in answer.headers["location"]
    assert read_overrides(settings) == {"offline": 1}
    page = client.get("/ustawienia/kolejka").text
    assert "tryb-offline" in page and "Wyłącz tryb offline" in page
    client.post("/ustawienia/kolejka/offline", data={"offline": "0"})
    assert "tryb-offline" not in client.get("/ustawienia/kolejka").text


def test_the_switch_cannot_be_changed_from_a_server_open_to_the_network(settings):
    client = TestClient(create_app(settings, host="0.0.0.0"), follow_redirects=False)

    assert client.post("/ustawienia/kolejka/offline", data={"offline": "1"}).status_code == 403
    assert not offline.is_offline(settings)


def test_the_switch_refuses_a_value_that_is_neither_on_nor_off(settings):
    client = TestClient(create_app(settings), follow_redirects=False)

    answer = client.post("/ustawienia/kolejka/offline", data={"offline": "może"})

    assert "blad=" in answer.headers["location"] and not offline.is_offline(settings)
