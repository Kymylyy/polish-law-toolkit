"""Background import jobs must never leave a run stuck at 'running'."""

import json
import threading
import time

import pytest

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit import jobs
# Patch where a name is *defined*, not where it is re-exported.  `_run`
# builds the client, so `EliClient` belongs to `runner`; a job's own
# collaborators belong to the module in `jobs.acts` that runs that job -
# `whole`, `documents`, `derived` - which is why those are named here rather
# than the package they are re-exported from.
from polish_law_toolkit.jobs import acts as job_acts
from polish_law_toolkit.jobs import runner as job_runner
from helpers.acts import META, store


@pytest.fixture
def settings(tmp_path):
    s = Settings(root=tmp_path)
    s.ensure_dirs()
    return s


def test_a_crashing_job_body_still_finishes_the_run(settings):
    with Database(settings.database_url) as db:
        run_id = db.start_run("DU/1992/86", "DU/1992/86", None, kind="history")

    def body(db, client):
        raise RuntimeError("boom")

    jobs._run(settings, run_id, body)

    with Database(settings.database_url) as db:
        run = db.get_run(run_id)
    assert run["status"] == "error"
    assert "boom" in run["error"]


def test_a_job_body_whose_sql_failed_still_finishes_the_run(settings):
    """After a failed statement PostgreSQL refuses every other on the same
    connection until it is rolled back - `finish_run` included - so a body that
    died on the database would otherwise leave its run at "running" for good,
    which is exactly what this feature exists to prevent."""
    with Database(settings.database_url) as db:
        run_id = db.start_run("DU/1992/86", "DU/1992/86", None, kind="history")

    def body(db, client):
        db.conn.execute("INSERT INTO acts (eli) VALUES (NULL)")    # violates NOT NULL

    jobs._run(settings, run_id, body)

    with Database(settings.database_url) as db:
        run = db.get_run(run_id)
    assert run["status"] == "error"
    assert "NotNullViolation" in run["error"]


def test_the_server_side_sessions_of_a_killed_job_are_ended_by_its_name(settings):
    with Database(settings.database_url) as db:
        run_id = db.start_run("DU/1992/86", "DU/1992/86", None, kind="history")
        child = Database(settings.database_url)
        try:
            child.name_session(db.run_session_name(run_id))
            assert db.end_backends_of_run(run_id) == 1
            # The server ends a session a moment after it is told to.
            for _ in range(50):
                if db.end_backends_of_run(run_id) == 0:
                    break
                time.sleep(0.1)
            else:
                raise AssertionError("the session is still there")
        finally:
            child.close()


# ---------------------------------------------- reading what amendments say

#: The act under test, plus the one amending act its metadata lists.
INSTRUCTION_META = dict(META, references={
    "Akty zmieniające": [
        {"id": "DU/2021/3", "date": "2021-06-01", "title": "Ustawa zmieniająca"},
    ],
})


class StubClient:
    """Answers metadata; every download fails, which is a *recorded* gap."""

    def __init__(self, metadata=INSTRUCTION_META):
        self.metadata = metadata

    def act_metadata(self, act):
        return self.metadata

    def renditions(self, act, metadata):
        return []


def _figures(run) -> dict:
    return json.loads(run["stats_json"] or "{}")


@pytest.mark.unified
def test_a_full_import_job_does_not_deadlock_on_its_own_lock(settings, monkeypatch):
    """A job body must not take `import_lock` again: `_run` already holds it.

    `threading.Lock` is not reentrant, so a body that reached for it a second
    time stopped there for good - holding the lock, leaving its run at "w toku"
    and queueing every later job behind it for ever.  On screen that looked
    like two downloaders working on the same act at once, which is how it was
    found.
    """
    from polish_law_toolkit.full_import import FullResult, StageResult

    def import_everything(reference, client, db, *, on_stage=None, on_result=None,
                          refresh=False, **kw):
        stage = StageResult("ujednolicony", "ok")
        if on_stage:
            on_stage(stage.name, stage.label)
        if on_result:
            on_result(stage)
        return FullResult(requested=reference, eli="DU/1992/86", act_id=None,
                          stages=[stage])

    monkeypatch.setattr(job_acts.whole, "import_everything", import_everything)
    with Database(settings.database_url) as db:
        run_id = db.start_run("DU/1992/86", None, None, kind="full")

    before = set(threading.enumerate())
    jobs.start_full_import_job(settings, run_id, "DU/1992/86")
    for thread in set(threading.enumerate()) - before:
        thread.join(timeout=30)
        assert not thread.is_alive(), "zadanie zakleszczyło się na `import_lock`"

    with Database(settings.database_url) as db:
        assert db.get_run(run_id)["status"] == "ok"
        assert db.running_runs() == []


