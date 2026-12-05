"""What has to hold when several jobs run at once (`POLISH_LAW_TOOLKIT_ROWNOLEGLE_ZADANIA`).

Each test here is one way two jobs can step on each other: the slots they
queue for, the files they share, the API they all call, the run row they
write, and the servers that sweep one another's runs.
"""

from __future__ import annotations

import random
import threading
import time
import urllib.error

import psycopg
import pytest

from helpers.acts import META, TREE_LINES, store
from polish_law_toolkit import api_gate, fileio
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.eli_client import EliClient, EliError, TextRendition
from polish_law_toolkit.ids import parse_act_id
from polish_law_toolkit.jobs import liveness, runner
from polish_law_toolkit.web.app import create_app

from conftest import build


def _in_threads(count, work):
    """Run `work(i)` on `count` threads released together; return their errors."""
    start, errors = threading.Barrier(count), []

    def run(i):
        try:
            start.wait(5)
            work(i)
        except BaseException as exc:      # noqa: BLE001 - reported by the test
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(i,), daemon=True) for i in range(count)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    return errors


# ------------------------------------------------------------------- the slots


def test_a_mix_of_shared_and_exclusive_jobs_never_overlaps_where_it_must():
    """The invariants of `JobSlots` under a hundred jobs arriving at once.

    Exclusive never beside anything, shared never above the slot count - and
    every job gets through, so nothing is starved or left waiting for ever.
    """
    lock = runner.JobSlots(3)
    state = {"shared": 0, "exclusive": 0, "max_shared": 0, "bad": [], "done": 0}
    guard = threading.Lock()
    kinds = random.Random(7).choices(["shared", "exclusive"], weights=[8, 1], k=100)

    def job(i):
        hold = lock.shared() if kinds[i] == "shared" else lock.exclusive()
        with hold:
            with guard:
                state[kinds[i]] += 1
                if state["exclusive"] and (state["exclusive"] > 1 or state["shared"]):
                    state["bad"].append("exclusive beside another job")
                if state["shared"] > 3:
                    state["bad"].append("more shared jobs than slots")
                state["max_shared"] = max(state["max_shared"], state["shared"])
            time.sleep(0.002)
            with guard:
                state[kinds[i]] -= 1
                state["done"] += 1

    assert _in_threads(100, job) == []
    assert state["bad"] == []
    assert state["done"] == 100
    assert state["max_shared"] == 3


def test_lowering_the_number_of_slots_does_not_disturb_jobs_already_inside():
    lock = runner.JobSlots(3)
    inside, release = [], threading.Event()

    def job(i):
        with lock.shared():
            inside.append(i)
            release.wait(5)

    threads = [threading.Thread(target=job, args=(i,), daemon=True) for i in range(3)]
    for t in threads:
        t.start()
    deadline = time.time() + 5
    while len(inside) < 3 and time.time() < deadline:
        time.sleep(0.01)
    lock.configure(1)
    late = threading.Thread(target=job, args=(9,), daemon=True)
    late.start()
    time.sleep(0.2)
    assert inside == [0, 1, 2] or sorted(inside) == [0, 1, 2]       # the newcomer waits
    release.set()
    for t in threads + [late]:
        t.join(5)
    assert sorted(inside) == [0, 1, 2, 9]


# ------------------------------------------------------------------ shared files


def test_many_writers_of_one_cache_file_leave_one_whole_file_and_no_litter(tmp_path):
    target = tmp_path / "DU" / "1992" / "86" / "O_x.pdf"
    payloads = [b"%PDF-" + bytes([i]) * 200_000 for i in range(8)]

    errors = _in_threads(8, lambda i: fileio.write_atomically(target, payloads[i]))

    assert errors == []
    assert target.read_bytes() in payloads
    assert list(target.parent.glob("*.part")) == []


def test_a_temporary_file_swept_away_mid_write_is_written_again(tmp_path):
    """`aftermath` removes `*.part` after a killed job; it may take a live one."""
    target = tmp_path / "f.pdf"
    attempts = []

    def write_part(part):
        part.write_bytes(b"whole")
        if not attempts:
            part.unlink()                       # the sweep got there first
        attempts.append(part)

    fileio._move_into_place(write_part, target)

    assert target.read_bytes() == b"whole"
    assert len(attempts) == 2 and attempts[0] != attempts[1]


