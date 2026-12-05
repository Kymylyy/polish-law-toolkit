"""A SQLite file with the same tables and rows as a PostgreSQL database.

For the transfer tests only: they need the thing the transfer reads - an SQLite
database of the last SQLite version - and the schema of that version no longer
exists as code.  This builds one from the current schema, which is the same
tables, column for column, and from rows the application itself wrote.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import psycopg

_TYPES = {"integer": "INTEGER", "bigint": "INTEGER", "double precision": "REAL", "real": "REAL",
          "text": "TEXT", "bytea": "BLOB"}


def mirror(pg_url: str, path: Path, *, version: int = 20) -> dict[str, int]:
    """Copy every table of `pg_url` into a new SQLite file; returns rows per table."""
    counts: dict[str, int] = {}
    with psycopg.connect(pg_url.replace("postgresql+psycopg://", "postgresql://"),
                         autocommit=True) as pg, sqlite3.connect(path) as lite:
        tables = [r[0] for r in pg.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
            "AND tablename NOT LIKE 'alembic\\_version%%' AND tablename <> 'app_modules' "
            "ORDER BY tablename")]
        for table in tables:
            columns = pg.execute(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = %s ORDER BY ordinal_position",
                (table,)).fetchall()
            if any(kind not in _TYPES for _, kind in columns):
                # A table with a boolean or a timestamp is newer than the SQLite
                # file the transfer exists for (which has none), and the transfer
                # refuses what it has no rule for; the mirror leaves it out.
                continue
            key = [r[0] for r in pg.execute(
                "SELECT a.attname FROM pg_index i JOIN pg_attribute a "
                "ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey) "
                "WHERE i.indrelid = %s::regclass AND i.indisprimary", (table,))]
            definition = ", ".join(f'"{name}" {_TYPES[kind]}' for name, kind in columns)
            if key:
                definition += ", PRIMARY KEY (" + ", ".join(f'"{k}"' for k in key) + ")"
            # The real file declares its foreign keys, and `PRAGMA
            # foreign_key_check` - which the transfer relies on - reads them.
            for (clause,) in pg.execute(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE contype = 'f' AND conrelid = %s::regclass", (table,)):
                definition += ", " + clause
            lite.execute(f'CREATE TABLE "{table}" ({definition})')
            names = ", ".join(f'"{name}"' for name, _ in columns)
            rows = pg.execute(f'SELECT {names} FROM "{table}"').fetchall()
            if rows:
                lite.executemany(
                    f'INSERT INTO "{table}" ({names}) VALUES ({", ".join("?" * len(columns))})',
                    rows)
            counts[table] = len(rows)
        lite.execute(f"PRAGMA user_version = {version}")
    return counts