def test_the_reload_all_job_counts_an_act_that_stored_no_text_as_failed(
        settings, monkeypatch):
    """The same rule, act by act: nothing red, but nothing stored either."""
    from polish_law_toolkit.full_import import FullResult, StageResult

    def import_everything(reference, client, db, *, on_stage=None, on_result=None,
                          on_resolved=None, refresh=False, **kw):
        return FullResult(requested=reference, eli=reference,
                          stages=[StageResult("eli", "ok"),
                                  StageResult("teksty-jednolite", "pominięty")])

    _inline_threads(monkeypatch)
    monkeypatch.setattr(job_runner, "EliClient", lambda _settings: StubClient())
    monkeypatch.setattr(job_acts.whole, "import_everything", import_everything)
    with Database(settings.database_url) as db:
        store(db)
        run_id = db.start_run("wszystkie akty", None, None, kind="update")
    jobs.start_reload_all_job(settings, run_id)
    with Database(settings.database_url) as db:
        assert _figures(db.get_run(run_id))["aktów z błędem"] == 1


def _inline_threads(monkeypatch):
    """Run a job's body on this thread, so a test sees it finish.

    `jobs.acts` is a package, and each module in it imports `threading` for
    itself, so there is no one attribute to patch - hence `threading` itself,
    which every one of them is looking at.
    """
    monkeypatch.setattr(
        threading, "Thread",
        lambda target, daemon=None: type("T", (), {"start": lambda _self: target()})(),
    )


@pytest.mark.unified
def test_a_full_import_asked_for_by_an_announcement_links_its_progress_to_the_act(
        settings, monkeypatch):
    """`DU/2020/10` is an obwieszczenie; the act it publishes is stored under
    `DU/1992/86`.  Looking the request up as written found nothing, so every
    progress line - and the finished run - went out with no act on it."""
    from polish_law_toolkit.full_import import FullResult, StageResult

    def import_everything(reference, client, db, *, on_stage=None, on_result=None,
                          on_resolved=None, refresh=False):
        on_resolved("DU/1992/86")
        stage = StageResult("ujednolicony", "ok")
        on_stage(stage.name, stage.label)
        on_result(stage)
        return FullResult(requested=reference, eli="DU/1992/86",
                          act_id=db.get_act("DU/1992/86")["id"], stages=[stage])

    _inline_threads(monkeypatch)
    monkeypatch.setattr(job_runner, "EliClient", lambda _settings: StubClient())
    monkeypatch.setattr(job_acts.whole, "import_everything", import_everything)
    with Database(settings.database_url) as db:
        act_id, _t, _n = store(db)
        run_id = db.start_run("DU/2020/10", None, None, kind="full")
    jobs.start_full_import_job(settings, run_id, "DU/2020/10")
    with Database(settings.database_url) as db:
        run = db.get_run(run_id)
    assert run["status"] == "ok"
    assert run["act_id"] == act_id
    assert run["eli"] == "DU/1992/86"


