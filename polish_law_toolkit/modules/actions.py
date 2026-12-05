"""What the modules panel can do to a module, and when it must refuse.

One function per action, called the same way from the three places that offer
it - the panel's button (through a background job), the job itself and the
`moduly` command - so that none of them has a version of the rules that
drifts (docs/plan-modularyzacji.md, §6.2).

* **zainstaluj** - the module's history to its head, which creates its
  tables, and the module recorded as on.  A copy of the database first.
* **aktualizuj** - the history to its head, `active` untouched.
* **wlacz** / **wylacz** - only `app_modules.active`; schema and data stay.
* **usun-dane** - only for a module switched off: its stored texts, in
  batches, then its history down to nothing, which drops its tables.  A copy
  first, always, and the module's name typed by whoever asked.

Every action that changes the schema runs under `jobs.import_lock` as a run of
its own, claimed on one target (`TARGET`): DDL must not run beside an import
writing to the same tables, and two servers must not change modules at once.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from . import get, present, state as states
from .state import ACTIVE, OFF, OUTDATED, TO_INSTALL

#: The actions, by the words the panel and the command use.
INSTALL, UPDATE, ENABLE, DISABLE, REMOVE = (
    "zainstaluj", "aktualizuj", "wlacz", "wylacz", "usun-dane")
ACTIONS = (INSTALL, UPDATE, ENABLE, DISABLE, REMOVE)

#: How each is named on a button.
LABELS = {
    INSTALL: "Zainstaluj i włącz",
    UPDATE: "Aktualizuj schemat",
    ENABLE: "Włącz",
    DISABLE: "Wyłącz",
    REMOVE: "Usuń dane modułu",
}

#: Which actions make sense in which state - what the panel offers.
OFFERED = {
    TO_INSTALL: (INSTALL,),
    ACTIVE: (DISABLE,),
    OFF: (ENABLE, REMOVE),
    OUTDATED: (UPDATE,),
}

#: The actions that change the schema, and so take a copy and the lock.
SCHEMA_ACTIONS = frozenset({INSTALL, UPDATE, REMOVE})

#: What a run changing modules holds as its `import_runs.target`.
TARGET = "moduły"

#: Stored texts are deleted this many at a time: the reconstructed versions of
#: the CIT are hundreds of thousands of units, and the machine's memory is
#: short (CLAUDE.md, "Pamięć").
BATCH = 50


@dataclass(frozen=True)
class Outcome:
    name: str
    action: str
    note: str


def refusal(db, name: str, action: str, *, confirm: str = "") -> str | None:
    """Why this action may not be taken now, in words - or `None`."""
    module = get(name)
    if module is None:
        return f"Nie ma tu katalogu modułu {name!r}."
    if action not in ACTIONS:
        return f"Nie ma działania {action!r}."
    found = states.read(db)
    current = found[name].state
    if action not in OFFERED.get(current, ()):
        return (f"Moduł „{module.label}” jest teraz w stanie „{states.LABELS[current]}” "
                f"- „{LABELS[action]}” nie jest w nim możliwe.")
    if action in (INSTALL, ENABLE):
        missing = [r for r in module.requires if found.get(r) is None
                   or found[r].state != ACTIVE]
        if missing:
            return (f"Moduł „{module.label}” wymaga modułów: {', '.join(missing)} - "
                    "najpierw włącz je.")
    if action == DISABLE:
        dependants = [m.label for m in present() if name in m.requires
                      and found[m.name].state == ACTIVE]
        if dependants:
            return (f"Na module „{module.label}” stoją włączone moduły: "
                    f"{', '.join(dependants)} - najpierw wyłącz je.")
        busy = _busy(db, name)
        if busy:
            return busy
    if action == REMOVE and confirm != name:
        return (f"Usunięcie danych modułu trzeba potwierdzić, wpisując jego nazwę "
                f"({name}).")
    return None


def _busy(db, name: str) -> str | None:
    """A job of this module queued or under way - it would lose its tables'
    meaning halfway, or the answers it waits for would come back to nobody."""
    from . import load, contributions

    own: set[str] = set()
    for owner, spec in contributions("jobs"):
        if owner.name == name:
            own |= set(load(spec))
    for run in db.running_runs():
        if run["job"] in own:
            return (f"Moduł ma zadanie w toku albo w kolejce (przebieg {run['id']}) - "
                    "zaczekaj, aż się skończy, albo je zatrzymaj.")
    for blocker in [load(spec) for owner, spec in contributions("disable_blockers")
                    if owner.name == name]:
        reason = blocker(db)
        if reason:
            return reason
    return None


def perform(url: str, name: str, action: str, *, run_id: int | None = None,
            backup: Callable[[], object] | None = None) -> Outcome:
    """Do it.  `backup` takes the copy before a schema action; the caller
    supplies it so the terminal, the job and the tests can each say how."""
    from ..db import Database, schema
    from ..rows import now

    if action in SCHEMA_ACTIONS and backup is not None:
        backup()
    if action == INSTALL:
        schema.migrate(url, install=[name])
        note = "Zainstalowano i włączono."
    elif action == UPDATE:
        schema.upgrade(url, name)
        note = f"Schemat w rewizji {schema.head(name)}."
    elif action == REMOVE:
        removed = _remove_texts(url, name)
        schema.downgrade(url, name)
        note = f"Usunięto dane modułu: tekstów {removed} i jego tabele."
    else:
        note = "Włączono." if action == ENABLE else "Wyłączono."
    if action != REMOVE:
        with Database(url) as db:
            with db.conn:
                # Integers compared rather than booleans passed: `Conn` hands a
                # Python bool over as a number, as `sqlite3` did.
                db.conn.execute(
                    "INSERT INTO app_modules (name, active, changed_at, run_id) "
                    "VALUES (%s, %s = 1, %s, %s) ON CONFLICT (name) DO UPDATE SET "
                    "active = CASE WHEN %s = 1 THEN app_modules.active "
                    "ELSE EXCLUDED.active END, "
                    "changed_at = EXCLUDED.changed_at, run_id = EXCLUDED.run_id",
                    (name, int(action != DISABLE), now(), run_id, int(action == UPDATE)))
    states.forget()
    return Outcome(name, action, note)


def _remove_texts(url: str, name: str) -> int:
    """Delete the stored texts this module owns, a batch at a time.

    Which texts those are, the module says (`Module.owned_texts`, a condition
    on `act_texts t`).  Units, source lines, checks and differences go with
    them by cascade.
    """
    from ..db import Database
    from . import load

    module = get(name)
    conditions = [load(spec).format(t="t") for spec in module.owned_texts] if module else []
    if not conditions:
        return 0
    where = " OR ".join(f"({c})" for c in conditions)
    removed = 0
    with Database(url) as db:
        while True:
            with db.conn:
                ids = [r[0] for r in db.conn.execute(
                    f"SELECT t.id FROM act_texts t WHERE {where} LIMIT %s",
                    (BATCH,)).fetchall()]
                if not ids:
                    break
                db.conn.execute("DELETE FROM act_texts WHERE id = ANY(%s)", (ids,))
            removed += len(ids)
    return removed


# ------------------------------------------------------------------ the job


def claim(db, name: str, action: str):
    """The run for one action, or who holds the target - see `TARGET`."""
    return db.claim_run(f"{action} {name}", None, None, target=TARGET,
                        kind="update", job="moduly")


def job_body(settings, run_id: int, reference: str, *, action: str = "",
             confirm: str = ""):
    """The background job `moduly`: one action on module `reference`.

    Asks `refusal` again: between the click and the job the state may have
    changed - another server, another tab.  A schema action takes a copy of
    the database first (`kopia`), which is the only way back from one.
    """

    def body(db, client) -> None:                     # noqa: ARG001 - the job signature
        reason = refusal(db, reference, action, confirm=confirm)
        if reason:
            db.finish_run(run_id, "error", error=reason)
            return
        db.update_run_progress(run_id, f"{LABELS[action]}: {reference}")
        outcome = perform(settings.database_url, reference, action, run_id=run_id,
                          backup=_backup(settings) if action in SCHEMA_ACTIONS else None)
        db.finish_run(run_id, "ok", stats={"moduł": reference, "działanie": action,
                                           "wynik": outcome.note})

    return body


def _backup(settings) -> Callable[[], object]:
    """`kopia`, with the same memory check the command makes first."""

    def take() -> object:
        from ..cli.commands.database import backups_dir, make_backup

        return make_backup(settings.database_url, backups_dir(settings))

    return take


def start_job(settings, run_id: int, name: str, action: str, *, confirm: str = "") -> None:
    from ..jobs import runner

    runner.start(settings, run_id, "moduly", name, {"action": action, "confirm": confirm})
