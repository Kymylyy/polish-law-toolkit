"""One-off: carry an SQLite database of the last SQLite version into PostgreSQL.

The only module left that imports `sqlite3`, and meant to be deleted once the
live database has been moved.  What it promises is narrower than "copies the
data": it copies it, then proves that what is in PostgreSQL is what was in the
file - every table, row for row, by a digest computed on both sides - and says
so or refuses to.

How, and why in this order:

* **The source is opened read-only and immutable** (`mode=ro&immutable=1`), so
  that copying cannot touch it and a server still writing to it cannot be
  half-read.  Stop the servers first; this does not make that safe, it makes
  the file safe.
* **Checks before the first write.**  The version of the file, that every
  table in it is one the target has, that every column is, and that every value
  is of the kind its column holds - SQLite will store text in an integer column
  and PostgreSQL will not.  A refusal after three gigabytes copied is a bad day.
* **Constraints and indexes come off for the load and go back on after.**  Rows
  go in table by table, in no order that satisfies a foreign key (several
  tables refer to themselves, and some to each other), and an index kept up
  to date through three hundred thousand inserts is built far slower than
  built once.  Their definitions are saved in a table of the target first -
  `_transfer_state` - so that a copy interrupted half way can say what to put
  back.
* **Each table is its own transaction**, and the finished ones are recorded.
  `resume=True` starts again at the first unfinished table, which is emptied
  first.  Memory is checked before every batch (`memwatch.Brake`), because this
  is the one job that can bring the shared server down by asking for too much.
* **Ids are kept**, and the identity sequences are set past them afterwards:
  verdict files and exports refer to rows by id.
"""

from __future__ import annotations

import hashlib
import sqlite3
import struct
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import psycopg

from .db import schema
from .memwatch import Brake

SOURCE_VERSION = 20            # `PRAGMA user_version` of the last SQLite build
#: Rows per `COPY`.  Small because the machine has little to spare: a batch is
#: held in memory twice, as SQLite's rows and as the driver's buffer.
BATCH = 5_000

#: Tables SQLite keeps for itself, and the full-text index that PostgreSQL
#: rebuilds from the units.
_IGNORED = ("sqlite_", "units_fts")
STATE = "_transfer_state"


class TransferRefused(RuntimeError):
    """The transfer did not start, or stopped, and the message says why."""


@dataclass
class TableReport:
    name: str
    rows: int = 0
    nul_removed: int = 0
    seconds: float = 0.0
    verified: bool | None = None


@dataclass
class Report:
    tables: list[TableReport] = field(default_factory=list)
    seconds: float = 0.0
    lowest_free_commit: int | None = None

    @property
    def ok(self) -> bool:
        return all(t.verified is not False for t in self.tables)


