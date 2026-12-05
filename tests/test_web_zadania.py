"""One page for everything that was asked for and has not happened yet.

The queue used to exist in four places and be legible in none: a strip that
named acts rather than jobs, `/importy/{id}` for one run if you knew its
number, a page of a module's own for its queue, and two tables on the front page
that were a poorer copy of all three.  Worse, all of them called a job queued
behind another "w toku", so three acts looked as though they were being fetched
at once when one was working and two were standing in line.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.web.app import create_app
from helpers.acts import store


@pytest.fixture
def act(tmp_path):
    s = Settings(root=tmp_path)
    s.ensure_dirs()
    with Database(s.database_url) as db:
        store(db)
    return s


def _claim(settings, job, *, working=False, requested="DU/1992/86", worker=None):
    with Database(settings.database_url) as db:
        row = db.get_act("DU/1992/86")
        claim = db.claim_run(requested, "DU/1992/86", None, kind="update",
                             act_id=row["id"] if requested == "DU/1992/86" else None,
                             job=job, target=requested)
        if working:
            db.mark_run_working(claim.run_id, worker)
        db.conn.commit()
        return claim.run_id


def test_a_job_behind_another_is_in_the_queue_not_in_progress(act):
    """The lie this page exists to stop telling.  Both rows are stored as
    'running' - only `working_since` separates them."""
    client = TestClient(create_app(act))
    _claim(act, "instrukcje", working=True, worker=1)
    _claim(act, "ujednolicony", requested="DU/2000/959")
    page = client.get("/zadania").text
    queue = page[page.index(">Potem"):]
    queue = queue.partition("Ostatnio zakończone")[0]       # the section, not the page under it
    assert "Pobieranie tekstu ujednoliconego" in queue
    assert "Odczytywanie instrukcji</h3>" not in queue     # not a card of the queue
    # And when it will start, which otherwise reads as a stuck job.
    assert "Ruszy sama, gdy skończy się" in queue


def test_the_queue_runs_oldest_first(act):
    client = TestClient(create_app(act))
    _claim(act, "instrukcje", working=True)
    first = _claim(act, "ujednolicony", requested="DU/2000/959")
    second = _claim(act, "pierwotny", requested="DU/2004/535")
    page = client.get("/zadania").text
    assert page.index(f"/importy/{first}") < page.index(f"/importy/{second}")


# ------------------------------------------------------------- stopping a job


def test_a_working_job_offers_to_be_stopped(act):
    """The button this page did not have, and the only reason it exists: until
    now the one way out of a two-hour sweep was restarting the server."""
    client = TestClient(create_app(act))
    run_id = _claim(act, "przetworz_wszystko", working=True)
    page = client.get("/zadania").text
    assert 'action="/zadania/%d/zatrzymaj"' % run_id in page
    assert "Przerwać to zadanie teraz" in page


def test_a_queued_job_says_something_truer(act):
    """It has done nothing, so it loses nothing, and the confirmation says so
    rather than warning about work that does not exist."""
    client = TestClient(create_app(act))
    _claim(act, "instrukcje", working=True)
    queued = _claim(act, "ujednolicony", requested="DU/2000/959")
    page = client.get("/zadania").text
    assert 'action="/zadania/%d/zatrzymaj"' % queued in page
    assert "Jeszcze nie ruszyło, więc nic nie przepadnie" in page


def test_stopping_a_queued_job_ends_it_in_the_request_and_frees_the_act(act):
    """Not "when the lock comes free" - that may be an hour.  And the act is
    claimable again at once, which is the whole point of stopping it."""
    client = TestClient(create_app(act))
    _claim(act, "instrukcje", working=True)
    queued = _claim(act, "ujednolicony", requested="DU/2000/959")

    reply = client.post(f"/zadania/{queued}/zatrzymaj", follow_redirects=False)
    assert reply.status_code == 303

    with Database(act.database_url) as db:
        run = db.get_run(queued)
        assert run["status"] == "stopped"
        assert run["working_since"] is None
        again = db.claim_run("DU/2000/959", None, None, kind="update",
                             job="ujednolicony", target="DU/2000/959")
    assert again.started


def test_stopping_a_working_job_kills_it_and_then_closes_the_row(act, monkeypatch):
    """In that order: `_detached` decides what happened by reading the row back,
    so a killed child must already be recorded as killed by the time it does."""
    from polish_law_toolkit.jobs import runner as job_runner

    killed: list[int] = []
    monkeypatch.setattr(job_runner, "kill", lambda run_id: killed.append(run_id))
    client = TestClient(create_app(act))
    run_id = _claim(act, "odtworz", working=True)

    assert client.post(f"/zadania/{run_id}/zatrzymaj",
                       follow_redirects=False).status_code == 303
    assert killed == [run_id]
    with Database(act.database_url) as db:
        assert db.get_run(run_id)["status"] == "stopped"


def test_without_the_model_module_a_propose_run_is_stopped_like_any_other(act, monkeypatch):
    """Suspending is the model module's (`jobs.suspend_job` comes from its
    descriptor).  An installation without it
    has nothing to suspend with, and the button must not fail."""
    from polish_law_toolkit import jobs, modules

    monkeypatch.setenv(modules.ENV, "unified")
    modules.reset()
    # Once asked for, a module's job stays on the package (`jobs.__getattr__`
    # keeps what it found); an installation without that module never had it.
    monkeypatch.delattr(jobs, "suspend_job", raising=False)
    try:
        client = TestClient(create_app(act))
        with Database(act.database_url) as db:
            run_id = db.start_run("DU/1992/86", "DU/1992/86", None, kind="propose",
                                  job="propose")
        assert client.post(f"/zadania/{run_id}/zatrzymaj",
                           follow_redirects=False).status_code == 303
        with Database(act.database_url) as db:
            assert db.get_run(run_id)["progress"] != "wstrzymywanie…"
    finally:
        monkeypatch.undo()
        modules.reset()


def test_stopping_a_run_that_already_finished_is_not_an_error(act):
    """Ordinary rather than exceptional: the queue is up to five seconds old,
    so a person can press a button naming a job that has since ended."""
    client = TestClient(create_app(act))
    run_id = _claim(act, "odtworz", working=True)
    with Database(act.database_url) as db:
        db.finish_run(run_id, "ok", stats={"wersji": 3})

    assert client.post(f"/zadania/{run_id}/zatrzymaj",
                       follow_redirects=False).status_code == 303
    with Database(act.database_url) as db:
        assert db.get_run(run_id)["status"] == "ok"


def test_stopping_a_run_that_does_not_exist_is_a_404(act):
    client = TestClient(create_app(act))
    assert client.post("/zadania/4242/zatrzymaj").status_code == 404


def test_a_stopped_run_reads_as_stopped_rather_than_failed(act):
    """It is not a failure: what it had already committed is still there."""
    client = TestClient(create_app(act))
    run_id = _claim(act, "odtworz", working=True)
    with Database(act.database_url) as db:
        db.stop_working_run(run_id)
    row = client.get("/zadania").text
    assert "zatrzymane" in row


def test_a_cancelled_model_run_no_longer_reads_as_a_failure(act):
    """An old bug, fixed by the same table: `cancelled` was rendered here as
    "nie udało się", which is the one thing it is not."""
    client = TestClient(create_app(act))
    with Database(act.database_url) as db:
        run_id = db.start_run("DU/1992/86", "DU/1992/86", None, kind="propose",
                              job="propose")
        db.finish_run(run_id, "cancelled")
    page = client.get("/zadania").text
    assert "anulowane" in page


def test_the_static_export_carries_no_buttons(act):
    """A rendered copy has no server to post to."""
    client = TestClient(create_app(act))
    _claim(act, "odtworz", working=True)
    page = client.get("/zadania?export=1").text
    assert "zatrzymaj" not in page or "/zatrzymaj" not in page


def test_the_run_page_offers_the_same_button(act):
    """It is where every job redirects, so it is the page somebody is already
    looking at when they change their mind."""
    client = TestClient(create_app(act))
    run_id = _claim(act, "odtworz", working=True)
    page = client.get(f"/importy/{run_id}").text
    assert f'action="/zadania/{run_id}/zatrzymaj"' in page


def test_a_stopped_run_page_stops_the_poller_and_says_why(act):
    """`importy.html` polls until the fragment stops saying "w toku", so a
    stopped run must not - and it must read as stopped, not as a raw status."""
    client = TestClient(create_app(act))
    run_id = _claim(act, "odtworz", working=True)
    with Database(act.database_url) as db:
        db.stop_working_run(run_id)
    page = client.get(f"/importy/{run_id}").text
    assert "zatrzymane" in page
    assert "Zadanie zatrzymano na żądanie" in page
    assert "w toku" not in page


# ------------------------------------------------------------- the wording


def test_two_queued_jobs_are_counted_with_a_plural_verb(act):
    """"2 w kolejce" had no noun; one form for every count needs the verb to
    agree as well - 2 zadania czekają, 5 zadań czeka."""
    client = TestClient(create_app(act))
    _claim(act, "instrukcje", working=True)
    _claim(act, "ujednolicony", requested="DU/2000/959")
    _claim(act, "pierwotny", requested="DU/2001/1")
    # Said by the strip on every other page; the queue itself shows no strip (it says the same
    # below, at length).
    assert "2 zadania czekają" in client.get("/stan").text
    assert 'id="statusbar"' not in client.get("/zadania").text


def test_a_failure_the_worker_recorded_in_english_is_shown_in_polish(act):
    """The recorded text is the exception as it came; the queue printed it as
    "ActIdError: Cannot parse act identifier …" to somebody who had typed an
    address.  The original stays in the tooltip."""
    client = TestClient(create_app(act))
    with Database(act.database_url) as db:
        run_id = db.start_run("xyz", None, None, kind="full", job="import")
        db.finish_run(run_id, "error",
                      error="ActIdError: Cannot parse act identifier 'xyz'. "
                            "Try e.g. 'Dz.U. 1992 nr 21 poz. 86'.")
        db.conn.commit()
    for page in (client.get("/zadania").text, client.get(f"/importy/{run_id}").text):
        assert "Nie rozpoznano adresu aktu „xyz”" in page
        assert ">ActIdError" not in page


def test_working_jobs_are_listed_in_the_order_of_their_places_without_naming_them(act):
    """The place a job holds ("worker 2", "cała kolejka") was the lock's own word; the page
    keeps the order it gives and leaves the word out."""
    client = TestClient(create_app(act))
    _claim(act, "instrukcje", working=True, worker=2)
    _claim(act, "ujednolicony", working=True, worker=1, requested="DU/2000/959")
    page = client.get("/zadania").text
    if "Odczytywanie instrukcji" not in page:
        pytest.skip("the job of reading instructions belongs to a module this copy has not")
    working = page.partition(">Potem")[0]
    assert working.index("Pobieranie tekstu ujednoliconego") < working.index("Odczytywanie instrukcji")
    assert "worker" not in working and "cała kolejka" not in working


def test_a_running_job_says_who_asked_for_it_and_when_in_local_time(act):
    client = TestClient(create_app(act))
    _claim(act, "instrukcje", working=True, worker=0)
    page = client.get("/zadania").text
    assert "Zlecone przez Ciebie, dziś o " in page
    assert "RĘCZNE" not in page and "AUTO<" not in page


def _stopped_import(settings, *, stats):
    """A run a person stopped: closed, with the account of what it had done."""
    import json
    with Database(settings.database_url) as db:
        row = db.get_act("DU/1992/86")
        run_id = db.start_run("DU/1992/86", "DU/1992/86", None, kind="update",
                              act_id=row["id"], job="import")
        db.merge_run_stats(run_id, stats)
        db.stop_working_run(run_id)
        return run_id


def test_a_stopped_import_can_be_taken_up_where_it_stopped(act, monkeypatch):
    from polish_law_toolkit import jobs
    calls = []
    monkeypatch.setattr(jobs, "start_full_import_job",
                        lambda s, run_id, ref, **kw: calls.append((run_id, ref, kw)))
    old = _stopped_import(act, stats={"opcje": {"refresh": False, "variant": "v"}})
    client = TestClient(create_app(act))

    assert "Wznów od miejsca przerwania" in client.get(f"/importy/{old}").text
    reply = client.post(f"/zadania/{old}/wznow", follow_redirects=False)

    [(new, ref, kw)] = calls
    assert reply.headers["location"] == f"/importy/{new}"
    assert (ref, kw["resume_from"]) == ("DU/1992/86", old)
    # Taken over once: the button is gone and a second click starts nothing.
    assert "Wznów od miejsca przerwania" not in client.get(f"/importy/{old}").text


def test_a_second_click_on_wznow_does_not_start_a_second_continuation(act, monkeypatch):
    from polish_law_toolkit import jobs
    calls = []
    monkeypatch.setattr(jobs, "start_full_import_job", lambda *a, **kw: calls.append(kw))
    old = _stopped_import(act, stats={"opcje": {"refresh": False}})
    client = TestClient(create_app(act))
    client.post(f"/zadania/{old}/wznow", follow_redirects=False)
    reply = client.post(f"/zadania/{old}/wznow", follow_redirects=False)
    assert len(calls) == 1
    assert reply.headers["location"] == f"/importy/{old}?wznow=nie"


def test_a_stopped_run_that_never_wrote_down_its_options_is_not_offered_a_resume(act):
    old = _stopped_import(act, stats={})
    client = TestClient(create_app(act))
    assert "Wznów od miejsca przerwania" not in client.get(f"/importy/{old}").text


def test_many_jobs_of_one_kind_waiting_are_folded_and_the_end_of_all_is_said(act):
    client = TestClient(create_app(act))
    _claim(act, "instrukcje", working=True)
    for n in range(3):
        _claim(act, "ujednolicony", requested=f"DU/2000/{n}")
    page = client.get("/zadania").text
    queue = page[page.index(">Potem"):].partition("Ostatnio zakończone")[0]
    assert "3× " in queue and "<details" in queue and queue.count("Szczegóły") == 3
    assert ">Potem <span" in page and "(3)" in page


def test_stopping_a_queued_job_takes_its_thread_out_of_the_line(act, monkeypatch):
    from polish_law_toolkit.jobs import runner

    gone = []
    monkeypatch.setattr(runner, "abandon", gone.append)
    client = TestClient(create_app(act))
    _claim(act, "instrukcje", working=True)
    waiting = _claim(act, "ujednolicony", requested="DU/2000/959")
    client.post(f"/zadania/{waiting}/zatrzymaj", follow_redirects=False)
    assert gone == [waiting]


# ------------------------------------------------- the run page and the overview


def _schedule_run(settings, job="kolejka_x", key="kolejka.pobieranie", *, working=False):
    """A run the way the schedule starts one: the plan's key, a plain string, in the figures."""
    with Database(settings.database_url) as db:
        claim = db.claim_run("unified", None, None, kind="update", job=job, target="unified")
        db.merge_run_stats(claim.run_id, {"plan": key, "harmonogram": True})
        if working:
            db.mark_run_working(claim.run_id, 1)
        db.conn.commit()
        return claim.run_id


