"""What state each module is in, read from the database.

The registry says which modules' code is here; this says what the database
holds of each and whether it is switched on (docs/plan-modularyzacji.md,
§5.3).  The two together give one of six states:

==================== ======= ============== =========== ===========================
state                code    version table  `active`    what the application does
==================== ======= ============== =========== ===========================
nieobecny            no      no             -           nothing; the panel omits it
do instalacji        yes     no             -           routes answer "not installed"
aktywny              yes     at the head    true        works
wyłączony            yes     at the head    false       like "do instalacji"; data stays
wymaga aktualizacji  yes     not the head   either      off until updated; server starts
osierocony           no      yes            either      ignored; the panel warns
==================== ======= ============== =========== ===========================

Read from the database rather than a settings file because the database is
shared by every server and worktree on this machine, and the schema of a
module is one for all of them.  So it is also read *again*: another server may
have switched a module off a second ago.  `DatabaseSource` keeps the answer for
a few seconds - long enough that a page does not ask twice, short enough that
a change elsewhere is seen at once by anybody looking.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from . import Module, is_pinned_off, present

#: The states, in the words the interface uses (`cards/states.py` spells
#: them for display).
ABSENT = "nieobecny"
TO_INSTALL = "do-instalacji"
ACTIVE = "aktywny"
OFF = "wylaczony"
OUTDATED = "wymaga-aktualizacji"
ORPHANED = "osierocony"
PINNED = "wylaczony-srodowisko"

LABELS = {
    TO_INSTALL: "do instalacji",
    ACTIVE: "aktywny",
    OFF: "wyłączony",
    OUTDATED: "wymaga aktualizacji",
    ORPHANED: "osierocony",
    PINNED: "wyłączony przez środowisko",
}

#: How long an answer stands for.  A request reads the state several times -
#: the gate, the navigation, the cards - and must not query it each time.
TTL_S = 5.0

_VERSION_TABLE = "alembic_version"


@dataclass(frozen=True)
class ModuleState:
    """One module as the code and the database see it together."""

    name: str
    state: str
    #: The descriptor, where the module's directory is here.
    module: Module | None
    #: The revision its history is at in this database, or `None` where it
    #: has no version table - not installed.
    installed: str | None
    #: The revision this copy of the code expects, where the code is here.
    expected: str | None
    #: `app_modules.active`, where there is a row.
    active: bool | None
    changed_at: str | None = None
    run_id: int | None = None

    @property
    def label(self) -> str:
        return LABELS.get(self.state, self.state)


@lru_cache(maxsize=None)
def _head(part: str) -> str:
    from ..db.schema import head

    return head(part)


def versions(db) -> dict[str, str | None]:
    """Every part's revision in this database, by the name of its version
    table - the core's among them."""
    return _version_tables(db)


def _version_tables(db) -> dict[str, str | None]:
    rows = db.conn.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
        "AND tablename LIKE 'alembic\\_version\\_%%'").fetchall()
    found: dict[str, str | None] = {}
    for (table,) in rows:
        part = table[len(_VERSION_TABLE) + 1:]
        found[part] = db.conn.execute(f'SELECT version_num FROM "{table}"').fetchone()
        found[part] = found[part][0] if found[part] else None
    return found


def _records(db) -> dict[str, Any]:
    if db.conn.execute("SELECT to_regclass('app_modules')").fetchone()[0] is None:
        return {}
    return {row["name"]: row for row in db.conn.execute(
        "SELECT name, active, changed_at, run_id FROM app_modules").fetchall()}


def read(db) -> dict[str, ModuleState]:
    """Every module present or recorded, by name, in the registry's order -
    orphans after."""
    versions = _version_tables(db)
    records = _records(db)
    db.conn.rollback()
    out: dict[str, ModuleState] = {}
    for module in present():
        installed = versions.get(module.name)
        expected = _head(module.name) if _has_history(module.name) else None
        record = records.get(module.name)
        active = bool(record["active"]) if record is not None else None
        if module.name not in versions:
            state = TO_INSTALL
        elif installed != expected:
            state = OUTDATED
        elif is_pinned_off(module):
            # Whatever the table says for every server: this process's
            # environment keeps it off, and nothing on a page can change that.
            state = PINNED
        elif active is False:
            state = OFF
        else:
            # Installed and current with no row is a database migrated before
            # `app_modules` knew of it: on, as `migrate` would have recorded.
            state = ACTIVE
        out[module.name] = ModuleState(
            name=module.name, state=state, module=module, installed=installed,
            expected=expected, active=active,
            changed_at=record["changed_at"] if record is not None else None,
            run_id=record["run_id"] if record is not None else None)
    for name in sorted(set(versions) - set(out) - {"core"}):
        record = records.get(name)
        out[name] = ModuleState(
            name=name, state=ORPHANED, module=None, installed=versions[name],
            expected=None, active=bool(record["active"]) if record is not None else None)
    return out


def _has_history(name: str) -> bool:
    from ..db.schema import parts

    return name in parts()


class DatabaseSource:
    """The registry's state source (`modules.use_state`) for one database.

    Answers which modules are active, remembering the answer for `TTL_S`.
    An answer it cannot get - the database refused - is `None`, which the
    registry reads as "every module present": the page that follows will
    fail on the database anyway, and say so better than a missing tab would.
    """

    def __init__(self, url: str, ttl: float = TTL_S):
        self.url = url
        self.ttl = ttl
        self._lock = threading.Lock()
        self._at = 0.0
        self._answer: set[str] | None = None

    def __call__(self) -> set[str] | None:
        with self._lock:
            if self._answer is not None and time.monotonic() - self._at < self.ttl:
                return self._answer
        try:
            from ..db import Database

            with Database(self.url) as db:
                states = read(db)
        except Exception:                     # noqa: BLE001 - see the docstring
            return None
        answer = {name for name, st in states.items() if st.state == ACTIVE}
        with self._lock:
            self._answer, self._at = answer, time.monotonic()
        return answer

    def forget(self) -> None:
        """Ask the database again next time - after this process changed it."""
        with self._lock:
            self._answer = None


def install_source(url: str) -> DatabaseSource:
    """Make this process's registry follow `url`'s module states."""
    from . import use_state

    source = DatabaseSource(url)
    use_state(source)
    return source


def forget() -> None:
    """Drop the remembered answer of the installed source, if it is ours."""
    from . import _state_source

    if isinstance(_state_source, DatabaseSource):
        _state_source.forget()