def _driver_url(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def open_source(path: Path) -> sqlite3.Connection:
    uri = path.resolve().as_uri() + "?mode=ro&immutable=1"
    conn = sqlite3.connect(uri, uri=True)
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version != SOURCE_VERSION:
        raise TransferRefused(
            f"{path} ma user_version {version}, a przenoszenie umie wersję "
            f"{SOURCE_VERSION}. Otwórz go najpierw kodem z main sprzed migracji, "
            "żeby SQLite sam go doprowadził do tej wersji.")
    return conn


def _source_tables(src: sqlite3.Connection) -> dict[str, list[str]]:
    tables: dict[str, list[str]] = {}
    for (name,) in src.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"):
        if name.startswith(_IGNORED):
            continue
        tables[name] = [r[1] for r in src.execute(f'PRAGMA table_info("{name}")')]
    return tables


def _target_tables(pg: psycopg.Connection) -> dict[str, dict[str, str]]:
    rows = pg.execute(
        "SELECT table_name, column_name, data_type FROM information_schema.columns "
        "WHERE table_schema = 'public' AND table_name NOT LIKE 'alembic\\_version%%' "
        "AND table_name NOT IN ('app_modules', %s) "
        "ORDER BY table_name, ordinal_position", (STATE,)).fetchall()
    tables: dict[str, dict[str, str]] = {}
    for table, column, kind in rows:
        tables.setdefault(table, {})[column] = kind
    return tables


def _primary_key(pg: psycopg.Connection, table: str) -> list[str]:
    rows = pg.execute(
        "SELECT a.attname FROM pg_index i "
        "JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey) "
        "WHERE i.indrelid = %s::regclass AND i.indisprimary "
        "ORDER BY array_position(i.indkey::int[], a.attnum::int)", (table,)).fetchall()
    return [r[0] for r in rows]


#: What SQLite may hold in a column, by what the PostgreSQL column is.
_ACCEPTS = {
    "integer": ("integer", "null"), "bigint": ("integer", "null"),
    "double precision": ("real", "integer", "null"),
    "real": ("real", "integer", "null"),
    "text": ("text", "integer", "real", "null"),
    "bytea": ("blob", "null"),
}


def _check_types(src: sqlite3.Connection, table: str, columns: list[str],
                 kinds: dict[str, str]) -> list[str]:
    """Columns holding a value PostgreSQL would refuse, one line each.

    One scan of the table for all its columns together.  The first version
    asked one question per column, which reads a table of two million rows
    - and every text in it - as many times as it has columns, and took a
    quarter of an hour over the real file before it had written a thing.
    """
    problems = []
    checked: list[tuple[str, tuple[str, ...]]] = []
    for column in columns:
        allowed = _ACCEPTS.get(kinds[column])
        if allowed is None:
            problems.append(f"{table}.{column}: typ {kinds[column]!r} nieobsługiwany")
        else:
            checked.append((column, allowed))
    if not checked:
        return problems
    # `typeof(x) NOT IN (...)` per column, as a count, in a single pass.
    counts = ", ".join(
        f'SUM(typeof("{c}") NOT IN ({", ".join(repr(a) for a in allowed)}))'
        for c, allowed in checked)
    row = src.execute(f'SELECT {counts} FROM "{table}"').fetchone()
    for (column, allowed), bad in zip(checked, row):
        if bad:
            # Only now, for a column known to be wrong, ask what it holds.
            found = ", ".join(f"{n}x {t}" for t, n in src.execute(
                f'SELECT typeof("{column}"), COUNT(*) FROM "{table}" '
                f"WHERE typeof(\"{column}\") NOT IN ({', '.join(repr(a) for a in allowed)}) GROUP BY 1"))
            problems.append(f"{table}.{column}: {bad} wartości niewłaściwego typu ({found}), "
                            f"kolumna ({kinds[column]}) przyjmuje {', '.join(allowed)}")
    return problems


def _schema_state(pg: psycopg.Connection) -> dict[str, str | None]:
    """`schema.read_state`, through the connection this transfer already holds."""
    state: dict[str, str | None] = {}
    for (name,) in pg.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
            "AND tablename LIKE 'alembic\\_version%%'").fetchall():
        part = "legacy" if name == schema.LEGACY_TABLE else name[len(schema.LEGACY_TABLE) + 1:]
        row = pg.execute(f'SELECT version_num FROM "{name}"').fetchone()
        state[part] = row[0] if row else None
    return state


#: Tables a migration seeds with a row, so a freshly migrated database is not
#: empty in them.  Each is truncated before its table is copied, so the seed is
#: replaced by the file's row and does not make the target "not empty".
_SEEDED = frozenset({"change_journal_state", "sync_instance"})