def test_a_scheduled_run_does_not_show_the_letters_of_its_plan_as_sub_tasks(act):
    """`plan` holds a list of acts for a collective run and the plan's key for a
    scheduled one; the page walked the key letter by letter and listed "kolejka.pobieranie"
    as fourteen acts waiting, with the first of them "w toku"."""
    client = TestClient(create_app(act))
    run_id = _schedule_run(act, working=True)
    page = client.get(f"/importy/{run_id}").text
    assert "Podzadania" not in page
    assert "czeka na swoją kolej" not in page


def test_a_run_still_standing_in_the_queue_is_not_called_in_progress_on_its_own_page(act):
    client = TestClient(create_app(act))
    run_id = _schedule_run(act)
    page = client.get(f"/importy/{run_id}").text
    assert "Zadanie czeka na wolne miejsce" in page
    assert '<span class="badge warn">w toku</span>' not in page


def test_the_queue_page_points_to_the_schedule_and_lists_what_the_modules_keep_up(act):
    client = TestClient(create_app(act))
    page = client.get("/zadania").text
    assert 'href="/harmonogram"' in page
    assert "Co rusza samo i kiedy" in page
    assert "/harmonogram#plan-" in page


def _terminal_run(settings, db, *, minutes_ago=5):
    row = db.get_act("DU/1992/86")
    claim = db.claim_run("DU/1992/86", "DU/1992/86", None, kind="update", act_id=row["id"],
                         job="instrukcje", target="DU/1992/86")
    db.mark_run_working_in_this_process(claim.run_id)
    db.conn.execute(
        "UPDATE import_runs SET working_since = to_char(now() - make_interval(mins => %s), "
        "'YYYY-MM-DD\"T\"HH24:MI:SS') WHERE id = %s", (minutes_ago, claim.run_id))
    db.conn.commit()
    return claim.run_id


