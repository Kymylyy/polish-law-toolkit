"""One queue for every server on a database.

`jobs.runner.JobSlots` orders and limits the jobs of one process.  `sejm`,
`sejm-dev` and `sejm-kolejka` are three processes on one database, so three
such queues: a sweep over the library in one ran beside a sweep in another,
and the places a machine had for single-act jobs were counted three times.
Telling the person so on the queue's page was honest and no help.

This is the part of the queue the processes share, held in the database as
advisory locks - the kind `jobs.liveness` already uses to know who is alive,
and for the same reason: a session lock goes when its connection goes, however
the process died, so no job that crashed can keep a place for ever and there is
no row to clean up.

* a job holding a place takes `WORK` shared, on a connection of its own, and
  is let in while fewer than `slots` shared holders exist (counted in
  `pg_locks`, across every process);
* a job that needs the whole queue takes `WORK` exclusive, which is granted
  only when nobody holds it at all;
* while a whole-queue job waits it holds `WAITING`, shared, and jobs wanting a
  place stand back - or a steady trickle of single-act jobs from another
  server would keep it waiting for ever, the starvation `JobSlots` already
  prevents within one process.

The order of the jobs *within* a process is still `JobSlots`'; this decides
only whether the machine has room for the job that is at the head there.  The
database being unreachable lets the job run, as the queue behaved before this
existed: refusing to work because the place could not be counted would be the
worse failure.
"""

from __future__ import annotations

import time
from typing import Callable

import psycopg

#: The keys; the second half of the first spells "SEJM", as in `liveness`.
WORK = 0x53454A4D_0100
WAITING = 0x53454A4D_0101
GATE = 0x53454A4D_0102

#: Seconds between looks at whether there is room.
POLL = 1.5


def _halves(key: int) -> tuple[int, int]:
    return key >> 32, key & 0xFFFFFFFF


def _holders(conn: psycopg.Connection, key: int, mode: str) -> int:
    classid, objid = _halves(key)
    return conn.execute(
        "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND classid = %s "
        "AND objid = %s AND objsubid = 1 AND mode = %s AND granted "
        # Advisory locks are per database, but pg_locks lists the whole cluster: a second
        # database beside this one (the test one, the public-tree check) is not our queue.
        "AND database = (SELECT oid FROM pg_database WHERE datname = current_database())",
        (classid, objid, mode)).fetchone()[0]


class Place:
    """A place in the shared queue, held until `close`."""

    def __init__(self, conn: psycopg.Connection | None) -> None:
        self._conn = conn

    def close(self) -> None:
        conn, self._conn = self._conn, None
        if conn is not None:
            try:
                conn.close()          # drops every lock of the session
            except psycopg.Error:
                pass


def take(url: str, *, whole: bool, slots: int,
         abandoned: Callable[[], bool] | None = None,
         poll: float = POLL) -> Place:
    """Wait until the machine has room for this job, and hold it.

    `abandoned` is asked between looks: a job stopped while it waits leaves.
    Raises the runner's `Abandoned` then.
    """
    from . import liveness
    from .runner import Abandoned

    try:
        conn = psycopg.connect(liveness._dsn(url), autocommit=True)  # noqa: SLF001
    except psycopg.Error:
        return Place(None)
    place = Place(conn)
    marked = False
    try:
        while True:
            try:
                if whole:
                    if not marked:
                        conn.execute("SELECT pg_advisory_lock_shared(%s)", (WAITING,))
                        marked = True
                    if conn.execute("SELECT pg_try_advisory_lock(%s)", (WORK,)).fetchone()[0]:
                        conn.execute("SELECT pg_advisory_unlock_shared(%s)", (WAITING,))
                        return place
                else:
                    # Counting and taking in one step, or two servers would
                    # both see the last free place.
                    with conn.transaction():
                        conn.execute("SELECT pg_advisory_xact_lock(%s)", (GATE,))
                        if (_holders(conn, WAITING, "ShareLock") == 0
                                and _holders(conn, WORK, "ShareLock") < slots
                                and conn.execute("SELECT pg_try_advisory_lock_shared(%s)",
                                                 (WORK,)).fetchone()[0]):
                            return place
            except psycopg.Error:
                place.close()
                return Place(None)
            if abandoned is not None and abandoned():
                raise Abandoned()
            time.sleep(poll)
    except BaseException:
        place.close()
        raise
