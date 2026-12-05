"""The queue's places are shared by every server on the database (`jobs.shared_queue`)."""

from __future__ import annotations

import threading
import time

import pytest

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.jobs import runner, shared_queue


@pytest.fixture
def url(tmp_path):
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url):
        pass
    return settings.database_url


def take_later(url, **kw):
    """`take` on a thread; the place it got (or the error) appears in `out`."""
    out = {}

    def run():
        try:
            out["place"] = shared_queue.take(url, poll=0.05, **kw)
        except BaseException as exc:  # noqa: BLE001
            out["error"] = exc

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, out


def settle():
    time.sleep(0.4)


def test_places_beyond_the_limit_wait_for_one_to_be_given_back(url):
    first = shared_queue.take(url, whole=False, slots=1)
    thread, out = take_later(url, whole=False, slots=1)
    settle()
    assert out == {}
    first.close()
    thread.join(3)
    assert "place" in out
    out["place"].close()


def test_several_places_are_given_while_the_limit_allows(url):
    held = [shared_queue.take(url, whole=False, slots=3) for _ in range(3)]
    thread, out = take_later(url, whole=False, slots=3)
    settle()
    assert out == {}
    for place in held:
        place.close()
    thread.join(3)
    out["place"].close()


def test_a_job_that_needs_the_whole_queue_waits_for_every_place_and_is_not_overtaken(url):
    one = shared_queue.take(url, whole=False, slots=4)
    whole, got = take_later(url, whole=True, slots=4)
    settle()
    assert got == {}
    # A single-act job arriving now would fit, and stands back all the same.
    later, behind = take_later(url, whole=False, slots=4)
    settle()
    assert behind == {}
    one.close()
    whole.join(3)
    assert "place" in got and behind == {}
    got["place"].close()
    later.join(3)
    assert "place" in behind
    behind["place"].close()


def test_a_job_stopped_while_it_waits_for_the_machine_leaves_without_a_place(url):
    first = shared_queue.take(url, whole=True, slots=1)
    gone = threading.Event()
    thread, out = take_later(url, whole=False, slots=1, abandoned=gone.is_set)
    settle()
    gone.set()
    thread.join(3)
    assert isinstance(out.get("error"), runner.Abandoned)
    first.close()


def test_an_unreachable_database_lets_the_job_run_as_it_did_before():
    place = shared_queue.take("postgresql://nobody@127.0.0.1:1/none", whole=False, slots=1)
    place.close()


def test_two_servers_on_one_database_stand_in_one_line_for_the_whole_queue(url):
    """Two `JobSlots` stand for two processes: a job that takes every place in
    one keeps the other's whole-queue job waiting, as one process's would."""
    first, second = runner.JobSlots(2), runner.JobSlots(2)
    first.configure(2, url)
    second.configure(2, url)
    entered = threading.Event()
    release = threading.Event()

    def sweep_in_the_first():
        with first.exclusive():
            entered.set()
            release.wait(5)

    holder = threading.Thread(target=sweep_in_the_first, daemon=True)
    holder.start()
    assert entered.wait(3)
    log = []

    def sweep_in_the_second():
        with second.exclusive():
            log.append("ran")

    waiting = threading.Thread(target=sweep_in_the_second, daemon=True)
    waiting.start()
    time.sleep(0.5)
    assert log == []
    release.set()
    waiting.join(5)
    assert log == ["ran"]
