"""The queue says how far each job is and when it and all the others will be done."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from polish_law_toolkit.web import estimate
from polish_law_toolkit.web.status import describe_run

NOW = datetime(2026, 10, 18, 12, 0, tzinfo=timezone.utc)


def stamp(minutes_ago):
    return (NOW - timedelta(minutes=minutes_ago)).isoformat()


def run(**kw):
    base = {"id": 1, "job": "wczytaj_wszystko", "kind": "update", "status": "running",
            "started_at": stamp(60), "working_since": stamp(60), "progress": "x",
            "stats_json": None, "worker": 1}
    return describe_run({**base, **kw})


def sweep(done, planned):
    return json.dumps({"plan": [{"eli": f"DU/2000/{n}"} for n in range(planned)],
                       "akty": [{"eli": f"DU/2000/{n}"} for n in range(done)]})


def test_a_sweep_over_acts_shows_a_percentage_from_the_acts_it_has_finished():
    postep = run(stats_json=sweep(3, 12))["postep"]
    assert (postep["done"], postep["total"], postep["percent"]) == (3, 12, 25)


def test_the_end_of_a_counting_job_is_extrapolated_from_the_pace_so_far():
    state = {"working": [run(stats_json=sweep(3, 12))], "queued": []}
    estimate.annotate(state, [], NOW)
    # 60 minutes for a quarter of the work: 180 more.
    assert state["working"][0]["eta"]["left"] == "3 h"
    assert state["eta_all"]["left"] == "3 h" and not state["eta_all"]["at_least"]


def test_a_job_that_has_not_finished_its_first_step_has_no_end_and_the_total_says_so():
    state = {"working": [run(stats_json=sweep(0, 12))], "queued": []}
    estimate.annotate(state, [], NOW)
    assert state["working"][0]["eta"] is None and state["eta_all"] is None


def test_a_waiting_job_is_taken_to_last_as_long_as_the_same_job_did_lately():
    done = {"job": "wczytaj_wszystko", "status": "ok",
            "started_at": stamp(500), "finished_at": stamp(440)}
    state = {"working": [run(stats_json=sweep(3, 12))],
             "queued": [run(id=2, working_since=None, progress=None, started_at=stamp(5))]}
    estimate.annotate(state, [done], NOW)
    assert state["queued"][0]["eta"]["left"] == "1 h"
    assert state["eta_all"]["left"] == "4 h" and not state["eta_all"]["at_least"]


def test_a_waiting_job_of_a_kind_never_run_before_makes_the_total_a_lower_bound():
    state = {"working": [run(stats_json=sweep(3, 12))],
             "queued": [run(id=2, job="inne", working_since=None, progress=None)]}
    estimate.annotate(state, [], NOW)
    assert state["queued"][0]["eta"] is None
    assert state["eta_all"]["at_least"] is True



def test_jobs_of_one_kind_waiting_three_times_or_more_are_folded_into_one_item_in_queue_order():
    from polish_law_toolkit.web.status import group_runs

    queue = [run(id=n, job="a", working_since=None, progress=None) for n in (1, 2)]
    queue += [run(id=n, job="b", working_since=None, progress=None) for n in (3, 4, 5)]
    queue += [run(id=6, job="a", working_since=None, progress=None)]
    items = group_runs(queue)
    assert [("group" in i, i["number"]) for i in items] == [(True, 1), (True, 3)]
    assert [m["number"] for m in items[0]["group"]] == [1, 2, 6]
    assert len(group_runs(queue[:2])) == 2


def test_a_batch_job_says_how_many_acts_it_covers_before_and_after_it_starts():
    from polish_law_toolkit.web.status import batch_of

    waiting = run(stats_json=json.dumps({"opcje": {"elis": ["a", "b", "c"]}}))
    assert waiting["batch"] == {"total": 3, "done": 0}
    assert run(stats_json=sweep(2, 5))["batch"] == {"total": 5, "done": 2}
    assert run(job="import", stats_json=None)["batch"] is None


def _waiting(job, run_id, priority=None, **kw):
    stats = {} if priority is None else {"stats_json": json.dumps({"priorytet": priority})}
    return run(id=run_id, job=job, working_since=None, progress=None, **stats, **kw)


def test_the_waiting_jobs_are_listed_in_the_order_the_lock_lets_them_in_with_the_reason_each_waits():
    from polish_law_toolkit.web import waiting

    shared_job = "import"
    whole_job = "wczytaj_wszystko"
    state = {"working": [run(id=1, job=shared_job, worker=1)],
             "queued": [_waiting(shared_job, 2), _waiting(whole_job, 3), _waiting(shared_job, 4, priority=0)]}
    waiting.explain(state, slots=2)
    # Urgent first, then the job that needs every place, then the single-act one.
    assert [r["id"] for r in state["queued"]] == [4, 3, 2]
    assert state["places"] == {"used": 1, "of": 2, "all_taken_by": None}
    assert state["queued"][0]["waits_for"] == []
    assert any("potrzebuje wszystkich miejsc" in why for why in state["queued"][1]["waits_for"])
    assert any("przed nim w kolejce 2" in why for why in state["queued"][2]["waits_for"])


def test_while_a_job_holds_every_place_each_waiting_job_says_so():
    from polish_law_toolkit.web import waiting

    state = {"working": [run(id=1, job="wczytaj_wszystko", worker=0)],
             "queued": [_waiting("import", 2)]}
    waiting.explain(state, slots=4)
    assert state["places"]["all_taken_by"] is not None
    assert "zajmuje wszystkie miejsca" in state["queued"][0]["waits_for"][0]


def test_a_job_over_the_whole_library_is_a_batch_job_before_it_has_counted_its_acts():
    assert run(job="wczytaj_wszystko")["batch"] == {"total": None, "done": 0}
    assert run(job="import")["batch"] is None


def test_jobs_that_run_side_by_side_are_not_added_end_to_end():
    from polish_law_toolkit.web import waiting

    done = {"job": "import", "status": "ok", "started_at": stamp(500), "finished_at": stamp(440)}
    working = [run(id=n, job="import", worker=n, stats_json=sweep(3, 12)) for n in (1, 2)]
    queued = [_waiting("import", 3), _waiting("import", 4)]
    state = {"working": working, "queued": queued}
    waiting.explain(state, slots=2)
    estimate.annotate(state, [done], NOW, slots=2)
    # Both places free in 3 h; the two waiting hours-long jobs then run together.
    assert state["eta_all"]["left"] == "4 h"
    state = {"working": [dict(w) for w in working], "queued": [_waiting("import", 3), _waiting("import", 4)]}
    waiting.explain(state, slots=1)
    estimate.annotate(state, [done], NOW, slots=1)
    assert state["eta_all"]["left"] == "5 h"


def test_a_whole_queue_job_waits_for_all_places_in_the_estimate():
    from polish_law_toolkit.web import waiting

    done = {"job": "wczytaj_wszystko", "status": "ok", "started_at": stamp(500), "finished_at": stamp(440)}
    state = {"working": [run(id=1, job="import", worker=1, stats_json=sweep(3, 12)),
                         run(id=2, job="import", worker=2, stats_json=sweep(6, 12))],
             "queued": [_waiting("wczytaj_wszystko", 3)]}
    waiting.explain(state, slots=2)
    estimate.annotate(state, [done], NOW, slots=2)
    # The slower place is free in 3 h, then the sweep takes an hour.
    assert state["queued"][0]["eta"]["left"] == "1 h" and state["eta_all"]["left"] == "4 h"


def test_a_modules_own_run_without_a_place_does_not_use_up_the_places():
    from polish_law_toolkit.web import waiting

    own = run(id=1, job="import", worker=None, stats_json=sweep(3, 12))
    state = {"working": [own], "queued": [_waiting("import", 2)]}
    waiting.explain(state, slots=1)
    assert state["places"]["used"] == 0 and state["queued"][0]["waits_for"] == []
