"""A killed job must not leave a mess it does not admit to.

Three of the long jobs delete data and commit the deletion separately - the
reasons are in `versions/derive.py` and they are good ones - so stopping one
halfway leaves a *committed* hole: derived versions gone and not rebuilt,
`instruction_targets` emptied and not refilled, an identity chain pointing at
rows that no longer exist.  The promise this file pins is not that the hole can
be undone.  It is that the repairs which can be finished are finished, that the
act says on its own page which stage it was torn out of, and that no file is
left behind for nobody.

Everything here works on a hand-torn state.  No process is started: what is
being tested is what the parent does *after* one dies.
"""

from __future__ import annotations

import json

import pytest

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.jobs import aftermath
from helpers.acts import store


@pytest.fixture
def act(tmp_path):
    s = Settings(root=tmp_path)
    s.ensure_dirs()
    with Database(s.database_url) as db:
        store(db)
    return s


def _act_id(settings):
    with Database(settings.database_url) as db:
        return db.get_act("DU/1992/86")["id"]


def _killed(settings, job, *, stats=None, eli="DU/1992/86"):
    """A run in exactly the state `stop_job` leaves one: killed and closed."""
    with Database(settings.database_url) as db:
        run_id = db.start_run(eli, eli, None, kind="update", job=job,
                              act_id=_act_id(settings))
        if stats:
            db.merge_run_stats(run_id, stats)
        db.stop_working_run(run_id)
    return run_id


def _stages(settings, run_id):
    with Database(settings.database_url) as db:
        return {e["nazwa"]: e for e in
                json.loads(db.get_run(run_id)["stats_json"] or "{}").get("etapy", [])}


def test_a_reprocess_only_claims_the_stages_it_was_asked_for(act):
    """`przetworz` can be one stage or all of them, and the run's `job` says
    only "przetworz" - so a kill during a text-only re-parse must not put a
    "przerwane" card on the rebuild nobody asked for."""
    run_id = _killed(act, "przetworz", stats={"etapy zlecone": ["tekst"]})
    with Database(act.database_url) as db:
        aftermath.tidy(act, db, run_id)
    assert "odtworzone" not in _stages(act, run_id)


def test_a_job_with_no_stage_of_its_own_is_not_given_one(act):
    """The review bundle touches nothing and writes nothing to the act."""
    run_id = _killed(act, "pakiet")
    with Database(act.database_url) as db:
        aftermath.tidy(act, db, run_id)
    assert _stages(act, run_id) == {}


def test_a_model_run_is_left_alone(act):
    """It is suspended rather than killed, and its work is waiting elsewhere."""
    with Database(act.database_url) as db:
        run_id = db.start_run("DU/1992/86", "DU/1992/86", None, kind="propose",
                              job="propose", act_id=_act_id(act))
        db.finish_run(run_id, "suspended")
        aftermath.tidy(act, db, run_id)
        run = db.get_run(run_id)
    assert run["status"] == "suspended"
    assert _stages(act, run_id) == {}


def test_a_half_written_download_is_swept_up(act):
    folder = act.cache_dir / "DU" / "1992" / "86"
    folder.mkdir(parents=True)
    stray = folder / "D19920086Lj.pdf.part"
    stray.write_bytes(b"%PDF-po")
    whole = folder / "D19920086Lj.pdf"
    whole.write_bytes(b"%PDF-cale")

    run_id = _killed(act, "ujednolicony")
    with Database(act.database_url) as db:
        aftermath.tidy(act, db, run_id)
    assert not stray.exists()
    assert whole.exists()


def test_two_processes_downloading_one_file_do_not_share_a_temporary_name(tmp_path, monkeypatch):
    """A nowelizacja amending two acts is fetched by both when the queue runs
    them side by side.  With one shared `.part` name the second `replace` failed
    on a file the first had already moved into place."""
    import threading
    from polish_law_toolkit.config import Settings
    from polish_law_toolkit.eli_client import EliClient, TextRendition
    from polish_law_toolkit.ids import parse_act_id

    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    client = EliClient(settings)
    act = parse_act_id("DU/2024/852")
    rendition = TextRendition("O", "D20240852.pdf", "https://x/acts/DU/2024/852/text/O/D20240852.pdf")
    started, go = threading.Event(), threading.Event()

    def slow_request(url, accept):
        started.set()
        go.wait(5)
        return b"%PDF-calosc"

    monkeypatch.setattr(client, "_request", slow_request)
    errors = []

    def fetch():
        try:
            client.download(act, rendition)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=fetch) for _ in range(2)]
    for t in threads:
        t.start()
    started.wait(5)
    go.set()
    for t in threads:
        t.join(10)
    assert not errors
    assert client.cached(act, rendition)[0] == b"%PDF-calosc"



