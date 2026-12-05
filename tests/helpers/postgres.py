"""Making, emptying and dropping the databases the suite runs on.

Built on what running the suite against one shared server for months has
taught: a database of the run's own, so that sessions started from different
worktrees can run pytest at once; a sweep of the ones a killed run left
behind; an emptying step with a lock timeout, so that a connection a test
leaked fails the suite in seconds instead of hanging it.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path

import psycopg
from sqlalchemy import create_engine, pool, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[2]

#: A database older than this was left by a run that did not finish.
ORPHAN_AGE_S = 3 * 3600

_NAME = re.compile(r"^sejm_test_[a-z0-9_]*?(\d{10})_\d+$")

#: The character classification the run's databases are made with - the same
#: Polish one as the real database, so that case-folding and the diacritics in
#: search behave as they do there.  Windows and Linux name that locale
#: differently, and a database cannot be created under a name the server's
#: system does not know; `POLISH_LAW_TOOLKIT_TEST_LC_CTYPE` overrides both.
LC_CTYPE = os.environ.get("POLISH_LAW_TOOLKIT_TEST_LC_CTYPE") or (
    "Polish_Poland.1250" if sys.platform == "win32" else "pl_PL.UTF-8")


def driver_url(url: str) -> str:
    """The SQLAlchemy URL as psycopg wants it."""
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def with_database(url: str, name: str) -> str:
    return make_url(url).set(database=name).render_as_string(hide_password=False)


def _admin(url: str) -> psycopg.Connection:
    return psycopg.connect(driver_url(with_database(url, "postgres")), autocommit=True)


def unique_name(kind: str) -> str:
    return f"sejm_test_{kind}_{int(time.time())}_{os.getpid()}"


def create_database(url: str, name: str, template: str | None = None) -> None:
    with _admin(url) as conn:
        if template is None:
            conn.execute(
                f'CREATE DATABASE "{name}" TEMPLATE template0 ENCODING \'UTF8\' '
                f"LC_COLLATE 'C' LC_CTYPE '{LC_CTYPE}'")
        else:
            conn.execute(f'CREATE DATABASE "{name}" TEMPLATE "{template}"')


def drop_database(url: str, name: str) -> None:
    """Drop a database, `FORCE` included - it removes this suite's own sessions."""
    try:
        with _admin(url) as conn:
            conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    except psycopg.Error:
        # A teardown must not turn a finished run red; the next run's sweep
        # takes what is left.
        pass


def sweep_orphans(url: str) -> None:
    now = time.time()
    with _admin(url) as conn:
        names = [r[0] for r in conn.execute(
            "SELECT datname FROM pg_database WHERE datname LIKE 'sejm\\_test\\_%'")]
    for name in names:
        match = _NAME.match(name)
        if match and now - int(match.group(1)) > ORPHAN_AGE_S:
            drop_database(url, name)


#: `POLISH_LAW_TOOLKIT_MODULY` as the run started, read once.  The template is migrated
#: lazily - by the first test that opens a database - and a test may narrow
#: the variable for itself (the tests of an installation with a module
#: switched off); without
#: this, that test's narrowing would become the whole run's schema.
_RUN_MODULES = os.environ.get("POLISH_LAW_TOOLKIT_MODULY")


def migrate(url: str) -> None:
    """Bring a database to the head of every history, the way an operator would.

    Every module present is installed - not only the basic installation a
    fresh database gets from `migrate` - because the suite tests every module
    whose directory is here.  `POLISH_LAW_TOOLKIT_MODULY`, as the run was started with
    it, narrows that like it narrows everything else, so a run of the
    published copy builds a database without the tables of a module that is
    not in it.  In a
    child process, so that Alembic's state stays out of the suite's.
    """
    env = {key: value for key, value in os.environ.items() if key != "POLISH_LAW_TOOLKIT_MODULY"}
    if _RUN_MODULES is not None:
        env["POLISH_LAW_TOOLKIT_MODULY"] = _RUN_MODULES
    subprocess.run(
        [sys.executable, "-c",
         "import sys; from polish_law_toolkit.db.schema import migrate; "
         "migrate(sys.argv[1], install='all')", url],
        cwd=ROOT, check=True, capture_output=True, text=True,
        env={**env, "PYTHONPATH": str(ROOT)})