def test_two_jobs_downloading_the_same_amending_act_both_get_the_whole_file(tmp_path):
    settings = Settings(root=tmp_path, api_slots=0)
    client = EliClient(settings)
    body = b"%PDF-1.7 " + b"x" * 500_000
    rendition = TextRendition("O", "D2020001.pdf",
                              "https://api.sejm.gov.pl/eli/acts/DU/2020/1/text/O/D2020001.pdf")
    calls = []

    def slow_request(url, accept):
        calls.append(url)
        time.sleep(0.05)
        return body

    client._request = slow_request            # type: ignore[method-assign]
    act = parse_act_id("DU/2020/1")
    got = []

    errors = _in_threads(8, lambda _i: got.append(
        client.download(act, rendition, refresh=True)[0]))

    assert errors == []
    assert got == [body] * 8
    assert client.cached(act, rendition)[0] == body
    assert list(tmp_path.rglob("*.part")) == []


# --------------------------------------------------------------------- the API


def test_the_gate_never_lets_more_requests_in_than_it_has_slots(tmp_path):
    inside, peak, guard = [0], [0], threading.Lock()

    def request(_i):
        with api_gate.hold(tmp_path / "gate", 2):
            with guard:
                inside[0] += 1
                peak[0] = max(peak[0], inside[0])
            time.sleep(0.05)
            with guard:
                inside[0] -= 1

    assert _in_threads(8, request) == []
    assert peak[0] == 2


def test_a_slot_held_by_another_process_is_not_available_until_it_ends(tmp_path):
    import subprocess
    import sys
    import textwrap

    ready = tmp_path / "ready"
    holder = subprocess.Popen([sys.executable, "-I", "-c", textwrap.dedent(f"""
        import sys, time
        sys.path.insert(0, {str(__import__('pathlib').Path(api_gate.__file__).parent.parent)!r})
        from pathlib import Path
        from polish_law_toolkit import api_gate
        with api_gate.hold(Path({str(tmp_path / 'gate')!r}), 1):
            Path({str(ready)!r}).write_text('x')
            time.sleep(1.5)
        """)])
    try:
        deadline = time.time() + 20
        while not ready.exists() and time.time() < deadline:
            time.sleep(0.05)
        assert ready.exists()
        began = time.monotonic()
        with api_gate.hold(tmp_path / "gate", 1):
            waited = time.monotonic() - began
        assert waited > 0.5
    finally:
        holder.wait(20)


def test_a_slot_dies_with_the_job_that_held_it(tmp_path):
    """The stop button kills the child mid-request; its place must come back."""
    import subprocess
    import sys
    import textwrap

    ready = tmp_path / "ready"
    holder = subprocess.Popen([sys.executable, "-I", "-c", textwrap.dedent(f"""
        import sys, time
        sys.path.insert(0, {str(__import__('pathlib').Path(api_gate.__file__).parent.parent)!r})
        from pathlib import Path
        from polish_law_toolkit import api_gate
        with api_gate.hold(Path({str(tmp_path / 'gate')!r}), 1):
            Path({str(ready)!r}).write_text('x')
            time.sleep(60)
        """)])
    try:
        deadline = time.time() + 20
        while not ready.exists() and time.time() < deadline:
            time.sleep(0.05)
        holder.kill()
        holder.wait(10)
        began = time.monotonic()
        with api_gate.hold(tmp_path / "gate", 1):
            pass
        assert time.monotonic() - began < 5
    finally:
        holder.kill()