def test_a_terminal_command_that_died_is_not_shown_as_work_in_progress(act):
    """A command killed halfway left its row 'running', and every page said
    "w toku" about it until somebody went to stop it."""
    client = TestClient(create_app(act))
    with Database(act.database_url) as db:
        _terminal_run(act, db)
        db.name_session("koniec-procesu")          # the process and its session are gone
        db.conn.commit()
        strip = client.get("/stan").text

    assert "bez procesu" in strip and "nic się nie dzieje" in strip
    assert "w toku" not in strip


def test_a_terminal_command_still_holding_its_session_is_work_in_progress(act):
    client = TestClient(create_app(act))
    with Database(act.database_url) as db:
        _terminal_run(act, db)
        try:
            strip = client.get("/stan").text
        finally:
            # The session carries the run's name until the connection dies, and a
            # connection that goes back to the pool lives on: the next test that
            # sweeps "running" rows (`interrupt_running_runs`) would find the name
            # and leave its own run alone, believing a child still works on it.
            db.name_session("koniec-procesu")
            db.conn.commit()

    assert "Program pracuje" in strip and "bez procesu" not in strip


def test_a_module_saying_nothing_needs_attention_does_not_unsay_an_earlier_one(act, monkeypatch):
    """The second module's `attention: False` used to come back in through
    the merged keys and overwrite the first one's `True`."""
    from polish_law_toolkit import modules
    from polish_law_toolkit.web import status

    monkeypatch.setattr(modules, "loaded", lambda point: [
        lambda db, settings, probe: {"attention": True},
        lambda db, settings, probe: {"attention": False}] if point == "status" else [])
    with Database(act.database_url) as db:
        assert status.page_status(db, act)["attention"] is True


