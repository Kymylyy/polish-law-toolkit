"""Jobs run in a child process now, so that they can be killed.

The seam this pins is narrow and load-bearing: a job description has to survive
JSON, the parent has to tell a killed child from a crashed one without trusting
an exit code, and a run stopped while it was still queued must never spawn
anything at all.  All of it is driven with a fake `Popen`, because the point is
the decision the parent makes, not the interpreter it starts; the one test that
really starts a child is marked, and exists only to prove the module can be run
as `__main__` at all.
"""

from __future__ import annotations

import dataclasses
import json
import subprocess
import sys
from pathlib import Path

import pytest

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.jobs import runner as job_runner
from polish_law_toolkit.jobs import worker


@pytest.fixture
def settings(tmp_path):
    s = Settings(root=tmp_path)
    s.ensure_dirs()
    return s


@pytest.fixture
def detached(monkeypatch):
    """Take the suite out of `IN_PROCESS`, since this file tests the other path."""
    monkeypatch.setattr(job_runner, "IN_PROCESS", False)


class FakePopen:
    """A child that does whatever the test says, and records being killed."""

    def __init__(self, *, code=0, err=b"", on_run=None):
        self.returncode = code
        self._err = err
        self._on_run = on_run
        self.killed = False
        self.payload = None
        self._handle = 0

    def communicate(self, payload=None):
        self.payload = payload
        if self._on_run is not None:
            self._on_run()
        return b"", self._err

    def kill(self):
        self.killed = True


def _spawns(monkeypatch, proc, seen=None):
    def fake(*args, **kwargs):
        if seen is not None:
            seen.append(args)
        return proc
    monkeypatch.setattr(subprocess, "Popen", fake)
    monkeypatch.setattr(job_runner, "_kill_with_us", lambda _p: None)


def _claim(settings, job="odtworz"):
    with Database(settings.database_url) as db:
        return db.start_run("DU/1992/86", "DU/1992/86", None, kind="update", job=job)


# ------------------------------------------------- the description crosses as JSON


#: The options a job cannot be built without.  Most of `worker._bodies()` is
#: built from `(settings, run_id, reference)` alone; the entries here are the
#: jobs that also name a second thing - which announcement, which amending act,
#: which stored edition - and it travels in `options` like everything else.
#: The list is not a count of jobs but of keyword-only arguments: every new job
#: that declares one belongs here, or its row of the test below fails on the
#: missing argument.  The ids need not exist - `build_body` only binds them, and
#: the database is not read until the body itself runs.
REQUIRED = {
    "obwieszczenie": {"announcement_eli": "DU/2000/959"},
    "instrukcje_akt": {"amendment_eli": "DU/2000/959"},
    "poprawki": {"text_type": "U", "file_name": "D19920086Lj.pdf"},
    "odcinek": {"base_text_id": 1},
    "sprawdz_odcinek": {"base_text_id": 1},
    "przetworz_tekst": {"text_id": 1},
    "paczka_import": {"name": "paczka.paczka.zip"},
}


@pytest.mark.parametrize("job", sorted(worker._bodies()))
def test_every_job_can_be_described_in_json(settings, job):
    """A job is `(name, run_id, reference, options)` and nothing else.

    The test that catches an option a future job takes which JSON cannot carry
    - a `Path`, a set, a dataclass - before it becomes a job that only fails
    once somebody presses the button.
    """
    describe = {"job": job, "run_id": 1, "reference": "DU/1992/86",
                "options": REQUIRED.get(job, {})}
    assert json.loads(json.dumps(describe)) == describe
    assert callable(worker.build_body(settings, describe))


def test_settings_survive_the_trip_and_do_not_come_from_the_environment(
        settings, monkeypatch):
    """The settings a run started under are the ones it must finish under.

    A child that read `os.environ` for itself would quietly pick up a change
    made from `/ustawienia` halfway through a two-hour job.
    """
    original = dataclasses.replace(settings, database_url="postgresql://sejm@host/z-biegu")
    monkeypatch.setenv("POLISH_LAW_TOOLKIT_DATABASE_URL", "postgresql://sejm@host/ze-srodowiska")
    rebuilt = worker.settings_from_dict(
        json.loads(json.dumps(worker.settings_as_dict(original))))
    assert rebuilt == original
    assert rebuilt.database_url == "postgresql://sejm@host/z-biegu"
    assert isinstance(rebuilt.root, Path)


