"""Opening the database.

Part of `Database`; `db/__init__.py` says why it is a mixin.

The schema is not made here any more.  It used to be: every `Database` replayed
the DDL (or asked the file whether it had to), so a test could point at an empty
directory and start writing.  Under PostgreSQL the schema belongs to Alembic
(`migrations/`), is applied once by `python -m polish_law_toolkit migrate`, and is only
*checked* when the application starts (`engine.check_database_ready`).
"""

from __future__ import annotations

import os
from typing import Callable

from .conn import Conn
from .engine import get_engine


class Connection:
    conn: Conn

    #: How many connections this process has opened.  The test suite compares it
    #: before and after a test to know whether the database was touched and so
    #: has to be emptied.
    opened = 0

    #: Installed by the test suite and nowhere else.  A path was once the whole
    #: address of a database, and some seventy tests still name one
    #: (`Database(tmp_path / "acts.sqlite3")`); the suite maps it to a database
    #: of its own on the test server.  Without it a path is an error, so no
    #: caller can end up with a database it did not mean.
    path_resolver: Callable[[os.PathLike], str] | None = None

    def __init__(self, target: str | os.PathLike, shared: bool = False):
        """Open a connection from the pool of the database at `target`.

        `shared` lets one connection be used from more than one thread.
        Off by default, and deliberately: a connection that belongs to its
        thread is a connection nobody can accidentally use from two at once,
        and the web application opens one per request anyway.  The one caller
        that turns it on is a module's exporter, which renders
        thousands of pages through a test client that dispatches them to a
        pool - and which must not take a connection per page.  Its requests
        run one at a time, so the connection is shared in sequence, not in
        parallel.  (psycopg connections are safe to hand between threads, so
        the flag no longer changes anything but says what the caller does.)
        """
        if isinstance(target, os.PathLike):
            if self.path_resolver is None:
                raise TypeError(
                    "Database wants the address of a PostgreSQL database "
                    f"(Settings.database_url), not the path {os.fspath(target)!r}.")
            target = self.path_resolver(target)
        self.url = str(target)
        self.shared = shared
        self.conn = Conn(get_engine(self.url).raw_connection())
        Connection.opened += 1

    def name_session(self, name: str) -> None:
        """Say in `pg_stat_activity` whose connection this is.

        A job's child process names its session after the run, so that when the
        run is stopped the server-side half of it can be found and ended -
        killing the process does not stop a statement the server is already
        executing for it.
        """
        self.conn.execute("SELECT set_config('application_name', %s, false)", (name,))
        self._named = True

    _named = False

    def close(self) -> None:
        if self._named:
            # `application_name` belongs to the server-side session, which the pool
            # keeps after this object is closed.  A name left on it would make the
            # next user of that connection look like this run's session: a sweep
            # for "sessions of run 1" would find it (and end it), or take a run as
            # still alive that has none.  A process that ends takes its sessions
            # with it, which is why only an in-process job ever showed this.
            try:
                self.conn.execute("RESET application_name")
                self.conn.commit()
            except Exception:  # noqa: BLE001 - a broken connection is discarded by the pool
                pass
        self.conn.close()

    def __enter__(self) -> "Database":
        return self  # type: ignore[return-value]

    def __exit__(self, *exc: object) -> None:
        self.close()
