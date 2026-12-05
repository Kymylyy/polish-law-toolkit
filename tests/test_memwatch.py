"""The memory brake, and the reading of the server's log (`polish_law_toolkit.memwatch`).

Nobody tests a brake by exhausting a machine, so the reading, the clock and the
sleep are all given to it: what is tested is what it does when memory is short
for a moment, comes back, or does not.
"""

from __future__ import annotations

import time

import pytest

from polish_law_toolkit.memwatch import GIB, Brake, Memory, MemoryExhausted, read_memory, server_crashes


def _free(gib: float) -> Memory:
    return Memory(16 * GIB, int(gib * GIB), 8 * GIB, 4 * GIB)


class Scripted:
    """A memory that reads as each of `values` in turn, on a clock the test owns."""

    def __init__(self, *values: float) -> None:
        self.values = list(values)
        self.now = 0.0
        self.slept: list[float] = []
        self.said: list[str] = []

    def read(self) -> Memory:
        return _free(self.values.pop(0) if len(self.values) > 1 else self.values[0])

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds

    def brake(self, **kw) -> Brake:
        # The thresholds are stated here, not taken from the defaults, which are
        # calibrated to one machine and may be moved by the environment.
        kw.setdefault("warn_free", 2 * GIB)
        kw.setdefault("stop_free", 1 * GIB)
        return Brake(read=self.read, sleep=self.sleep, clock=lambda: self.now,
                     say=self.said.append, **kw)


def test_enough_memory_lets_the_work_go_on_without_waiting():
    world = Scripted(5.0)
    world.brake().checkpoint()
    assert world.slept == []


def test_short_memory_makes_the_work_wait_until_it_comes_back():
    world = Scripted(1.5, 1.4, 1.8, 3.0)           # below the warning, then above it
    world.brake().checkpoint()
    assert world.slept == [10.0, 10.0, 10.0]
    assert any("czekam" in line for line in world.said)
    assert any("wróciła" in line for line in world.said)


def test_memory_that_stays_short_for_a_minute_ends_the_work_with_a_way_back():
    world = Scripted(0.5)
    with pytest.raises(MemoryExhausted, match="Wznów"):
        world.brake().checkpoint()
    assert sum(world.slept) >= 60.0


def test_a_dip_below_the_stop_line_that_recovers_does_not_end_the_work():
    world = Scripted(1.9, 0.8, 0.8, 1.2, 1.2, 0.9, 3.0)
    world.brake().checkpoint()                      # the stop clock restarts on recovery
    assert sum(world.slept) < 60.0 * 2


def test_the_lowest_reading_is_remembered_for_the_report():
    world = Scripted(5.0, 2.5, 4.0)
    brake = world.brake()
    for _ in range(3):
        brake.checkpoint()
    assert brake.lowest == int(2.5 * GIB)


def test_the_real_reading_is_a_machine_with_some_commit_in_it():
    memory = read_memory()
    # A fresh container has no commit in use, so free may equal the limit.
    assert memory.commit_limit >= memory.commit_free > 0
    assert memory.physical_total > 0


def test_a_crash_in_the_servers_log_is_found_and_an_old_one_is_not(tmp_path):
    log = tmp_path / "postgresql-2026-10-03_000000.log"
    log.write_text(
        "2026-10-02 21:55:14 CEST DZIENNIK:  proces serwera (PID 12812) został "
        "zatrzymany przez wyjątek 0xC000012D\n"
        "2026-10-03 09:00:01 CEST DZIENNIK:  checkpoint starting: time\n"
        "2026-10-03 10:15:00 CEST DZIENNIK:  proces serwera (PID 7) został "
        "zatrzymany przez wyjątek 0xC0000142\n"
        "2026-10-03 10:15:00 CEST KATASTROFALNY:  system bazy danych jest w trybie odzyskiwania\n",
        encoding="utf-8")
    since = time.mktime(time.strptime("2026-10-03 10:00:00", "%Y-%m-%d %H:%M:%S"))

    found = server_crashes(tmp_path, since=since)

    assert len(found) == 2
    assert all("10:15:00" in line for line in found)
    assert server_crashes(tmp_path, since=time.time() + 3600) == []
