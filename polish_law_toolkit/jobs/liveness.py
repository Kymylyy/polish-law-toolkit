"""Whether another server is alive on this database before sweeping its runs.

A server that starts declares every run still at 'running' interrupted and
tidies after it (`Database.interrupt_running_runs`, `jobs.aftermath`), on the
assumption that the process that owned them is dead.  That holds for one
server.  It does not when `sejm`, `sejm-dev` and `sejm-kolejka` - or a second
checkout - all run on the same database, as they do here: starting the second
marked the first one's live import as an error, tidied the act it was in the
middle of rewriting, and (with `resume_jobs`) started the same import again
beside the one still running.  Two writers on one act, which is the thing the
queue exists to prevent.

So a server registers itself, and a starting one sweeps only when it is the
only one.  The registration is a *session-level advisory lock* held on a
connection kept open for the life of the process: PostgreSQL drops it when
that connection goes, however the process died, so there is no heartbeat to
get wrong and no stale row to clean.  Servers hold it shared; a starter asks
for it exclusive, and is granted it only if nobody else holds it at all.

A starter that is told "not alone" sweeps nothing, so a run orphaned by a dead
server stays at 'running' until a start that finds no other server alive.  That
is the safe side of the choice: a stale row is a wrong label, a live run
declared dead is two writers on one act.
"""

from __future__ import annotations

import threading

import psycopg

#: The lock's key.  Arbitrary and fixed; the second half spells "SEJM".
KEY = 0x53454A4D_0001

_lock = threading.Lock()
#: database url -> the connection that holds this process's registration.
_held: dict[str, psycopg.Connection] = {}


def _dsn(url: str) -> str:
    # Through the same rewrite the engines get, or the suite's placeholder
    # address would be opened as though it were a real one.
    from ..db import engine

    if engine.rewrite_url is not None:
        url = engine.rewrite_url(url)
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def register_and_check_alone(url: str) -> bool:
    """Register this process as a server and say whether it is the only one.

    The registration outlives the call - it is kept until the process ends -
    and repeated calls in one process share it, which is why a second app built
    in the same process (the test suite builds hundreds) still counts as alone:
    the lock it asks for is held by its own session, and a session never
    conflicts with itself.

    Answers `True` when the database cannot be asked: the caller then does what
    it did before this check existed, which is to sweep.
    """
    with _lock:
        try:
            conn = _held.get(url)
            if conn is None or conn.closed:
                conn = psycopg.connect(_dsn(url), autocommit=True)
                _held[url] = conn
            alone = bool(conn.execute(
                "SELECT pg_try_advisory_lock(%s)", (KEY,)).fetchone()[0])
            # Shared before the exclusive one is let go, so there is no moment
            # at which a server that is running holds nothing.
            conn.execute("SELECT pg_advisory_lock_shared(%s)", (KEY,))
            if alone:
                conn.execute("SELECT pg_advisory_unlock(%s)", (KEY,))
            return alone
        except psycopg.Error:
            _held.pop(url, None)
            return True


def forget_all() -> None:
    """Drop this process's registrations.  For tests, and a clean shutdown."""
    with _lock:
        for conn in _held.values():
            try:
                conn.close()
            except psycopg.Error:
                pass
        _held.clear()