def test_the_page_does_not_explain_itself_in_paragraphs(act):
    """The page is named by its heading; what the badges mean is in their tooltips."""
    page = TestClient(create_app(act)).get("/zadania").text
    assert "<h1>Kolejka</h1>" in page
    assert "Plakietka" not in page and "Zadania w toku, oczekujące i zakończone" not in page


def test_runs_that_ended_the_same_way_one_after_another_are_one_line_with_a_count():
    from polish_law_toolkit.web.status import collapse_repeats
    same = dict(title="Pobieranie masowe", origin="auto", status="ok", error_text="", subject="")
    other = dict(same, status="error", error_text="Serwer ELI nie odpowiada.")
    rows = [dict(same, id=5), dict(same, id=4), dict(other, id=3), dict(same, id=2)]
    items = collapse_repeats(rows)
    assert [(i["run"]["id"], i["count"]) for i in items] == [(5, 2), (3, 1), (2, 1)]
    assert [m["id"] for m in items[0]["all"]] == [5, 4]


def test_a_failure_that_came_out_in_english_is_said_in_polish():
    from polish_law_toolkit.jobs import labels
    said = labels.run_error("Only 1 editorial unit(s) recognised - refusing to store a structure "
                            "this thin. The PDF layout is probably unsupported.")
    assert "rozpoznano tylko 1" in said and "editorial" not in said
    assert "PDF" in labels.run_error("Could not read the PDF: broken xref") and "Could not" not in \
        labels.run_error("Could not read the PDF: broken xref")


def test_a_job_name_is_not_printed_again_as_its_subject():
    from polish_law_toolkit.web.status import _subject_of
    assert _subject_of("pobieranie masowe") == "" and _subject_of("strony czekające na OCR") == ""
    assert _subject_of("Dz.U. 2023 poz. 1") == "Dz.U. 2023 poz. 1"
