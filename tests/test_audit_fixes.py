"""Fixes from the code audit of 2026-10-17 (badania/audyt-kodu-import-ui-akcje-2026-10-17.md).

One file for the small ones that have no better home: each test names the
behaviour that was wrong, and fails without the change beside it.
"""

from __future__ import annotations

import http.client

import pytest
from fastapi.testclient import TestClient

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.eli_client import EliClient
from polish_law_toolkit.web.app import create_app
from helpers.acts import store


@pytest.fixture
def settings(tmp_path):
    made = Settings(root=tmp_path)
    made.ensure_dirs()
    with Database(made.database_url) as db:
        store(db)
    return made


# ------------------------------------------------------------ the ELI client


def test_a_connection_cut_while_the_body_is_read_is_retried_not_raised_raw(
        tmp_path, monkeypatch):
    """`IncompleteRead` is an `HTTPException`, not an `OSError`: it used to skip
    the retries and leave the client as an exception no caller was written for."""
    calls: list[int] = []

    class Cut:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            calls.append(1)
            if len(calls) == 1:
                raise http.client.IncompleteRead(b"{", 10)
            return b"{}"

    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout: Cut())
    monkeypatch.setattr("time.sleep", lambda _s: None)
    client = EliClient(Settings(root=tmp_path, max_retries=3, backoff=1.0))

    assert client._request("https://example/x", "application/json") == b"{}"
    assert len(calls) == 2


# ----------------------------------------------------- writes from other sites


def test_a_form_posted_from_another_site_is_refused(settings):
    client = TestClient(create_app(settings), follow_redirects=False)
    reply = client.post("/zadania/1/zatrzymaj", headers={"Origin": "https://obca.example"})
    assert reply.status_code == 403
    reply = client.post("/zadania/1/zatrzymaj", headers={"Sec-Fetch-Site": "cross-site"})
    assert reply.status_code == 403


def test_a_form_posted_from_the_application_itself_is_let_through(settings):
    client = TestClient(create_app(settings), follow_redirects=False)
    reply = client.post("/zadania/1/zatrzymaj",
                        headers={"Origin": "http://testserver", "Host": "testserver"})
    assert reply.status_code != 403


# -------------------------------------------------- stopping a job elsewhere


def test_stopping_a_job_this_server_does_not_run_says_it_may_still_be_working(
        settings, monkeypatch):
    from polish_law_toolkit.jobs import runner as job_runner

    monkeypatch.setattr(job_runner, "kill", lambda run_id: False)
    client = TestClient(create_app(settings), follow_redirects=False)
    with Database(settings.database_url) as db:
        row = db.get_act("DU/1992/86")
        claim = db.claim_run("DU/1992/86", "DU/1992/86", None, kind="update",
                             act_id=row["id"], job="odtworz", target="DU/1992/86")
        db.mark_run_working(claim.run_id, None)
        db.conn.commit()

    reply = client.post(f"/zadania/{claim.run_id}/zatrzymaj")
    assert reply.status_code == 303
    assert reply.headers["location"] == "/zadania?bez_procesu=1"
    assert "w innym serwerze" in client.get("/zadania?bez_procesu=1").text


# ------------------------------------------------------ the update form


def test_an_update_form_that_names_nothing_is_refused_before_a_run_is_opened(settings):
    client = TestClient(create_app(settings), follow_redirects=False)
    reply = client.post("/act/DU/1992/86/aktualizuj", data={})
    assert reply.status_code == 400
    with Database(settings.database_url) as db:
        assert db.running_runs() == []


# ------------------------------------------- an `ok` run that left holes


def test_a_run_finished_ok_with_failed_stages_or_acts_says_so(settings):
    from polish_law_toolkit.web.status import describe_run

    base = {"status": "ok", "kind": "update", "job": "wszystko"}
    clean = describe_run({**base, "stats_json": "{}"})
    assert clean["holes"] == ""
    stages = describe_run({**base, "stats_json": '{"etapy nieudane": ["Instrukcje"]}'})
    assert "Instrukcje" in stages["holes"]
    acts = describe_run({**base, "stats_json": '{"aktów z błędem": 3}'})
    assert "3" in acts["holes"]
    failed = describe_run({"status": "error", "kind": "update", "job": "wszystko",
                           "stats_json": '{"aktów z błędem": 3}'})
    assert failed["holes"] == ""


# --------------------------------------------------------- the run's page


def test_the_page_of_a_run_tells_the_poller_how_it_ended_in_a_header(settings):
    client = TestClient(create_app(settings))
    with Database(settings.database_url) as db:
        run_id = db.start_run("DU/1992/86", "DU/1992/86", None, kind="update", job="import")
        db.finish_run(run_id, "ok")
    reply = client.get(f"/importy/{run_id}?fragment=1")
    assert reply.headers["X-Run-Status"] == "ok"


def test_a_resume_that_started_nothing_says_so_on_the_old_runs_page(settings):
    client = TestClient(create_app(settings))
    with Database(settings.database_url) as db:
        run_id = db.start_run("DU/1992/86", "DU/1992/86", None, kind="update", job="import")
        db.finish_run(run_id, "ok")
    page = client.get(f"/importy/{run_id}?wznow=nie").text
    assert "Nie wznowiono tego zadania" in page


# ------------------------------------------------------------- the empty start


def test_an_empty_library_opens_the_form_that_adds_an_act(tmp_path):
    made = Settings(root=tmp_path)
    made.ensure_dirs()
    page = TestClient(create_app(made)).get("/ujednolicone").text
    # The page no longer says in words that the library is empty; it opens the form.
    assert '<details class="dodaj-akt" open>' in page
