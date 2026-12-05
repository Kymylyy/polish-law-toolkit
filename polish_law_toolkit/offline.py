"""Working without the network: which jobs wait, and how everyone learns of it.

A person on a train, or behind a firewall that lets nothing out, still has a
library to read and texts to reprocess.  What they do not want is the queue
spending its places on a sweep that can only fail: each request waits out its
retries, every act of a bulk fetch is marked as failed, and the jobs that need
no network (reprocessing, exports, the checks of stored texts) stand behind
them in the line.

So one switch (`Settings.offline`, on the queue's page) and one rule: a job
that makes requests to the outside is **not started** while it is on, and the
schedule does not ask for one.  Nothing is lost by that - the queues of the
bulk fetchers live in the database and are picked up again by the next pass
once the switch is off - and nothing is marked as failed, because nothing was
tried.  A job that is *already running* is left to finish; the clients refuse
any new request (`refuse_request`), so it ends with a plain statement of why
rather than with a timeout.

Which jobs make requests is not guessed from their code: the core names its
own below, and a module names its own in `Module.network_jobs`, the way it names
`shared_jobs`.  A job nobody named is taken to work on what is stored, which is
the safe mistake - it runs - for the one that matters here, the person who is
offline and finds a job failing, as opposed to a job silently never starting.

The value is read from the stored settings each time (`config.read_overrides`),
not from the `Settings` object a server was started with: three servers on one
data directory would otherwise each have to be told, and a job in a child
process carries the settings of the moment it was queued.
"""

from __future__ import annotations

from . import modules

#: The core's jobs that go out to the source (see `jobs.worker._bodies`).  The
#: rest of the core's jobs work on stored texts.
NETWORK_JOBS = frozenset({"import", "wczytaj_wszystko"})

#: What a refused job and a refused request say, in the words the queue shows.
MESSAGE = ("Tryb offline jest włączony (Zadania → Rytm i limity): to zadanie wysyła zapytania "
           "do zewnętrznych serwisów, więc nie zostało uruchomione. Wyłącz tryb offline, "
           "a kolejka wróci do niego przy następnym przebiegu.")


class OfflineError(RuntimeError):
    """A request to the outside was asked for while the installation is offline."""


def is_offline(settings) -> bool:
    """Whether the installation is offline now.

    The environment's starting value is what `settings.offline` holds; what a
    person stored on the page wins over it, and is read again on every call so
    that a change made through one server reaches the others and the jobs.
    """
    from .config import read_overrides

    try:
        stored = read_overrides(settings).get("offline")
        if stored is not None:
            return int(stored) == 1
    except (TypeError, ValueError):
        pass
    return int(getattr(settings, "offline", 0) or 0) == 1


def network_jobs() -> frozenset[str]:
    """Every job that goes out to the network: the core's and the modules' present."""
    return NETWORK_JOBS | modules.network_jobs()


def holds_back(settings, job: str) -> bool:
    """Whether this job must not start now."""
    return job in network_jobs() and is_offline(settings)


def refuse_request(settings, what: str = "") -> None:
    """Raise `OfflineError` if offline; the one line a client puts before a request."""
    if is_offline(settings):
        raise OfflineError(MESSAGE if not what else f"{MESSAGE} (Zapytanie: {what}.)")