def test_the_unified_text_job_bypasses_the_download_cache(settings, monkeypatch):
    """The act's own `U` is republished under the same file name after every
    amendment, and the cache is keyed by that name - so "pobierz od nowa"
    without `refresh` re-parsed the copy on disk and never saw the new text."""
    from polish_law_toolkit.modules.unified import jobs as unified_jobs

    seen: list[dict] = []

    def import_act(reference, client, db, **kw):
        seen.append(kw)
        return {"error": "nie ma", "failed_stage": "download"}

    _inline_threads(monkeypatch)
    monkeypatch.setattr(job_runner, "EliClient", lambda _settings: StubClient())
    monkeypatch.setattr(unified_jobs, "import_act", import_act)
    with Database(settings.database_url) as db:
        act_id, _t, _n = store(db)
        run_id = db.start_run("DU/1992/86", None, None, kind="update", act_id=act_id)
    jobs.start_unified_job(settings, run_id, "DU/1992/86")
    assert seen and seen[0]["refresh"] is True
    with Database(settings.database_url) as db:
        assert db.get_run(run_id)["status"] == "error"


# ------------------------------------------ reloading the whole library

OTHER = dict(META, ELI="DU/2000/1", year=2000, pos=1,
            displayAddress="Dz.U. 2000 nr 1 poz. 1", title="Inna ustawa")


@pytest.mark.unified
def test_the_reload_all_job_refetches_every_act_with_refresh(settings, monkeypatch):
    """`wczytaj_wszystko` is `import --refresh`, run over every act on file."""
    from polish_law_toolkit.full_import import FullResult, StageResult

    seen: list[tuple[str, bool]] = []

    def import_everything(reference, client, db, *, on_stage=None, on_result=None,
                          on_resolved=None, refresh=False, **kw):
        seen.append((reference, refresh))
        stage = StageResult("ujednolicony", "ok")
        if on_stage:
            on_stage(stage.name, stage.label)
        return FullResult(requested=reference, eli=reference, stages=[stage])

    _inline_threads(monkeypatch)
    monkeypatch.setattr(job_runner, "EliClient", lambda _settings: StubClient())
    monkeypatch.setattr(job_acts.whole, "import_everything", import_everything)
    with Database(settings.database_url) as db:
        store(db)
        db.upsert_act(OTHER)
        db.conn.commit()
        run_id = db.start_run("wszystkie akty", None, None, kind="update")

    jobs.start_reload_all_job(settings, run_id, variant="wczytaj wszystko od nowa")

    assert set(seen) == {("DU/1992/86", True), ("DU/2000/1", True)}
    with Database(settings.database_url) as db:
        run = db.get_run(run_id)
    assert run["status"] == "ok", run["error"]
    figures = _figures(run)
    assert figures["aktów"] == 2
    assert figures["aktów z błędem"] == 0
    assert figures["variant"] == "wczytaj wszystko od nowa"


@pytest.mark.unified
def test_the_reload_all_job_keeps_going_after_one_acts_failure(settings, monkeypatch):
    from polish_law_toolkit.full_import import FullResult, StageResult

    def import_everything(reference, client, db, *, on_stage=None, on_result=None,
                          on_resolved=None, refresh=False, **kw):
        if reference == "DU/1992/86":
            return FullResult(requested=reference, eli=reference,
                              error="API odmówiła")
        stage = StageResult("ujednolicony", "ok")
        return FullResult(requested=reference, eli=reference, stages=[stage])

    _inline_threads(monkeypatch)
    monkeypatch.setattr(job_runner, "EliClient", lambda _settings: StubClient())
    monkeypatch.setattr(job_acts.whole, "import_everything", import_everything)
    with Database(settings.database_url) as db:
        store(db)
        db.upsert_act(OTHER)
        db.conn.commit()
        run_id = db.start_run("wszystkie akty", None, None, kind="update")

    jobs.start_reload_all_job(settings, run_id)

    with Database(settings.database_url) as db:
        run = db.get_run(run_id)
    # One act's failure is recorded, not fatal to the sweep as a whole.
    assert run["status"] == "ok", run["error"]
    figures = _figures(run)
    assert figures["aktów z błędem"] == 1