def test_an_unknown_job_is_refused_rather_than_guessed(settings):
    with pytest.raises(KeyError):
        worker.build_body(settings, {"job": "nie-ma-takiego", "run_id": 1,
                                     "reference": "", "options": {}})


# ------------------------------------------------------------- what the parent does


def test_a_run_stopped_while_queued_never_spawns_anything(settings, detached,
                                                          monkeypatch):
    """The whole reason a queued run is closed in the request.

    Its thread may be an hour behind something else on `import_lock`; by the
    time it gets there the row is closed and the act may already be claimed by
    a fresh import, so starting the work would be doing it twice.
    """
    run_id = _claim(settings)
    with Database(settings.database_url) as db:
        assert db.stop_queued_run(run_id)
    seen: list = []
    _spawns(monkeypatch, FakePopen(), seen)

    job_runner._detached(settings, run_id,
                         {"job": "odtworz", "run_id": run_id,
                          "reference": "DU/1992/86", "options": {}})

    assert seen == []
    with Database(settings.database_url) as db:
        run = db.get_run(run_id)
    assert run["status"] == "stopped"
    assert run["working_since"] is None


def test_a_killed_child_leaves_the_row_stopped_with_its_figures_intact(
        settings, detached, monkeypatch):
    """What the job achieved before the kill is not the kill's to overwrite.

    `finish_run` replaces `stats_json` wholesale, which is why the stop path
    does not go through it - see `Database.stop_working_run`.
    """
    run_id = _claim(settings)
    with Database(settings.database_url) as db:
        db.merge_run_stats(run_id, {"akty": ["DU/1992/86"], "aktów": 1})

    def killed():
        # What `jobs.stop_job` does, in the order it does it: the row says
        # 'stopped' before the parent ever reads it back.
        with Database(settings.database_url) as db:
            db.stop_working_run(run_id)

    _spawns(monkeypatch, FakePopen(code=1, on_run=killed))
    job_runner._detached(settings, run_id,
                         {"job": "odtworz", "run_id": run_id,
                          "reference": "DU/1992/86", "options": {}})

    with Database(settings.database_url) as db:
        run = db.get_run(run_id)
    assert run["status"] == "stopped"
    stats = json.loads(run["stats_json"])
    assert stats["akty"] == ["DU/1992/86"]
    assert stats["aktów"] == 1


def test_a_child_that_dies_without_accounting_for_itself_is_an_error(
        settings, detached, monkeypatch):
    """And its stderr is the only account there is, so it is kept."""
    run_id = _claim(settings)
    _spawns(monkeypatch, FakePopen(code=1, err=b"Traceback\nImportError: nie ma\n"))
    job_runner._detached(settings, run_id,
                         {"job": "odtworz", "run_id": run_id,
                          "reference": "DU/1992/86", "options": {}})

    with Database(settings.database_url) as db:
        run = db.get_run(run_id)
    assert run["status"] == "error"
    assert "ImportError: nie ma" in run["error"]


def test_a_late_kill_does_not_overwrite_a_run_that_finished(settings, detached,
                                                            monkeypatch):
    """The button can be pressed a moment after the job ended - the queue page
    is up to five seconds old.  The run keeps its own verdict."""
    run_id = _claim(settings)

    def finished():
        with Database(settings.database_url) as db:
            db.finish_run(run_id, "ok", stats={"wersji": 3})

    _spawns(monkeypatch, FakePopen(on_run=finished))
    job_runner._detached(settings, run_id,
                         {"job": "odtworz", "run_id": run_id,
                          "reference": "DU/1992/86", "options": {}})
    with Database(settings.database_url) as db:
        assert not db.stop_working_run(run_id)
        run = db.get_run(run_id)
    assert run["status"] == "ok"


def test_killing_a_run_nobody_is_working_on_says_so(settings):
    assert job_runner.kill(4242) is False