def preflight(src: sqlite3.Connection, pg: psycopg.Connection, *,
              resume: bool, say: Callable[[str], None]) -> dict[str, list[str]]:
    """Everything that can be known before writing; raises `TransferRefused`."""
    if not resume and pg.execute("SELECT to_regclass(%s)", (STATE,)).fetchone()[0] is not None:
        raise TransferRefused(
            f"W bazie jest już {STATE}: poprzednie przenoszenie nie skończyło się. "
            "Użyj --wznow albo załóż bazę od nowa.")
    # Every part's schema, the modules' included: the file holds the tables of
    # all of them, and a target without one would refuse its rows halfway.
    found = schema.problems(_schema_state(pg), wanted=schema.parts()[1:])
    if found:
        raise TransferRefused(
            "Schemat bazy docelowej nie jest gotowy: " + " ".join(found)
            + " Uruchom python -m polish_law_toolkit migrate (moduły: panel modułów).")
    source, target = _source_tables(src), _target_tables(pg)
    problems: list[str] = []
    for table, columns in source.items():
        if table not in target:
            problems.append(f"tabela {table} jest w pliku, a nie ma jej w bazie docelowej")
            continue
        for column in columns:
            if column not in target[table]:
                problems.append(f"kolumna {table}.{column} jest w pliku, a nie ma jej w bazie")
    if not problems:
        bad = src.execute("PRAGMA foreign_key_check").fetchall()
        if bad:
            problems.append(f"{len(bad)} wierszy łamie klucz obcy w pliku "
                            f"(np. {tuple(bad[0])}); PostgreSQL by ich nie przyjął")
    if not problems:
        for table, columns in source.items():
            problems += _check_types(src, table, columns, target[table])
    if not resume and not problems:
        for table in source:
            if table in _SEEDED:
                continue
            if pg.execute(f'SELECT EXISTS (SELECT 1 FROM "{table}")').fetchone()[0]:
                problems.append(f"baza docelowa nie jest pusta: {table} ma wiersze")
                break
    if problems:
        raise TransferRefused("Przeniesienia nie zaczynam:\n  " + "\n  ".join(problems))
    for table in target:
        if table not in source:
            say(f"  uwaga: pliku brakuje tabeli {table}; zostanie pusta")
    return source


# ------------------------------------------------------------------ the state


def _ensure_state(pg: psycopg.Connection) -> bool:
    """Make the state table; True if it was new (nothing taken off yet)."""
    existed = pg.execute("SELECT to_regclass(%s)", (STATE,)).fetchone()[0] is not None
    if not existed:
        pg.execute(f"CREATE TABLE {STATE} (item TEXT PRIMARY KEY, kind TEXT NOT NULL, "
                   "ddl TEXT, position SERIAL)")
    return not existed


def _take_constraints_off(pg: psycopg.Connection, say: Callable[[str], None]) -> None:
    for table, name, definition in pg.execute(
            "SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid) "
            "FROM pg_constraint WHERE contype = 'f' AND connamespace = 'public'::regnamespace "
            "ORDER BY conrelid::regclass::text, conname").fetchall():
        pg.execute(f"INSERT INTO {STATE} (item, kind, ddl) VALUES (%s, 'fk', %s)",
                   (f"fk:{table}:{name}",
                    f'ALTER TABLE "{table}" ADD CONSTRAINT "{name}" {definition}'))
        pg.execute(f'ALTER TABLE "{table}" DROP CONSTRAINT "{name}"')
    for name, definition in pg.execute(
            "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public' "
            "AND tablename NOT LIKE 'alembic\\_version%%' AND tablename NOT IN ('app_modules', %s) "
            "AND indexname NOT IN "
            "(SELECT conname FROM pg_constraint WHERE connamespace = 'public'::regnamespace "
            "AND contype IN ('p', 'u')) ORDER BY indexname", (STATE,)).fetchall():
        pg.execute(f"INSERT INTO {STATE} (item, kind, ddl) VALUES (%s, 'index', %s)",
                   (f"index:{name}", definition))
        pg.execute(f'DROP INDEX "{name}"')
    say("  zdjęto klucze obce i indeksy na czas ładowania")