def test_the_reload_all_job_with_nothing_imported_says_so(settings, monkeypatch):
    _inline_threads(monkeypatch)
    monkeypatch.setattr(job_runner, "EliClient", lambda _settings: StubClient())
    with Database(settings.database_url) as db:
        run_id = db.start_run("wszystkie akty", None, None, kind="update")

    jobs.start_reload_all_job(settings, run_id)

    with Database(settings.database_url) as db:
        run = db.get_run(run_id)
    assert run["status"] == "ok"
    assert _figures(run)["note"] == "nie ma czego wczytywać"


@pytest.mark.unified
def test_updating_every_act_does_not_refetch_and_keeps_a_journal(settings, monkeypatch):
    """The update is the reload with the cache honoured, and the run says,
    line by line and with the time each took, what it did to which act."""
    from polish_law_toolkit.full_import import FullResult, StageResult

    seen: list[tuple[str, bool]] = []

    def import_everything(reference, client, db, *, on_stage=None, on_result=None,
                          on_resolved=None, refresh=False, **kw):
        seen.append((reference, refresh))
        stage = StageResult("ujednolicony", "ok", seconds=1.5)
        if on_stage:
            on_stage(stage.name, stage.label)
        if on_result:
            on_result(stage)
        return FullResult(requested=reference, eli=reference, stages=[stage])

    _inline_threads(monkeypatch)
    monkeypatch.setattr(job_runner, "EliClient", lambda _settings: StubClient())
    monkeypatch.setattr(job_acts.whole, "import_everything", import_everything)
    with Database(settings.database_url) as db:
        store(db)
        db.conn.commit()
        run_id = db.start_run("wszystkie akty", None, None, kind="update")

    jobs.start_reload_all_job(settings, run_id, refresh=False,
                              variant="zaktualizuj wszystkie akty")

    assert seen == [("DU/1992/86", False)]
    with Database(settings.database_url) as db:
        run = db.get_run(run_id)
    journal = _figures(run)["dziennik"]
    texts = [line["tekst"] for line in journal]
    assert any("tylko to, co nowe" in t for t in texts)
    assert any("1.5 s" in t for t in texts)
    assert any(t.startswith("Koniec: 1 aktów") for t in texts)


# ------------------------------------------------ taking up what a restart cut short


def _interrupted_run(db, *, job, requested, stats):
    """A run the previous process left at 'running', as the sweep would find it."""
    from polish_law_toolkit import jobs as _jobs

    claim = db.claim_run(requested, None, None, kind="update", job=job,
                         target=_jobs.target_of(requested) if requested else _jobs.RELOAD_LIBRARY)
    db.merge_run_stats(claim.run_id, stats)
    return claim.run_id


@pytest.mark.unified
def test_a_resumed_import_does_only_the_stages_the_interrupted_one_had_not_finished(
        settings, monkeypatch):
    from polish_law_toolkit.full_import import FullResult, StageResult, stage_names

    seen: list = []

    def import_everything(reference, client, db, *, stages=None, on_stage=None,
                          on_result=None, on_resolved=None, refresh=False, **kw):
        seen.append(None if stages is None else list(stages))
        out = []
        for name in (stages if stages is not None else stage_names()):
            stage = StageResult(name, "ok")
            if on_result:
                on_result(stage)
            out.append(stage)
        return FullResult(requested=reference, eli=reference, stages=out)

    _inline_threads(monkeypatch)
    monkeypatch.setattr(job_runner, "EliClient", lambda _settings: StubClient())
    monkeypatch.setattr(job_acts.whole, "import_everything", import_everything)
    first = stage_names()[0]
    with Database(settings.database_url) as db:
        store(db)
        db.conn.commit()
        old = _interrupted_run(db, job="import", requested="DU/1992/86", stats={
            "opcje": {"refresh": False, "variant": None},
            "etapy": [{"nazwa": first, "etykieta": "Pierwszy", "stan": "ok",
                       "nota": "", "liczby": {}},
                      {"nazwa": "x", "etykieta": "Przerwany", "stan": "przerwane",
                       "nota": "", "liczby": {}}]})
        db.interrupt_running_runs()
        new = db.start_run("DU/1992/86", None, None, kind="update")

    jobs.start_full_import_job(settings, new, "DU/1992/86", resume_from=old)

    assert seen == [[n for n in stage_names() if n != first]] or len(stage_names()) == 1
    with Database(settings.database_url) as db:
        run = db.get_run(new)
    assert run["status"] == "ok", run["error"]
    figures = _figures(run)
    assert figures["etapy"][0]["nazwa"] == first          # carried over
    assert any("Wznowienie" in line["tekst"] for line in figures["dziennik"])


