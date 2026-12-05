"""The three small hooks a module can use to do bulk work politely.

A module that fetches in the background (the bulk-fetch module is the first)
must be able to keep to one place at the API's gate, to share the queue with
single-act jobs, and to count requests - without the core knowing its name.
"""

from __future__ import annotations

import os
import threading
import time
import urllib.error

import pytest

from polish_law_toolkit import api_gate, modules
from polish_law_toolkit.config import Settings
from polish_law_toolkit.eli_client import EliClient, EliError, RequestRecord
from polish_law_toolkit.jobs import runner


class Answer:
    status = 200

    def __enter__(self): return self
    def __exit__(self, *exc): return False
    def read(self): return b"{}"


def test_background_work_never_takes_a_place_beyond_the_ones_it_is_allowed(tmp_path):
    directory = tmp_path / "gate"
    directory.mkdir()
    # Somebody holds place 0, the only one background work may use.
    fd = os.open(directory / "api-0.lock", os.O_RDWR | os.O_CREAT, 0o644)
    assert api_gate._try_lock(fd)
    entered = threading.Event()

    def background():
        with api_gate.hold(directory, 4, 1):
            entered.set()

    thread = threading.Thread(target=background, daemon=True)
    thread.start()
    try:
        assert not entered.wait(0.4)
        # A person's request is not held up by it: places 1-3 are free.
        began = time.monotonic()
        with api_gate.hold(directory, 4):
            pass
        assert time.monotonic() - began < 2
    finally:
        api_gate._unlock(fd)
        os.close(fd)
    assert entered.wait(3)


def test_without_a_narrower_limit_a_request_may_take_any_place(tmp_path):
    with api_gate.hold(tmp_path / "gate", 3):
        with api_gate.hold(tmp_path / "gate", 3):
            pass


def test_a_module_can_declare_a_job_that_shares_the_queue(monkeypatch):
    monkeypatch.setattr(modules, "contributions",
                        lambda point: iter([(None, "kolejka_x")]) if point == "shared_jobs"
                        else iter(()))
    lock = runner.JobSlots(2)
    monkeypatch.setattr(runner, "import_lock", lock)
    inside = []
    gate = threading.Event()

    def job():
        with runner.lock_for("kolejka_x"):
            inside.append(1)
            gate.wait(5)

    threads = [threading.Thread(target=job, daemon=True) for _ in range(2)]
    for thread in threads:
        thread.start()
    time.sleep(0.4)
    assert len(inside) == 2
    gate.set()
    for thread in threads:
        thread.join(2)


def test_a_job_no_module_declared_still_takes_every_place(monkeypatch):
    monkeypatch.setattr(modules, "contributions", lambda point: iter(()))
    lock = runner.JobSlots(2)
    monkeypatch.setattr(runner, "import_lock", lock)
    inside = []
    gate = threading.Event()

    def job():
        with runner.lock_for("kolejka_x"):
            inside.append(1)
            gate.wait(5)

    threads = [threading.Thread(target=job, daemon=True) for _ in range(2)]
    for thread in threads:
        thread.start()
    time.sleep(0.4)
    assert len(inside) == 1
    gate.set()
    for thread in threads:
        thread.join(2)


def test_an_observer_sees_every_request_with_its_size_and_status(tmp_path, monkeypatch):
    seen: list[RequestRecord] = []
    monkeypatch.setattr(modules, "loaded",
                        lambda point: [seen.append] if point == "request_observers" else [])
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout: Answer())
    client = EliClient(Settings(root=tmp_path))
    client.background = True

    client._request("https://example/x", "application/json")

    assert [(r.status, r.size, r.throttled, r.background) for r in seen] == [(200, 2, False, True)]


def test_a_refusal_to_wait_is_reported_as_throttling_with_the_time_asked(tmp_path, monkeypatch):
    seen: list[RequestRecord] = []
    monkeypatch.setattr(modules, "loaded",
                        lambda point: [seen.append] if point == "request_observers" else [])

    def urlopen(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 429, "no", {"Retry-After": "7"}, None)

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    monkeypatch.setattr("time.sleep", lambda _s: None)
    client = EliClient(Settings(root=tmp_path, max_retries=2, backoff=1.0))

    with pytest.raises(EliError):
        client._request("https://example/x", "application/json")

    assert [(r.status, r.throttled, r.retry_after) for r in seen] == [(429, True, 7), (429, True, 7)]


def test_an_observer_that_raises_costs_the_request_nothing(tmp_path, monkeypatch):
    def broken(record):
        raise RuntimeError("counter down")

    monkeypatch.setattr(modules, "loaded",
                        lambda point: [broken] if point == "request_observers" else [])
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout: Answer())
    assert EliClient(Settings(root=tmp_path))._request("https://example/x", "x") == b"{}"


def test_background_work_asks_the_gate_for_the_narrow_limit(tmp_path, monkeypatch):
    asked = []
    real = api_gate.hold
    monkeypatch.setattr(api_gate, "hold", lambda d, slots, usable=None: (
        asked.append((slots, usable)), real(d, slots, usable))[1])
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout: Answer())
    settings = Settings(root=tmp_path, api_slots=4, api_background_slots=2)
    foreground, background = EliClient(settings), EliClient(settings)
    background.background = True

    foreground._request("https://example/x", "x")
    background._request("https://example/x", "x")

    assert asked == [(4, None), (4, 2)]