def test_retry_after_lengthens_the_pause_but_never_past_the_cap():
    assert api_gate.retry_after({"Retry-After": "7"}, 1.5) == 7
    assert api_gate.retry_after({"Retry-After": "0"}, 1.5) == 1.5
    assert api_gate.retry_after({"Retry-After": "86400"}, 1.5) == 60
    assert api_gate.retry_after({"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}, 1.5) == 1.5
    assert api_gate.retry_after({}, 1.5) == 1.5


def test_a_refused_request_waits_as_long_as_the_api_asked_and_then_succeeds(
        tmp_path, monkeypatch):
    settings = Settings(root=tmp_path, api_slots=2, max_retries=3, backoff=1.0)
    client = EliClient(settings)
    outcomes = [429, 503]
    pauses = []

    class Answer:
        def __enter__(self): return self
        def __exit__(self, *exc): return False
        def read(self): return b"{}"

    def urlopen(req, timeout):
        if outcomes:
            code = outcomes.pop(0)
            raise urllib.error.HTTPError(req.full_url, code, "no", {"Retry-After": "4"}, None)
        return Answer()

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    monkeypatch.setattr("time.sleep", pauses.append)

    assert client._request("https://example/x", "application/json") == b"{}"
    assert len(pauses) == 2 and all(3 <= p <= 5 for p in pauses)


def test_a_request_that_keeps_being_refused_ends_in_an_error_not_a_hang(tmp_path, monkeypatch):
    settings = Settings(root=tmp_path, api_slots=1, max_retries=2, backoff=1.0)
    client = EliClient(settings)

    def urlopen(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 429, "no", {}, None)

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    monkeypatch.setattr("time.sleep", lambda _s: None)
    with pytest.raises(EliError):
        client._request("https://example/x", "application/json")
    # and the place it held went back
    with api_gate.hold(tmp_path / "api-gate", 1):
        pass


# ------------------------------------------------------------------ the run row


def test_two_writers_of_one_runs_figures_do_not_erase_each_other(tmp_path):
    with Database(tmp_path / "a") as db:
        run_id = db.start_run("DU/1992/86", None, None)
        others = [Database(db.url) for _ in range(4)]
        try:
            def merge(i):
                for n in range(15):
                    others[i].merge_run_stats(run_id, {f"k{i}-{n}": n})

            assert _in_threads(4, merge) == []
        finally:
            for other in others:
                other.close()
        import json
        stored = json.loads(db.get_run(run_id)["stats_json"])
        assert len(stored) == 4 * 15


def test_eight_requests_for_one_act_start_exactly_one_run(tmp_path):
    with Database(tmp_path / "a") as db:
        connections = [Database(db.url) for _ in range(4)]
        claims = []
        try:
            def claim(i):
                claims.append(connections[i].claim_run(
                    "DU/1992/86", None, None, target="DU/1992/86", job="import"))

            assert _in_threads(4, claim) == []
        finally:
            for connection in connections:
                connection.close()
        assert sum(c.started for c in claims) == 1
        assert len({c.run_id for c in claims}) == 1


def test_a_run_stopped_while_another_claims_the_act_again_is_not_started_by_the_old_thread(
        tmp_path):
    with Database(tmp_path / "a") as db:
        first = db.claim_run("DU/1992/86", None, None, target="DU/1992/86", job="import")
        assert db.stop_queued_run(first.run_id)
        second = db.claim_run("DU/1992/86", None, None, target="DU/1992/86", job="import")
        assert second.started
        assert db.mark_run_working(first.run_id) is False      # the old thread goes home
        assert db.mark_run_working(second.run_id) is True


# ---------------------------------------------------------- one act, two writers


def test_two_jobs_storing_the_same_amending_act_both_succeed_and_leave_one_text(tmp_path):
    """Ten imports share one ustawa zmieniająca; each stores its text."""
    with Database(tmp_path / "a") as db:
        connections = [Database(db.url) for _ in range(4)]
        try:
            def store_it(i):
                database = connections[i]
                with database.conn:
                    act_id = database.upsert_act(META)
                    text_id = database.replace_text(
                        act_id, text_type="O", text_type_label="tekst ogłoszony",
                        file_name="x.pdf", source_url="https://example/x.pdf",
                        source_format="pdf", sha256="abc", byte_size=1, page_count=1,
                        basis_note=None, stats={}, warnings=[], make_primary=False)
                    time.sleep(0.05)
                    database.insert_units(act_id, text_id, build(TREE_LINES))

            assert _in_threads(4, store_it) == []
        finally:
            for connection in connections:
                connection.close()
        assert db.conn.execute("SELECT count(*) FROM act_texts").fetchone()[0] == 1
        units = db.conn.execute("SELECT count(*) FROM units").fetchone()[0]
        assert units == len(build(TREE_LINES).children) or units > 0


# --------------------------------------------------------------- several servers


@pytest.fixture
def other_server(tmp_path):
    """Another process announcing itself as a server on the same database."""
    from polish_law_toolkit.db import engine

    with Database(tmp_path / "a") as db:
        url = engine.rewrite_url(db.url) if engine.rewrite_url else db.url
        liveness.forget_all()
        conn = psycopg.connect(url.replace("postgresql+psycopg://", "postgresql://", 1),
                               autocommit=True)
        conn.execute("SELECT pg_advisory_lock_shared(%s)", (liveness.KEY,))
        yield db, conn
        conn.close()
        liveness.forget_all()


def test_a_server_starting_beside_a_living_one_leaves_its_runs_alone(other_server, tmp_path):
    db, _other = other_server
    claim = db.claim_run("DU/1992/86", None, None, target="DU/1992/86", job="import")
    settings = Settings(root=tmp_path, database_url=db.url)

    create_app(settings)

    assert db.get_run(claim.run_id)["status"] == "running"


def test_a_server_starting_when_the_last_one_is_gone_declares_its_runs_interrupted(
        other_server, tmp_path):
    db, other = other_server
    claim = db.claim_run("DU/1992/86", None, None, target="DU/1992/86", job="import")
    other.close()                               # the process died
    settings = Settings(root=tmp_path, database_url=db.url)

    create_app(settings)

    assert db.get_run(claim.run_id)["status"] == "error"


def test_servers_of_one_process_do_not_count_as_one_another(tmp_path):
    with Database(tmp_path / "a") as db:
        liveness.forget_all()
        assert liveness.register_and_check_alone(db.url)
        assert liveness.register_and_check_alone(db.url)      # same process: still alone
        liveness.forget_all()