def test_the_handle_is_dropped_once_the_child_is_gone(settings, detached,
                                                      monkeypatch):
    """Otherwise a later kill would reach through a stale handle."""
    run_id = _claim(settings)
    _spawns(monkeypatch, FakePopen())
    job_runner._detached(settings, run_id,
                         {"job": "odtworz", "run_id": run_id,
                          "reference": "DU/1992/86", "options": {}})
    assert run_id not in job_runner._children


# ---------------------------------------------------------------- really spawning


@pytest.mark.slow
def test_the_worker_runs_as_a_program(settings, postgres_for_the_suite):
    """The only test that starts a real child.

    It proves the two things no fake can: that `python -m polish_law_toolkit.jobs.worker`
    starts at all, and that the job description reaches it over stdin.  A job
    of the core's, so that a copy published without any module proves it too.
    """
    run_id = _claim(settings, job="przetworz")
    payload = json.dumps({
        "job": "przetworz", "run_id": run_id, "reference": "DU/1992/86",
        "options": {"variant": None},
        # The child cannot resolve the suite's placeholder address; it is given
        # the database the run made, which is what `Settings` carries to a
        # worker in the application too.
        "settings": {**worker.settings_as_dict(settings),
                     "database_url": postgres_for_the_suite.ensure()}}).encode("utf-8")
    proc = subprocess.run([sys.executable, "-m", "polish_law_toolkit.jobs.worker"],
                          input=payload, capture_output=True, timeout=300)
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    with Database(settings.database_url) as db:
        run = db.get_run(run_id)
    # The act was never imported, so the job's own first check ends it - which
    # is a finished run either way, and that is what is being proved.
    assert run["status"] != "running"


def test_a_job_that_reported_its_own_failure_is_not_called_torn(settings, detached,
                                                               monkeypatch):
    """An ordinary failure is a job that said what went wrong, not one that was
    cut in half.  Tidying after it would hang "przerwane" on a stage nothing
    had started - a false alarm on every act whose import simply did not work.
    """
    run_id = _claim(settings, job="odtworz")

    def reported():
        with Database(settings.database_url) as db:
            db.finish_run(run_id, "error", error="nie zaimportowano aktu")

    _spawns(monkeypatch, FakePopen(code=1, on_run=reported))
    job_runner._detached(settings, run_id,
                         {"job": "odtworz", "run_id": run_id,
                          "reference": "DU/1992/86", "options": {}})

    with Database(settings.database_url) as db:
        stats = json.loads(db.get_run(run_id)["stats_json"] or "{}")
    assert stats.get("etapy") is None


def test_a_child_that_could_not_be_spawned_leaves_no_run_stuck_working(
        settings, detached, monkeypatch):
    """Nobody else would ever close that row, and the act would stay claimed."""
    run_id = _claim(settings)

    def refuse(*args, **kwargs):
        raise OSError("brak pamięci na nowy proces")
    monkeypatch.setattr(subprocess, "Popen", refuse)

    job_runner._detached(settings, run_id,
                         {"job": "odtworz", "run_id": run_id,
                          "reference": "DU/1992/86", "options": {}})

    with Database(settings.database_url) as db:
        run = db.get_run(run_id)
    assert run["status"] == "error"
    assert "OSError" in run["error"]


def test_a_child_that_dies_without_a_word_keeps_the_figures_it_had_collected(
        settings, detached, monkeypatch):
    run_id = _claim(settings)
    with Database(settings.database_url) as db:
        db.merge_run_stats(run_id, {"aktów": 3})
    _spawns(monkeypatch, FakePopen(code=1, err=b"Killed\n"))

    job_runner._detached(settings, run_id,
                         {"job": "odtworz", "run_id": run_id,
                          "reference": "DU/1992/86", "options": {}})

    with Database(settings.database_url) as db:
        run = db.get_run(run_id)
    assert run["status"] == "error"
    assert json.loads(run["stats_json"])["aktów"] == 3


def test_stopping_a_job_closes_its_row_before_the_child_is_killed(
        settings, monkeypatch):
    """Otherwise `_detached` can read the row back as still running."""
    run_id = _claim(settings)
    seen = {}

    def kill(rid):
        with Database(settings.database_url) as db:
            seen["status"] = db.get_run(rid)["status"]
        return True
    monkeypatch.setattr(job_runner, "kill", kill)

    assert job_runner.stop_job(settings, run_id) is True
    assert seen["status"] == "stopped"
