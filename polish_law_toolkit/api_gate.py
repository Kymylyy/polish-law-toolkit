"""How many requests to the Sejm API are in flight at once, across every job.

Each job runs in a process of its own (`jobs.worker`), and each of those has
an `EliClient` of its own, so with `POLISH_LAW_TOOLKIT_ROWNOLEGLE_ZADANIA=8` there are
eight clients and nothing between them and the API: eight imports that reach
the download stage together send eight requests at once, and then eight more.
The API answers that with 429 or 503, and an `EliClient` gives up after
`max_retries` attempts - which fails an import that did nothing wrong.

A semaphore in memory cannot do this, because the callers are different
processes.  The slots here are lock files instead: `slots` files in the data
directory, and a request holds an exclusive lock on one of them for as long as
it is on the wire.  The operating system drops the lock when its holder dies,
so a job killed mid-request (the stop button does exactly that) cannot leave a
slot taken - which a counter in the database or a pid in a file would.

With one slot per job and the default of one job the gate is never waited on.
"""

from __future__ import annotations

import os
import random
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

if sys.platform == "win32":      # pragma: no cover - exercised on the target platform
    import msvcrt

    def _try_lock(fd: int) -> bool:
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False

    def _unlock(fd: int) -> None:
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
else:
    import fcntl

    def _try_lock(fd: int) -> bool:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False

    def _unlock(fd: int) -> None:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass

#: Between two looks at the slots while all of them are taken.  Jittered, so
#: eight waiters do not all wake and fight for the one that was freed.
_POLL_SECONDS = 0.05


@contextmanager
def hold(directory: Path, slots: int, usable: int | None = None) -> Iterator[None]:
    """Take one of `slots` places for the duration of one request.

    `slots <= 0` turns the gate off, for the one caller that must never wait
    (a test double) and for anyone who knows the API better than this does.

    `usable` narrows the places the caller may take to the first few of them.
    Work that runs in the background asks for one, so that however many of
    them there are they can never fill the places a person's click needs:
    the places beyond `usable` are only ever taken by callers that did not
    narrow theirs.
    """
    if slots <= 0:
        yield
        return
    if usable is not None:
        slots = max(1, min(slots, usable))
    directory.mkdir(parents=True, exist_ok=True)
    fd = _acquire(directory, slots)
    try:
        yield
    finally:
        _unlock(fd)
        os.close(fd)


def _acquire(directory: Path, slots: int) -> int:
    while True:
        # Starting at a random slot spreads contention instead of piling
        # every newcomer on slot 0.
        first = random.randrange(slots)
        for offset in range(slots):
            path = directory / f"api-{(first + offset) % slots}.lock"
            fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
            if _try_lock(fd):
                return fd
            os.close(fd)
        time.sleep(_POLL_SECONDS * (0.5 + random.random()))


def retry_after(headers, default: float, cap: float = 60.0) -> float:
    """How long a 429 or 503 asked to be left alone, or `default`.

    Only the seconds form; an HTTP date is rare on this API and a wrong guess at
    one is worse than the backoff.  Never more than `cap`: a server that says
    "come back in an hour" should not park a job's thread for an hour.
    """
    try:
        asked = float(headers.get("Retry-After")) if headers is not None else None
    except (TypeError, ValueError):
        asked = None
    if asked is None or asked < 0:
        return default
    return min(max(asked, default), cap)