@pytest.mark.unified
def test_a_resumed_sweep_skips_the_acts_the_interrupted_one_finished(settings, monkeypatch):
    from polish_law_toolkit.full_import import FullResult, StageResult

    seen: list[str] = []

    def import_everything(reference, client, db, *, on_stage=None, on_result=None,
                          on_resolved=None, refresh=False, **kw):
        seen.append(reference)
        return FullResult(requested=reference, eli=reference,
                          stages=[StageResult("ujednolicony", "ok")])

    _inline_threads(monkeypatch)
    monkeypatch.setattr(job_runner, "EliClient", lambda _settings: StubClient())
    monkeypatch.setattr(job_acts.whole, "import_everything", import_everything)
    with Database(settings.database_url) as db:
        store(db)
        db.upsert_act(OTHER)
        db.conn.commit()
        old = _interrupted_run(db, job="wczytaj_wszystko", requested="", stats={
            "opcje": {"refresh": True, "variant": None},
            "akty": [{"akt": "Dz.U. 1992 nr 21 poz. 86", "eli": "DU/1992/86",
                      "etapy": [{"nazwa": "ujednolicony", "stan": "ok"}]}]})
        db.interrupt_running_runs()
        new = db.start_run("wszystkie akty", None, None, kind="update")

    jobs.start_reload_all_job(settings, new, resume_from=old)

    assert seen == ["DU/2000/1"]
    with Database(settings.database_url) as db:
        run = db.get_run(new)
    assert run["status"] == "ok", run["error"]
    assert _figures(run)["aktów"] == 2
    assert len(_figures(run)["akty"]) == 2
    # The whole plan stays on the finished run, for the report to show what
    # was ahead of a run that stopped.
    assert {a["eli"] for a in _figures(run)["plan"]} == {"DU/1992/86", "DU/2000/1"}


def test_the_next_start_continues_what_the_last_one_was_killed_in(settings, monkeypatch):
    from polish_law_toolkit.jobs import resume

    calls: list[tuple] = []
    monkeypatch.setattr(jobs, "start_full_import_job",
                        lambda s, run_id, ref, **kw: calls.append(("import", ref, kw)))
    with Database(settings.database_url) as db:
        old = _interrupted_run(db, job="import", requested="DU/1992/86", stats={
            "opcje": {"refresh": True, "variant": "v"}})
        old_unknown = _interrupted_run(db, job="import", requested="DU/2000/1", stats={})
        swept = db.interrupt_running_runs()
    assert set(swept) == {old, old_unknown}

    started = resume.resume_interrupted(settings, swept)

    # The run that did not write down what it was asked for cannot be asked again.
    assert len(started) == 1
    [(kind, ref, kw)] = calls
    assert (kind, ref) == ("import", "DU/1992/86")
    assert kw == {"refresh": True, "variant": "v", "resume_from": old}
    with Database(settings.database_url) as db:
        assert _figures(db.get_run(started[0]))["wznowione z"] == old


def test_a_job_the_restart_keeps_killing_is_not_resumed_for_ever(settings, monkeypatch):
    from polish_law_toolkit.jobs import resume

    calls: list = []
    monkeypatch.setattr(jobs, "start_full_import_job", lambda *a, **kw: calls.append(kw))
    with Database(settings.database_url) as db:
        old = _interrupted_run(db, job="import", requested="DU/1992/86", stats={
            "opcje": {"refresh": False}, "wznowienia": resume.MAX_RESUMES})
        swept = db.interrupt_running_runs()

    assert resume.resume_interrupted(settings, swept) == []
    assert calls == []
    with Database(settings.database_url) as db:
        assert "nie wznowiono" in _figures(db.get_run(old))