def _done(pg: psycopg.Connection) -> set[str]:
    return {r[0] for r in pg.execute(f"SELECT item FROM {STATE} WHERE kind = 'done'")}


# ------------------------------------------------------------------- copying


def _clean(row: tuple, counter: list[int]) -> tuple:
    out = list(row)
    for i, value in enumerate(out):
        if isinstance(value, str) and "\x00" in value:
            out[i] = value.replace("\x00", "")
            counter[0] += 1
    return tuple(out)


def _copy_table(src: sqlite3.Connection, pg: psycopg.Connection, table: str,
                columns: list[str], brake: Brake, batch: int) -> TableReport:
    report = TableReport(table)
    started = time.perf_counter()
    names = ", ".join(f'"{c}"' for c in columns)
    removed = [0]
    with pg.transaction():
        # The file's rows are copied as they are.  A trigger of the table (the
        # row version it bumps, the text key it derives from the act row that may
        # not have been copied yet) would write other values than the file holds
        # and the verification would rightly fail; it is switched back on in the
        # same transaction, so a failed copy leaves the table as it was.
        pg.execute(f'ALTER TABLE "{table}" DISABLE TRIGGER USER')
        pg.execute(f'TRUNCATE "{table}" CASCADE')
        cursor = src.execute(f'SELECT {names} FROM "{table}"')
        while True:
            rows = cursor.fetchmany(batch)
            if not rows:
                break
            brake.checkpoint()
            with pg.cursor() as cur, cur.copy(f'COPY "{table}" ({names}) FROM STDIN') as copy:
                for row in rows:
                    copy.write_row(_clean(row, removed))
            report.rows += len(rows)
        pg.execute(f'ALTER TABLE "{table}" ENABLE TRIGGER USER')
        pg.execute(f"INSERT INTO {STATE} (item, kind) VALUES (%s, 'done')", (table,))
    report.nul_removed = removed[0]
    report.seconds = time.perf_counter() - started
    return report


def _set_sequences(pg: psycopg.Connection, kinds: dict[str, dict[str, str]]) -> None:
    for table, columns in kinds.items():
        if "id" not in columns:
            continue
        sequence = pg.execute("SELECT pg_get_serial_sequence(%s, 'id')", (f'"{table}"',)).fetchone()[0]
        if sequence:
            pg.execute("SELECT setval(%s, (SELECT COALESCE(MAX(id), 0) + 1 FROM " + f'"{table}"' + "), false)",
                       (sequence,))


def _put_back(pg: psycopg.Connection, brake: Brake, say: Callable[[str], None]) -> None:
    for kind, label in (("index", "indeks"), ("fk", "klucz obcy")):
        for item, ddl in pg.execute(
                f"SELECT item, ddl FROM {STATE} WHERE kind = %s ORDER BY position", (kind,)).fetchall():
            brake.checkpoint()
            started = time.perf_counter()
            pg.execute(ddl)
            pg.execute(f"DELETE FROM {STATE} WHERE item = %s", (item,))
            say(f"  {label} {item.split(':', 1)[1]} ({time.perf_counter() - started:.1f} s)")


# ------------------------------------------------------------- verification


def _canonical(value: Any, kind: str) -> bytes:
    """One value as bytes, the same from either side.

    By the *column's* type, not the value's: SQLite will hand back the integer
    5 from a text column where PostgreSQL holds the text "5", and they are the
    same datum.
    """
    if value is None:
        return b"N"
    if kind == "double precision":
        return b"f" + repr(float(value)).encode()
    if kind == "real":
        # Single precision: the file's double and what the column hands back
        # are the same datum only once both are rounded to four bytes.
        return b"f" + repr(struct.unpack("f", struct.pack("f", float(value)))[0]).encode()
    if kind == "bytea":
        return b"b" + bytes(value).hex().encode()
    if kind in ("integer", "bigint"):
        return b"i" + str(int(value)).encode()
    text = value if isinstance(value, str) else str(value)
    return b"s" + text.replace("\x00", "").encode("utf-8")


