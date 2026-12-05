"""The engines the application opens its connections from.

One engine per address, built the first time it is asked for and kept: the pool
is the point of an engine, and a pool per `Database` would be a connection per
request again.  SQLAlchemy supplies the pool and the migrations; the queries
are still SQL written out and run through psycopg (see `conn.py`).

Sizes are small on purpose.  Every connection to PostgreSQL on Windows is a
process of its own with ten to thirty megabytes of private memory, the server
may be shared with other applications, and a server of this kind has been
brought down before by the machine running out of commit charge.  They
are settable - `POLISH_LAW_TOOLKIT_POOL_SIZE`, `POLISH_LAW_TOOLKIT_POOL_OVERFLOW`,
`POLISH_LAW_TOOLKIT_POOL_TIMEOUT` - for the tests, which want fewer and want a leaked
connection to fail in seconds rather than hang.
"""

from __future__ import annotations

import os
import threading
from typing import Callable

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool


_engines: dict[str, Engine] = {}
_lock = threading.Lock()

#: Set by the test suite, never by the application: turns the address it was
#: handed into the one it should open.  The suite hands out a placeholder and
#: this is where it becomes a database made for the run - on first use, so a
#: test of the parser does not wait for a server it never talks to.
rewrite_url: Callable[[str], str] | None = None


class DatabaseUnavailable(RuntimeError):
    """The database cannot be used; the message is written for a person."""


def safe_url(url: str) -> str:
    """The address without its password, for a message or a log."""
    try:
        return make_url(url).render_as_string(hide_password=True)
    except Exception:  # noqa: BLE001 - an error message must not raise another
        return "<nieczytelny adres bazy>"


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ[name])
    except (KeyError, ValueError):
        return default


def get_engine(url: str) -> Engine:
    """The engine for `url`, made on first use."""
    if not url:
        raise DatabaseUnavailable(
            "Brak adresu bazy.  Ustaw POLISH_LAW_TOOLKIT_DATABASE_URL w środowisku albo w "
            ".env (wzór: .env.example).")
    if rewrite_url is not None:
        url = rewrite_url(url)
    with _lock:
        engine = _engines.get(url)
        if engine is None:
            engine = _engines[url] = create_engine(
                url,
                pool_size=_int_env("POLISH_LAW_TOOLKIT_POOL_SIZE", 5),
                max_overflow=_int_env("POLISH_LAW_TOOLKIT_POOL_OVERFLOW", 5),
                pool_timeout=_int_env("POLISH_LAW_TOOLKIT_POOL_TIMEOUT", 30),
                pool_pre_ping=True,
                connect_args={"application_name": "polish_law_toolkit"},
            )
        return engine


def forget_engine(url: str) -> None:
    """Close and drop the engine for `url`, if there is one."""
    with _lock:
        engine = _engines.pop(url, None)
    if engine is not None:
        engine.dispose()


def dispose_engines() -> None:
    """Close every pooled connection.  For tests and for a clean shutdown."""
    with _lock:
        for engine in _engines.values():
            engine.dispose()
        _engines.clear()


#: Printed under the connection error.  After a restart of the machine
#: PostgreSQL may not come up by itself, and that - not a wrong address - is
#: what a refused or timed-out connection to localhost almost always means
#: here, so the message says what to check rather than leaving the reader to
#: remember.  It names no path on purpose: where the server and its data live
#: differs from one machine to the next, and a path of one of them in a
#: message every installation prints would be wrong for all the others.
HOW_TO_START_POSTGRES = (
    "Jeśli serwer nie działa (po restarcie maszyny nie zawsze wstaje sam), uruchom "
    "usługę PostgreSQL albo `pg_ctl -D <katalog danych> start`, a potem sprawdź adres "
    "w POLISH_LAW_TOOLKIT_DATABASE_URL.  Szczegóły: README, rozdział o bazie danych."
)


def check_database_ready(url: str, connect_timeout_s: int = 10) -> str:
    """One connection before anything starts, and a readable error if it fails.

    Without it a missing address or a stopped server let the web application
    start and answer every page with an unreadable 500.  Goes through a
    throwaway engine with a connect timeout, so that an unreachable host does
    not hang the start and no half-working engine is left in the cache.
    Returns the address without its password.
    """
    safe = safe_url(url) if url else "<brak>"
    if not url:
        raise DatabaseUnavailable(
            "Brak adresu bazy.  Ustaw POLISH_LAW_TOOLKIT_DATABASE_URL w środowisku albo w "
            ".env (wzór: .env.example).")
    probe: Engine | None = None
    try:
        probe = create_engine(url, poolclass=NullPool,
                              connect_args={"connect_timeout": connect_timeout_s})
        with probe.connect() as conn:
            conn.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise DatabaseUnavailable(
            f"Nie można połączyć się z bazą {safe} (limit {connect_timeout_s} s)\n"
            f"  {type(exc).__name__}: {str(exc).splitlines()[0][:300]}\n"
            "Sprawdź, czy PostgreSQL działa i czy adres wskazuje właściwą bazę.\n"
            f"{HOW_TO_START_POSTGRES}"
        ) from exc
    finally:
        if probe is not None:
            probe.dispose()
    # Checked at start so that a database one migration behind says so,
    # instead of failing on the first query that touches a column it does not
    # have.  The core's history only (`db/schema.py`): a module behind its
    # head is switched off by its state until it is updated, and the
    # application starts without it (docs/plan-modularyzacji.md, §5.3).
    from .schema import problems, read_state

    found = problems(read_state(url), modules_too=False)
    if found:
        raise DatabaseUnavailable(
            f"Schemat bazy {safe} nie zgadza się z tym kodem:\n  "
            + "\n  ".join(found)
            + "\nUruchom migrację: python -m polish_law_toolkit migrate "
              "(przed migracją z niescalonej gałęzi zrób `kopia`).")
    return safe