def test_a_sweep_over_picked_acts_imports_only_those_and_only_the_stages_asked_for(
        settings, monkeypatch):
    """The plan made on the act list: a few acts, brought to one step, rather
    than the whole library through every stage."""
    from polish_law_toolkit.full_import import FullResult, StageResult

    seen: list[tuple] = []

    def import_everything(reference, client, db, *, on_stage=None, on_result=None,
                          on_resolved=None, refresh=False, stages=None, **kw):
        seen.append((reference, refresh, stages))
        return FullResult(requested=reference, eli=reference,
                          stages=[StageResult("pierwszy", "ok")])

    _inline_threads(monkeypatch)
    monkeypatch.setattr(job_runner, "EliClient", lambda _settings: StubClient())
    monkeypatch.setattr(job_acts.whole, "import_everything", import_everything)
    with Database(settings.database_url) as db:
        store(db)
        db.upsert_act(OTHER)
        db.conn.commit()
        run_id = db.start_run("wybrane akty (1)", None, None, kind="update")

    jobs.start_reload_all_job(settings, run_id, refresh=False,
                              elis=["DU/2000/1", "DU/2099/9"], stages=["pierwszy"])

    # An address no longer on file is dropped, not imported afresh.
    assert seen == [("DU/2000/1", False, ["pierwszy"])]
    with Database(settings.database_url) as db:
        figures = _figures(db.get_run(run_id))
    assert [a["eli"] for a in figures["plan"]] == ["DU/2000/1"]
    # Written down with the rest, so a restart resumes the same plan.
    assert figures["opcje"]["elis"] == ["DU/2000/1", "DU/2099/9"]
    assert figures["opcje"]["stages"] == ["pierwszy"]


def test_a_resumed_plan_keeps_its_acts_and_its_stages(settings, monkeypatch):
    from polish_law_toolkit.jobs import resume

    calls: list[dict] = []
    monkeypatch.setattr(jobs, "start_reload_all_job",
                        lambda s, run_id, **kw: calls.append(kw))
    with Database(settings.database_url) as db:
        old = _interrupted_run(db, job="wczytaj_wszystko", requested="", stats={
            "opcje": {"refresh": False, "variant": "v",
                      "elis": ["DU/2000/1"], "stages": ["pierwszy"]}})
        swept = db.interrupt_running_runs()

    assert len(resume.resume_interrupted(settings, swept)) == 1
    [kw] = calls
    assert kw["elis"] == ["DU/2000/1"] and kw["stages"] == ["pierwszy"]
    assert kw["refresh"] is False


def test_a_sweep_asked_to_redo_older_work_reprocesses_each_act_after_its_import(
        settings, monkeypatch):
    from polish_law_toolkit import reprocess as reprocess_module
    from polish_law_toolkit.full_import import FullResult, StageResult

    redone: list[tuple] = []

    def import_everything(reference, client, db, **kw):
        return FullResult(requested=reference, eli=reference,
                          stages=[StageResult("pierwszy", "ok")])

    def reprocess_act(db, client, act_id, *, stages=None, only_stale=False, **kw):
        redone.append((act_id, tuple(stages), only_stale))
        return FullResult(requested="", stages=[StageResult("tekst", "ok")])

    _inline_threads(monkeypatch)
    monkeypatch.setattr(job_runner, "EliClient", lambda _settings: StubClient())
    monkeypatch.setattr(job_acts.whole, "import_everything", import_everything)
    monkeypatch.setattr(reprocess_module, "reprocess_act", reprocess_act)
    with Database(settings.database_url) as db:
        act_id, _text, _units = store(db)
        db.conn.commit()
        run_id = db.start_run("wybrane akty (1)", None, None, kind="update")

    jobs.start_reload_all_job(settings, run_id, refresh=False, elis=["DU/1992/86"],
                              reprocess=["tekst"])

    # Only what an older program made: never a re-run of everything.
    assert redone == [(act_id, ("tekst",), True)]
    with Database(settings.database_url) as db:
        figures = _figures(db.get_run(run_id))
    assert [e["nazwa"] for e in figures["akty"][0]["etapy"]] == ["pierwszy", "tekst"]
    assert figures["opcje"]["reprocess"] == ["tekst"]