def empty(url: str) -> None:
    """Remove every row from every table and restart the identity sequences.

    A rollback is not enough: the code under test commits, and its job
    threads open connections of their own.  `lock_timeout` is what makes a
    session a test left open in a transaction an error here rather than a
    wait without end - `TRUNCATE` takes an exclusive lock, so one such session
    stops it for ever, and a run that is stuck looks from outside exactly like
    one that is working.
    """
    with psycopg.connect(driver_url(url), autocommit=True) as conn:
        # The version tables and `app_modules` say what is installed, not what
        # a test wrote; emptying them would uninstall the modules under the
        # next test.
        tables = [r[0] for r in conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
            "AND tablename NOT LIKE 'alembic\\_version%%' AND tablename <> 'app_modules'")]
        conn.execute("SET lock_timeout = 5000")
        conn.execute("TRUNCATE " + ", ".join(f'"{t}"' for t in tables)
                     + " RESTART IDENTITY CASCADE")


def end_stray_sessions(url: str) -> int:
    """Terminate sessions of this database that are doing something or hold a
    transaction open - the leftovers of a test - and leave the idle pooled ones.
    """
    name = make_url(url).database
    with _admin(url) as conn:
        rows = conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = %s AND pid <> pg_backend_pid() AND state <> 'idle'",
            (name,)).fetchall()
    return len(rows)


# ------------------------------------------------------------ the catalogue


def rows(url: str, sql: str) -> list[tuple]:
    engine = create_engine(url, poolclass=pool.NullPool)
    try:
        with engine.connect() as conn:
            return [tuple(r) for r in conn.execute(text(sql))]
    finally:
        engine.dispose()


def catalogue(url: str) -> dict[str, list[tuple]]:
    """Everything the schema consists of, as the server describes it, minus
    the bookkeeping - the version tables and `app_modules`, which exist only
    in the new arrangement and are what the arrangement *is*.

    Columns are compared by name and not by their place in the table: a column
    a module adds to a core table (one `import_runs` once had, dropped from the
    core by a later revision and added again by the module's own history) stands last
    where the old single history put it in the middle, and the place says
    nothing about the schema - no query of ours names a column by position."""
    skip = ("('alembic_version', 'app_modules') "
            "AND {col} NOT LIKE 'alembic\\_version\\_%'")
    return {
        "columns": rows(url, f"""
            SELECT table_name, column_name, data_type,
                   column_default, is_nullable
              FROM information_schema.columns
             WHERE table_schema = 'public' AND table_name NOT IN {skip.format(col='table_name')}
             ORDER BY table_name, column_name"""),
        "constraints": rows(url, f"""
            SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid)
              FROM pg_constraint
             WHERE connamespace = 'public'::regnamespace
               AND conrelid::regclass::text NOT IN {skip.format(col='conrelid::regclass::text')}
             ORDER BY 1, 2"""),
        "indexes": rows(url, f"""
            SELECT tablename, indexname, indexdef FROM pg_indexes
             WHERE schemaname = 'public' AND tablename NOT IN {skip.format(col='tablename')}
             ORDER BY 1, 2"""),
        "functions": rows(url, """
            SELECT proname, pg_get_functiondef(p.oid) FROM pg_proc p
             WHERE pronamespace = 'public'::regnamespace ORDER BY 1"""),
        "text_search": rows(url, """
            SELECT cfgname FROM pg_ts_config
             WHERE cfgnamespace = 'public'::regnamespace ORDER BY 1"""),
        "extensions": rows(url, "SELECT extname FROM pg_extension ORDER BY 1"),
    }
