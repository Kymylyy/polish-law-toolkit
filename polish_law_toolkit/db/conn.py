"""The connection object that `Database.conn` is, and the errors it can raise.

It keeps the semantics of :mod:`sqlite3`, which is what the package was written
against, wherever psycopg's differ and the code relies on it.  There are four
places, and each is a decision rather than an accident:

* **A read does not open a transaction; the first write does.**  psycopg
  opens one on any statement, which would leave every page's read-only
  connection `idle in transaction` - holding locks that stop a migration, a
  `TRUNCATE` or a `DROP DATABASE` - until the connection was closed.  So the
  driver connection runs in autocommit and `execute` sends `BEGIN` itself
  before the first INSERT/UPDATE/DELETE.  `commit()` and `rollback()` then do
  what they did: end the transaction if one is open, and do nothing if not.
* **`with db.conn:` commits or rolls back and does not close.**  That is what
  the twenty-odd call sites mean by it.  psycopg's own `with conn:` closes.
* **A row is a `Row`** (`_row.py`), read by position and by name.
* **`bool` is a number and text has no NUL.**  Columns for flags are
  `INTEGER`, and PostgreSQL will not store a NUL byte in text - which a PDF's
  text layer occasionally contains.  Both are handled in the driver's
  adapters, once, instead of at every write.
"""

from __future__ import annotations

import re
from typing import Any, Iterable

import psycopg
from psycopg import errors as pgerrors
from psycopg import pq
from psycopg.types.numeric import Int2Dumper
from psycopg.types.string import StrDumperUnknown

from ._row import row_factory

#: The exceptions the code catches by name, kept in one place so that a change
#: of driver is a change of these lines.
IntegrityError = pgerrors.IntegrityError
UniqueViolation = pgerrors.UniqueViolation
OperationalError = psycopg.OperationalError

_STARTS_WRITING = re.compile(r"\s*(INSERT|UPDATE|DELETE|TRUNCATE|CREATE|ALTER|DROP)\b", re.I)
_CTE = re.compile(r"\s*WITH\b", re.I)
_CTE_WRITES = re.compile(r"\b(INSERT|UPDATE|DELETE)\b", re.I)


class _CleanStr(StrDumperUnknown):
    """Text with its NUL bytes taken out; PostgreSQL has no place for them."""

    def dump(self, obj: str) -> bytes:  # type: ignore[override]
        return super().dump(obj.replace("\x00", "") if "\x00" in obj else obj)


def _writes(sql: str) -> bool:
    return bool(_STARTS_WRITING.match(sql)
                or (_CTE.match(sql) and _CTE_WRITES.search(sql)))


class Conn:
    """A pooled PostgreSQL connection with the surface the package uses."""

    def __init__(self, fairy: Any):
        self._fairy = fairy
        self._raw: psycopg.Connection = fairy.driver_connection
        self._raw.autocommit = True
        adapters = self._raw.adapters
        adapters.register_dumper(bool, Int2Dumper)
        adapters.register_dumper(str, _CleanStr)

    def _begin_if_writing(self, sql: str) -> None:
        if (self._raw.info.transaction_status == pq.TransactionStatus.IDLE
                and _writes(sql)):
            self._raw.execute("BEGIN")

    def execute(self, sql: str, params: Any = None) -> psycopg.Cursor:
        self._begin_if_writing(sql)
        cur = self._raw.cursor(row_factory=row_factory)
        cur.execute(sql, params)
        return cur

    def executemany(self, sql: str, rows: Iterable[Any]) -> psycopg.Cursor:
        self._begin_if_writing(sql)
        cur = self._raw.cursor(row_factory=row_factory)
        cur.executemany(sql, rows)
        return cur

    def commit(self) -> None:
        self._raw.commit()

    def rollback(self) -> None:
        self._raw.rollback()

    @property
    def in_transaction(self) -> bool:
        return self._raw.info.transaction_status != pq.TransactionStatus.IDLE

    def close(self) -> None:
        """Roll back anything left open and hand the connection back to the pool."""
        fairy, self._fairy = self._fairy, None
        if fairy is None:
            return
        try:
            status = self._raw.info.transaction_status
            # A connection the server has ended (its backend terminated) reports BAD
            # once anything has touched it; there is nothing to roll back, and trying
            # raises.  The pool finds it dead on the next loan (`pool_pre_ping`).
            if status not in (pq.TransactionStatus.IDLE, pq.TransactionStatus.UNKNOWN):
                self._raw.rollback()
            # The pool lends it to whoever asks next, and that may be code that
            # expects the driver's default.
            if status != pq.TransactionStatus.UNKNOWN:
                self._raw.autocommit = False
        finally:
            fairy.close()

    def __enter__(self) -> "Conn":
        return self

    def __exit__(self, exc_type: Any, *_: Any) -> None:
        if exc_type is None:
            self.commit()
        else:
            self.rollback()
