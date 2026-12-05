"""The queue's lock lets single-act jobs share it, and nothing else."""

from __future__ import annotations

import threading
import time

from polish_law_toolkit.config import Settings
from polish_law_toolkit.jobs import runner


def _run_in_thread(fn):
    t = threading.Thread(target=fn, daemon=True)
    t.start()
    return t


def test_with_one_slot_two_shared_jobs_still_run_one_after_the_other():
    lock = runner.JobSlots(1)
    inside = []
    gate = threading.Event()

    def first():
        with lock.shared():
            inside.append("a")
            gate.wait(5)

    t = _run_in_thread(first)
    time.sleep(0.1)
    second = _run_in_thread(lambda: (lock._acquire_shared(), inside.append("b")))
    time.sleep(0.2)
    assert inside == ["a"]
    gate.set()
    t.join(2)
    second.join(2)
    assert inside == ["a", "b"]


def test_with_several_slots_single_act_jobs_run_together_up_to_the_limit():
    lock = runner.JobSlots(2)
    gate, entered = threading.Event(), []

    def job(name):
        with lock.shared():
            entered.append(name)
            gate.wait(5)

    threads = [_run_in_thread(lambda n=n: job(n)) for n in "abc"]
    time.sleep(0.3)
    assert len(entered) == 2
    gate.set()
    for t in threads:
        t.join(2)
    assert len(entered) == 3


def test_an_exclusive_job_waits_for_shared_ones_and_runs_alone():
    lock = runner.JobSlots(4)
    gate, log = threading.Event(), []

    def shared():
        with lock.shared():
            log.append("shared in")
            gate.wait(5)

    def sweep():
        with lock.exclusive():
            log.append("sweep in")

    s = _run_in_thread(shared)
    time.sleep(0.1)
    w = _run_in_thread(sweep)
    time.sleep(0.2)
    assert log == ["shared in"]
    gate.set()
    s.join(2)
    w.join(2)
    assert log == ["shared in", "sweep in"]


def test_a_queued_sweep_is_not_overtaken_by_later_single_act_jobs():
    lock = runner.JobSlots(2)
    gate, log = threading.Event(), []

    def hold():
        with lock.shared():
            gate.wait(5)

    def sweep():
        with lock.exclusive():
            log.append("sweep")

    def late():
        with lock.shared():
            log.append("late")

    h = _run_in_thread(hold)
    time.sleep(0.1)
    w = _run_in_thread(sweep)
    time.sleep(0.1)
    l = _run_in_thread(late)
    time.sleep(0.2)
    assert log == []
    gate.set()
    for t in (h, w, l):
        t.join(2)
    assert log == ["sweep", "late"]


def test_only_jobs_about_one_act_may_share_the_queue():
    assert runner.PARALLEL_JOBS == {"import", "przetworz", "przetworz_tekst"}
    for sweep in ("przetworz_wszystko", "wczytaj_wszystko", "moduly"):
        assert sweep not in runner.PARALLEL_JOBS


def test_the_worker_count_comes_from_the_environment_and_is_never_below_one(monkeypatch, tmp_path):
    monkeypatch.setenv("POLISH_LAW_TOOLKIT_ROWNOLEGLE_ZADANIA", "4")
    assert Settings(root=tmp_path).parallel_jobs == 4
    monkeypatch.setenv("POLISH_LAW_TOOLKIT_ROWNOLEGLE_ZADANIA", "0")
    assert Settings(root=tmp_path).parallel_jobs == 1
    monkeypatch.delenv("POLISH_LAW_TOOLKIT_ROWNOLEGLE_ZADANIA")
    assert Settings(root=tmp_path).parallel_jobs == 1


def test_a_collective_job_never_runs_beside_another_job():
    """A sweep over the library is one process doing its acts one after another;
    only the import of a single act may share the queue with its kind."""
    from polish_law_toolkit.jobs import runner

    for collective in ("wczytaj_wszystko", "przetworz_wszystko", "eksport_wszystkich"):
        assert collective not in runner.PARALLEL_JOBS, collective
    assert runner.PARALLEL_JOBS == {"import", "przetworz", "przetworz_tekst"}


def _queue_behind_a_held_lock(lock, arrivals):
    """Hold the lock, let `arrivals` queue up in order, release, and say who got in when.

    Each arrival is `(name, kind, priority)`; the lock is exclusive-held so
    that every one of them really waits.
    """
    log, gate = [], threading.Event()

    def holder():
        with lock.exclusive():
            gate.wait(5)

    def waiter(name, kind, priority):
        with getattr(lock, kind)(priority):
            log.append(name)

    first = _run_in_thread(holder)
    time.sleep(0.1)
    threads = []
    for name, kind, priority in arrivals:
        threads.append(_run_in_thread(lambda a=(name, kind, priority): waiter(*a)))
        time.sleep(0.05)
    gate.set()
    for t in [first, *threads]:
        t.join(2)
    return log


