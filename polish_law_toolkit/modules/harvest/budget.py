"""How many requests this installation has sent the source, and how many it may still.

Everything that goes through `EliClient` is counted, a person's click as well as
the background work: the source cares how much it is asked, not who by.  The
counting happens in `observe`, registered as a `Module.request_observers`, in
whatever process sent the request - a job runs in a child process of its own,
and a script may run another - so the figures are summed in the database
(`harvest_usage`, one row per clock hour), not kept in memory.

A request is first added to a buffer in its process and written out every few
seconds and when the process ends: a row per request would double the load on
the database for no reader.  The buffer is why `flush` exists, and why the
batch calls it after every act, so the allowance it consults is true.
"""

from __future__ import annotations

import atexit
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from polish_law_toolkit.eli_client import RequestRecord

HOUR_FORMAT = "%Y-%m-%dT%H"
#: The rolling "day" the daily budget is counted over, in clock hours.
DAY_HOURS = 24
#: How often a process writes its buffer out, and how long it waits to try
#: again after the database refused.
FLUSH_EVERY_S = 5.0
RETRY_AFTER_FAILURE_S = 60.0


def hour_key(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime(HOUR_FORMAT)


class Counter:
    """The requests this process has sent and not yet written down."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        #: hour -> [requests, background requests, bytes, throttled]
        self._pending: dict[str, list[int]] = {}
        self._flushed_at = time.monotonic()
        self._blocked_until = 0.0
        self._url: str | None = None
        #: For this process's whole life, so a batch can ask "did the source
        #: refuse anything while I worked" by comparing two readings.
        self.throttled_total = 0
        self.retry_after_last: float | None = None
        self.requests_total = 0

    def record(self, record: RequestRecord, now: datetime | None = None) -> None:
        hour = hour_key(now or datetime.now(timezone.utc))
        with self._lock:
            row = self._pending.setdefault(hour, [0, 0, 0, 0])
            row[0] += 1
            row[1] += 1 if record.background else 0
            row[2] += record.size
            row[3] += 1 if record.throttled else 0
            self.requests_total += 1
            if record.throttled:
                self.throttled_total += 1
                self.retry_after_last = record.retry_after
            if record.database_url:
                self._url = record.database_url

    def pending_requests(self) -> int:
        with self._lock:
            return sum(row[0] for row in self._pending.values())

    def flush(self, db) -> None:
        """Write the buffer into `harvest_usage` on this connection (the caller commits)."""
        with self._lock:
            taken, self._pending = self._pending, {}
        try:
            for hour, (requests, background, size, throttled) in taken.items():
                db.add_usage(hour, requests, background, size, throttled)
        except Exception:
            self._give_back(taken)
            raise
        self._flushed_at = time.monotonic()

    def _give_back(self, taken: dict[str, list[int]]) -> None:
        with self._lock:
            for hour, row in taken.items():
                mine = self._pending.setdefault(hour, [0, 0, 0, 0])
                for index, value in enumerate(row):
                    mine[index] += value

    def maybe_flush(self) -> None:
        """Write the buffer out on a connection of its own, if it is time and there is somewhere to."""
        now = time.monotonic()
        if (not self._url or now < self._blocked_until
                or now - self._flushed_at < FLUSH_EVERY_S or not self.pending_requests()):
            return
        self.flush_to_database()

    def flush_to_database(self) -> bool:
        from polish_law_toolkit.db import Database

        if not self._url or not self.pending_requests():
            return True
        try:
            with Database(self._url) as db:
                self.flush(db)
                db.conn.commit()
            return True
        except Exception:                             # noqa: BLE001 - a counter must not break a request
            self._blocked_until = time.monotonic() + RETRY_AFTER_FAILURE_S
            return False


COUNTER = Counter()
atexit.register(COUNTER.flush_to_database)


def observe(record: RequestRecord) -> None:
    """`Module.request_observers`: count the request, and write the count out now and then."""
    COUNTER.record(record)
    COUNTER.maybe_flush()


@dataclass(frozen=True, slots=True)
class Allowance:
    used_hour: int
    used_day: int
    left_hour: int
    left_day: int

    @property
    def left(self) -> int:
        return max(0, min(self.left_hour, self.left_day))


def allowance(db, settings, now: datetime | None = None) -> Allowance:
    """What is left of this hour's budget and of the last day's, from the database."""
    now = now or datetime.now(timezone.utc)
    this_hour = hour_key(now)
    rows = db.usage_since(hour_key(now - timedelta(hours=DAY_HOURS - 1)))
    hour = sum(int(r["requests"]) for r in rows if r["hour"] == this_hour)
    day = sum(int(r["requests"]) for r in rows)
    return Allowance(hour, day,
                     max(0, int(settings.harvest_budget_hour) - hour),
                     max(0, int(settings.harvest_budget_day) - day))