def test_a_sweep_goes_on_to_the_next_act_when_one_raises_outside_the_stages(
        settings, monkeypatch):
    """An exception the stages' own guard does not cover (resolving the act,
    the database) used to end the whole sweep with an error, and a resume began
    at the same act and died again."""
    from polish_law_toolkit.full_import import FullResult, StageResult

    def import_everything(reference, client, db, *, on_stage=None, on_result=None,
                          on_resolved=None, refresh=False, **kw):
        if reference == "DU/1992/86":
            raise RuntimeError("baza padła")
        return FullResult(requested=reference, eli=reference,
                          stages=[StageResult("ujednolicony", "ok")])

    _inline_threads(monkeypatch)
    monkeypatch.setattr(job_runner, "EliClient", lambda _settings: StubClient())
    monkeypatch.setattr(job_acts.whole, "import_everything", import_everything)
    with Database(settings.database_url) as db:
        store(db)
        db.upsert_act(OTHER)
        db.conn.commit()
        run_id = db.start_run("wszystkie akty", None, None, kind="update")

    jobs.start_reload_all_job(settings, run_id)

    with Database(settings.database_url) as db:
        run = db.get_run(run_id)
    assert run["status"] == "ok", run["error"]
    figures = _figures(run)
    assert figures["aktów z błędem"] == 1
    assert len(figures["akty"]) == 2
    assert any("baza padła" in (a.get("error") or "") for a in figures["akty"])


def test_a_sweep_with_the_stages_narrowed_does_not_count_every_act_as_failed(
        settings, monkeypatch):
    """Without the text stage in the plan, "a text was stored" cannot be the
    verdict: every act would be counted as failed for a plan that never asked
    for one."""
    from polish_law_toolkit.full_import import FullResult, StageResult

    def import_everything(reference, client, db, *, on_stage=None, on_result=None,
                          on_resolved=None, refresh=False, **kw):
        return FullResult(requested=reference, eli=reference,
                          stages=[StageResult("liczenie", "ok")])

    _inline_threads(monkeypatch)
    monkeypatch.setattr(job_runner, "EliClient", lambda _settings: StubClient())
    monkeypatch.setattr(job_acts.whole, "import_everything", import_everything)
    with Database(settings.database_url) as db:
        store(db)
        run_id = db.start_run("wszystkie akty", None, None, kind="update")

    jobs.start_reload_all_job(settings, run_id, stages=("liczenie",))

    with Database(settings.database_url) as db:
        assert _figures(db.get_run(run_id))["aktów z błędem"] == 0


def test_a_session_of_the_same_run_number_in_another_database_is_not_this_runs(settings):
    import psycopg
    from psycopg.conninfo import make_conninfo

    with Database(settings.database_url) as db:
        run_id = db.start_run("DU/1992/86", "DU/1992/86", None, kind="history")
        db.conn.commit()
        # The server this connection really reached (the settings may hold a stand-in address).
        info = db.conn._raw.info
        base = make_conninfo(info.dsn, password=None, dbname=info.dbname)
        with psycopg.connect(base, autocommit=True) as admin:
            admin.execute("DROP DATABASE IF EXISTS sibling_of_the_run_db")
            admin.execute("CREATE DATABASE sibling_of_the_run_db")
        try:
            with psycopg.connect(make_conninfo(base, dbname="sibling_of_the_run_db"),
                                 application_name=db.run_session_name(run_id)):
                assert db.run_sessions([run_id]) == set()
                assert db.end_backends_of_run(run_id) == 0
        finally:
            with psycopg.connect(base, autocommit=True) as admin:
                admin.execute("DROP DATABASE IF EXISTS sibling_of_the_run_db WITH (FORCE)")