def test_a_more_urgent_job_that_arrived_later_goes_first():
    lock = runner.JobSlots(1)
    log = _queue_behind_a_held_lock(lock, [
        ("bulk", "exclusive", runner.LOW),
        ("click", "exclusive", runner.NORMAL),
        ("schedule", "exclusive", runner.HIGH),
    ])
    assert log == ["schedule", "click", "bulk"]


def test_jobs_of_one_priority_keep_the_order_they_arrived_in():
    lock = runner.JobSlots(1)
    log = _queue_behind_a_held_lock(lock, [
        ("a", "exclusive", runner.NORMAL),
        ("b", "exclusive", runner.NORMAL),
        ("c", "exclusive", runner.NORMAL),
    ])
    assert log == ["a", "b", "c"]


def test_a_more_urgent_job_does_not_stop_one_already_running():
    lock = runner.JobSlots(2)
    gate, log = threading.Event(), []

    def running():
        with lock.exclusive(runner.LOW):
            log.append("low in")
            gate.wait(5)
            log.append("low out")

    def urgent():
        with lock.exclusive(runner.HIGH):
            log.append("high in")

    low = _run_in_thread(running)
    time.sleep(0.1)
    high = _run_in_thread(urgent)
    time.sleep(0.2)
    assert log == ["low in"]
    gate.set()
    low.join(2)
    high.join(2)
    assert log == ["low in", "low out", "high in"]


def test_an_urgent_single_act_job_takes_a_free_place_ahead_of_a_waiting_bulk_sweep():
    lock = runner.JobSlots(2)
    gate, log = threading.Event(), []

    def hold():
        with lock.shared():
            gate.wait(5)

    def sweep():
        with lock.exclusive(runner.LOW):
            log.append("sweep")

    def urgent():
        with lock.shared(runner.HIGH):
            log.append("urgent")

    h = _run_in_thread(hold)
    time.sleep(0.1)
    w = _run_in_thread(sweep)
    time.sleep(0.1)
    u = _run_in_thread(urgent)
    time.sleep(0.2)
    assert log == ["urgent"]
    gate.set()
    for t in (h, w, u):
        t.join(2)
    assert log == ["urgent", "sweep"]


def test_the_scheduled_sweep_asks_for_the_front_of_the_queue_and_a_hand_started_one_for_the_back(monkeypatch):
    seen = {}
    monkeypatch.setattr(runner, "start", lambda *a, **k: seen.update(k))
    from polish_law_toolkit.modules.unified import jobs

    jobs.start_check_job(None, 1)
    assert seen["priority"] == runner.LOW
    jobs.start_check_job(None, 2, ["DU/1992/86"])
    assert seen["priority"] == runner.NORMAL
    jobs.start_check_job(None, 3, priority=runner.HIGH)
    assert seen["priority"] == runner.HIGH


def test_each_job_inside_the_queue_gets_its_own_number_and_a_freed_one_is_reused():
    lock = runner.JobSlots(3)
    first, second = lock.shared(), lock.shared()
    assert (first.__enter__(), second.__enter__()) == (1, 2)
    first.__exit__(None, None, None)
    third = lock.shared()
    assert third.__enter__() == 1
    third.__exit__(None, None, None)
    second.__exit__(None, None, None)


def test_a_job_that_takes_every_place_is_number_zero():
    lock = runner.JobSlots(3)
    with lock.exclusive() as number:
        assert number == runner.EXCLUSIVE == 0


def test_a_job_stopped_while_in_line_leaves_it_and_does_not_hold_back_those_behind_it():
    """A stopped exclusive job at the head of the line used to keep its ticket
    until every place was free, so a single-act job that could have run beside
    the one working had to wait for it too."""
    lock = runner.JobSlots(4)
    gate, log = threading.Event(), []
    gone = threading.Event()

    def working():
        with lock.shared():
            gate.wait(5)

    def stopped():
        try:
            with lock.exclusive(abandoned=gone.is_set):
                log.append("stopped ran")
        except runner.Abandoned:
            log.append("left the line")

    def behind():
        with lock.shared():
            log.append("behind ran")

    _run_in_thread(working)
    time.sleep(0.1)
    _run_in_thread(stopped)
    time.sleep(0.1)
    later = _run_in_thread(behind)
    time.sleep(0.2)
    assert log == []                       # held back by the exclusive head
    gone.set()
    lock.wake()
    later.join(2)
    assert "left the line" in log and "behind ran" in log and "stopped ran" not in log
    gate.set()
