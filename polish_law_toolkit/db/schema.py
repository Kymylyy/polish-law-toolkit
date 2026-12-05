"""The schema as histories: the core's, and one per module.

Until the split into a core and modules the schema was one Alembic history in
one table, `alembic_version`.  It is now one history per part
(docs/plan-modularyzacji.md, §4): the core's in `db/migrations/`, each
module's in `modules/<name>/migrations/`, each with **its own version table**
(`alembic_version_core`, `alembic_version_unified`, ...).

Why not one history with branches: then every head stands in one table, and a
database installed with every module, opened by a copy of the code without
a module's directory, would hold a revision whose script is not there -
and Alembic refuses to upgrade anything while it cannot place a revision it
was given.  Separate version tables make a missing module invisible to every
other history.  The order between parts is by construction rather than by
`depends_on`: the core migrates first, then the modules, in the registry's
order, and a module's tables refer only to the core's (`tests/test_schema.py`).

Three facts about a module are read from the database, not from settings:

* **installed** - its version table exists;
* **current** - that table holds the head of its history;
* **active** - its row in `app_modules` says so (`c0003`).

The first two belong here; the third is the modules panel's.

**The transition.**  A database still in the old arrangement - one
`alembic_version` - is first brought to the last old revision (`0002`) by the
old history, kept in `migrations/legacy/` for no other purpose, and then
*re-stamped*: every object already exists, so nothing is created or dropped;
the version tables of all four parts are written and the old one removed.
`kopia` first, always - a revision `main` does not know stops its preflight.

The old history is not part of every copy of the code: a published copy is a
fresh installation, which has no database in the old arrangement, and does
not carry the directory (`polish_law_toolkit.publication.NEVER_PUBLISHED`).  Without
it there is nothing to adopt, and `migrate` goes straight to the new
histories; a database that *is* in the old arrangement is then refused by
name instead of being migrated on top of itself.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, pool, text

from .. import modules

ROOT = Path(__file__).resolve().parents[2]
CORE_DIR = Path(__file__).resolve().parent / "migrations"
LEGACY_DIR = CORE_DIR / "legacy"

#: The one table the old arrangement kept its single revision in.
LEGACY_TABLE = "alembic_version"
#: The revision every database in the old arrangement is brought to before it
#: is re-stamped - the last one that arrangement had.
LEGACY_HEAD = "0002"
#: What the old `0002` amounts to in the core's history.  A module says what
#: it amounts to in its own (`Module.legacy_stamp`), so that this names no
#: module; a database made before the split holds the tables of every module,
#: and the copy of the code that re-stamps it stamps the ones it has.
CORE_LEGACY_STAMP = "c0002"


def legacy_history_present() -> bool:
    """Whether this copy of the code still holds the old history, by which a
    database in the old arrangement is brought to the point it is re-stamped
    from."""
    return (LEGACY_DIR / "env.py").is_file()


def legacy_stamps() -> dict[str, str]:
    """Part -> the revision a database in the old arrangement is stamped with."""
    return {"core": CORE_LEGACY_STAMP,
            **{m.name: m.legacy_stamp for m in modules.present() if m.legacy_stamp}}


def version_table(part: str) -> str:
    """Where one part records its revision."""
    return LEGACY_TABLE if part == "legacy" else f"{LEGACY_TABLE}_{part}"


def script_location(part: str) -> Path:
    if part == "core":
        return CORE_DIR
    if part == "legacy":
        return LEGACY_DIR
    return Path(modules.load(f"polish_law_toolkit.modules.{part}").__file__).resolve().parent / "migrations"


def parts() -> list[str]:
    """The core and every module present that has a schema, in migration order."""
    return ["core"] + [m.name for m in modules.present()
                       if (script_location(m.name) / "env.py").is_file()]


def config(part: str, url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(script_location(part)))
    cfg.attributes["url"] = url
    cfg.attributes["part"] = part
    return cfg


def head(part: str) -> str:
    """The revision this copy of the code expects one part to be at."""
    script = ScriptDirectory(str(script_location(part)))
    heads = script.get_heads()
    if len(heads) != 1:
        raise RuntimeError(f"Historia migracji części {part!r} ma {len(heads)} głowy: {heads}")
    return heads[0]


def run_env(context: Any, *, part: str) -> None:
    """What every `env.py` does: migrate one part, in its own version table.

    The address comes from `config.attributes` when `schema.migrate` runs the
    history, from `-x url=...` when somebody runs Alembic by hand, and from
    `Settings` otherwise - the same one the application opens, so a migration
    cannot be run against a database the application would not use by
    accident.
    """
    cfg = context.config
    url = (cfg.attributes.get("url")
           or context.get_x_argument(as_dictionary=True).get("url"))
    if not url:
        from ..config import Settings

        url = Settings().database_url
    if not url:
        raise SystemExit(
            "Brak adresu bazy: ustaw POLISH_LAW_TOOLKIT_DATABASE_URL (zob. .env.example).")
    table = version_table(cfg.attributes.get("part") or part)
    if context.is_offline_mode():
        context.configure(url=url, literal_binds=True, version_table=table,
                          dialect_opts={"paramstyle": "named"})
        with context.begin_transaction():
            context.run_migrations()
        return
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, version_table=table)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


# ------------------------------------------------------------------- reading


def _engine(url: str):
    return create_engine(url, poolclass=pool.NullPool)


def read_state(url: str) -> dict[str, str | None]:
    """Every version table in the database, by part, with its revision.

    `legacy` is there when the old `alembic_version` is.  A part with no
    version table is absent from the answer - not installed.
    """
    engine = _engine(url)
    try:
        with engine.connect() as conn:
            tables = set(inspect(conn).get_table_names())
            found: dict[str, str | None] = {}
            for name in sorted(tables):
                if name != LEGACY_TABLE and not name.startswith(LEGACY_TABLE + "_"):
                    continue
                part = "legacy" if name == LEGACY_TABLE else name[len(LEGACY_TABLE) + 1:]
                found[part] = conn.execute(text(f'SELECT version_num FROM "{name}"')).scalar()
            return found
    finally:
        engine.dispose()


def problems(state: dict[str, str | None], *, wanted: Iterable[str] | None = None,
             modules_too: bool = True) -> list[str]:
    """What stands between this database and this copy of the code, in words.

    The core must be at its head; every module present that is installed must
    be at its head too.  `wanted` adds modules that must be installed as well
    (the transfer from SQLite needs every one of them).

    `modules_too=False` asks only what stops the application from starting:
    the old arrangement and the core.  A module behind its head does not - it
    is off until somebody updates it (`modules/state.py`, "wymaga
    aktualizacji"), and one module out of date must not keep another, or the
    core, from working.
    """
    out: list[str] = []
    if "legacy" in state:
        out.append("Baza jest w układzie sprzed podziału na moduły (jedna tabela "
                   "alembic_version). Zrób kopię i uruchom migrację.")
        return out
    if state.get("core") != head("core"):
        out.append(f"Rdzeń jest w rewizji {state.get('core')!r}, a ten kod oczekuje "
                   f"{head('core')!r}.")
    if not modules_too:
        return out
    for part in parts()[1:]:
        if part not in state:
            if wanted is not None and part in wanted:
                out.append(f"Moduł {part!r} nie jest zainstalowany.")
            continue
        if state[part] != head(part):
            out.append(f"Moduł {part!r} jest w rewizji {state[part]!r}, a ten kod "
                       f"oczekuje {head(part)!r}.")
    return out


def bookkeeping_tables(names: Iterable[str]) -> set[str]:
    """Of these table names, the ones that record the schema rather than data."""
    return {n for n in names
            if n == LEGACY_TABLE or n.startswith(LEGACY_TABLE + "_") or n == "app_modules"}


# ------------------------------------------------------------------- writing


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def upgrade(url: str, part: str) -> None:
    """Bring one part to its head, creating its version table if it has none."""
    command.upgrade(config(part, url), "head")


def _record_installed(url: str, names: Iterable[str]) -> None:
    """Mark these modules as installed and switched on, where not yet recorded."""
    engine = _engine(url)
    try:
        with engine.begin() as conn:
            for name in names:
                conn.execute(text(
                    "INSERT INTO app_modules (name, active, changed_at) "
                    "VALUES (:name, TRUE, :at) ON CONFLICT (name) DO NOTHING"),
                    {"name": name, "at": _now()})
    finally:
        engine.dispose()


def transition(url: str) -> list[str]:
    """Move a database from the old single history to the per-part histories.

    Brings it to `LEGACY_HEAD` by the old history first, so a database at
    `0001` takes the same road as one at `0002`, then writes every part's
    version table and drops the old one, in one transaction: nothing is
    created and nothing dropped but the bookkeeping.  Returns the parts
    stamped.
    """
    command.upgrade(config("legacy", url), LEGACY_HEAD)
    engine = _engine(url)
    try:
        with engine.begin() as conn:
            stamps = legacy_stamps()
            for part, revision in stamps.items():
                table = version_table(part)
                conn.execute(text(
                    f'CREATE TABLE IF NOT EXISTS "{table}" ('
                    "version_num VARCHAR(32) NOT NULL, "
                    f'CONSTRAINT "{table}_pkc" PRIMARY KEY (version_num))'))
                conn.execute(text(f'DELETE FROM "{table}"'))
                conn.execute(text(f'INSERT INTO "{table}" (version_num) VALUES (:r)'),
                             {"r": revision})
            conn.execute(text(f'DROP TABLE "{LEGACY_TABLE}"'))
    finally:
        engine.dispose()
    return list(stamps)


def migrate(url: str, *, install: Iterable[str] | str | None = None) -> dict[str, str | None]:
    """Bring the database to what this copy of the code expects.

    * A database in the old arrangement is re-stamped first (`transition`),
      and every module it held is recorded as installed and on.
    * The core is brought to its head.
    * Every module present that is installed is brought to its head.
    * `install` names modules to install as well - `"all"` for every module
      present.  With `None`, a database that had no schema at all gets the
      basic installation (`Module.base`); one that had a schema gets nothing
      it did not have, because installing a module is the panel's decision.

    Returns the state the database is left in.
    """
    state = read_state(url)
    fresh = not state
    if "legacy" in state and not legacy_history_present():
        raise RuntimeError(
            "Baza jest w układzie sprzed podziału na moduły, a ta kopia kodu nie ma "
            "starej historii migracji (polish_law_toolkit/db/migrations/legacy/), więc nie ma "
            "jak jej przepisać. Użyj pełnego repozytorium albo świeżej bazy.")
    if "legacy" in state:
        stamped = transition(url)
        upgrade(url, "core")
        # The modules among what was stamped - the core is not a module and
        # has no row: it cannot be switched off.
        _record_installed(url, [part for part in stamped if part != "core"])
        state = read_state(url)
    else:
        upgrade(url, "core")
    present = parts()[1:]
    if install == "all":
        wanted = set(present)
    elif install is None:
        wanted = {m.name for m in modules.present() if m.base} if fresh else set()
    else:
        wanted = set(install)
    unknown = wanted - set(present)
    if unknown:
        raise ValueError(f"Nie ma tu katalogu modułu: {', '.join(sorted(unknown))}")
    newly = []
    for part in present:
        if part in state or part in wanted:
            upgrade(url, part)
            if part not in state:
                newly.append(part)
    _record_installed(url, newly)
    return read_state(url)


def downgrade(url: str, part: str) -> None:
    """Take one module's schema away entirely - the panel's "usuń dane modułu".

    Its history's `downgrade` drops its tables; its version table and its row
    in `app_modules` go after.  Never for the core, whose history has no
    way back but a copy.
    """
    if part == "core":
        raise ValueError("Schematu rdzenia nie cofa się - wraca się do kopii.")
    command.downgrade(config(part, url), "base")
    engine = _engine(url)
    try:
        with engine.begin() as conn:
            conn.execute(text(f'DROP TABLE IF EXISTS "{version_table(part)}"'))
            conn.execute(text("DELETE FROM app_modules WHERE name = :n"), {"n": part})
    finally:
        engine.dispose()