def _digest(rows, kinds: list[str]) -> tuple[int, str]:
    digest, count = hashlib.sha256(), 0
    for row in rows:
        for value, kind in zip(row, kinds):
            part = _canonical(value, kind)
            digest.update(len(part).to_bytes(4, "big"))
            digest.update(part)
        count += 1
    return count, digest.hexdigest()


def _verify_table(src: sqlite3.Connection, pg: psycopg.Connection, table: str,
                  columns: list[str], kinds: dict[str, str], key: list[str]) -> bool:
    names = ", ".join(f'"{c}"' for c in columns)
    order = ", ".join(f'"{c}"' for c in key)
    column_kinds = [kinds[c] for c in columns]
    mine = _digest(src.execute(f'SELECT {names} FROM "{table}" ORDER BY {order}'), column_kinds)
    with pg.transaction():
        with pg.cursor(name="transfer_verify") as cur:
            cur.itersize = 5000
            cur.execute(f'SELECT {names} FROM "{table}" ORDER BY {order}')
            theirs = _digest(cur, column_kinds)
    return mine == theirs


# --------------------------------------------------------------------- main


def transfer(source: Path, url: str, *, brake: Brake | None = None, resume: bool = False,
             batch: int = BATCH, verify: bool = True,
             say: Callable[[str], None] = print) -> Report:
    brake = brake or Brake(say=say)
    started = time.perf_counter()
    report = Report()
    src = open_source(source)
    try:
        with psycopg.connect(_driver_url(url), autocommit=True,
                             application_name="polish_law_toolkit-transfer") as pg:
            # Session settings, not the server's: an index built from three
            # hundred thousand rows asks for as much as it is allowed.
            pg.execute("SET maintenance_work_mem = '256MB'")
            pg.execute("SET max_parallel_maintenance_workers = 0")
            pg.execute("SET max_parallel_workers_per_gather = 0")
            tables = preflight(src, pg, resume=resume, say=say)
            fresh = _ensure_state(pg)
            if fresh:
                _take_constraints_off(pg, say)
            elif not resume:
                raise TransferRefused(
                    f"W bazie jest już {STATE}: poprzednie przenoszenie nie skończyło się. "
                    "Użyj --wznow albo załóż bazę od nowa.")
            finished = _done(pg)
            for table, columns in tables.items():
                if table in finished:
                    say(f"  {table}: już przeniesiona")
                    continue
                done = _copy_table(src, pg, table, columns, brake, batch)
                say(f"  {table}: {done.rows} wierszy, {done.seconds:.1f} s"
                    + (f", usunięto {done.nul_removed} znaków NUL" if done.nul_removed else ""))
                report.tables.append(done)
            _set_sequences(pg, _target_tables(pg))
            _put_back(pg, brake, say)
            for table in tables:
                brake.checkpoint()
                pg.execute(f'ANALYZE "{table}"')
            if verify:
                kinds = _target_tables(pg)
                by_name = {t.name: t for t in report.tables}
                for table, columns in tables.items():
                    brake.checkpoint()
                    key = _primary_key(pg, table)
                    if not key:
                        raise TransferRefused(f"{table} nie ma klucza głównego; nie umiem jej zweryfikować")
                    ok = _verify_table(src, pg, table, columns, kinds[table], key)
                    if table in by_name:
                        by_name[table].verified = ok
                    else:
                        report.tables.append(TableReport(table, verified=ok))
                    say(f"  weryfikacja {table}: {'zgodna' if ok else 'RÓŻNICA'}")
            if report.ok:
                pg.execute(f"DROP TABLE IF EXISTS {STATE}")
    finally:
        src.close()
    report.seconds = time.perf_counter() - started
    report.lowest_free_commit = brake.lowest if brake.lowest != 1 << 62 else None
    return report
