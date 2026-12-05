"""The database as an object of care: its schema, its copies, its memory, its move.

`migrate` brings the schema to the revision this code expects.  `kopia` is the
thing that replaces the hand-made `acts.sqlite3.pre-*.bak` files: one dump
before a session that may do harm, restorable by one command.  `pamiec`
watches what has already brought the server down.  `przenies` is the one-off
move from the SQLite file.
"""

from __future__ import annotations

import argparse
import csv
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import psycopg
from sqlalchemy.engine import make_url

from ...config import settings_from_args
from ...db.engine import DatabaseUnavailable, check_database_ready, safe_url
from ...memwatch import (GIB, Brake, MemoryExhausted, describe, private_by_name,
                         read_memory, server_crashes)
from ..output import _print

REPO = Path(__file__).resolve().parents[3]
KEEP = 5


# -------------------------------------------------------------------- migrate


def cmd_migrate(args: argparse.Namespace) -> int:
    """Every history of the schema to its head - the core's and each installed module's.

    A fresh database gets the basic installation; a database in the
    arrangement from before the split into modules is moved to the new one
    first.  Installing a module that is not installed yet is the modules
    panel's decision, not this command's (`db/schema.py`).
    """
    from ...db.schema import migrate

    settings = settings_from_args(args.data_dir)
    if not settings.database_url:
        _print("Brak adresu bazy: ustaw POLISH_LAW_TOOLKIT_DATABASE_URL (zob. .env.example).")
        return 2
    _print(f"Migruję {safe_url(settings.database_url)}")
    try:
        state = migrate(settings.database_url)
    except Exception as exc:          # noqa: BLE001 - said, and the exit code says it too
        _print(f"Migracja nie powiodła się: {type(exc).__name__}: {exc}")
        return 1
    for part, revision in sorted(state.items()):
        _print(f"  {part}: {revision}")
    return 0


# ---------------------------------------------------------------------- kopia


# Where PostgreSQL's tools sit when the installer did not put them on PATH.
# Homebrew's versioned formulae (`postgresql@16`) are keg-only, so on a Mac
# `pg_dump` is usually found only here; the order prefers the newest version.
PG_BIN_GLOBS = (
    "C:/PostgreSQL/*/bin",
    "/opt/homebrew/opt/postgresql*/bin",
    "/usr/local/opt/postgresql*/bin",
    "/Library/PostgreSQL/*/bin",
    "/Applications/Postgres.app/Contents/Versions/*/bin",
)


def pg_tool(name: str) -> str:
    """Where `pg_dump` and `pg_restore` live: `POLISH_LAW_TOOLKIT_PG_BIN`, the path, or the usual install."""
    exe = name + (".exe" if sys.platform == "win32" else "")
    for folder in filter(None, [os.environ.get("POLISH_LAW_TOOLKIT_PG_BIN")]):
        if (Path(folder) / exe).is_file():
            return str(Path(folder) / exe)
    found = shutil.which(name)
    if found:
        return found
    for pattern in PG_BIN_GLOBS:
        anchor = Path(pattern).anchor
        parts = Path(pattern).relative_to(anchor).as_posix() if anchor else pattern
        for candidate in sorted(Path(anchor or ".").glob(parts), reverse=True):
            if (candidate / exe).is_file():
                return str(candidate / exe)
    raise FileNotFoundError(
        f"Nie znajduję {name}; ustaw POLISH_LAW_TOOLKIT_PG_BIN na katalog bin PostgreSQL.")


def _connection_args(url: str) -> tuple[list[str], dict[str, str]]:
    parsed = make_url(url)
    args = ["-h", parsed.host or "127.0.0.1", "-p", str(parsed.port or 5432),
            "-U", parsed.username or "postgres"]
    env = {**os.environ, **({"PGPASSWORD": parsed.password} if parsed.password else {})}
    return args, env


def backups_dir(settings) -> Path:
    return settings.root / "kopie"


def rotate(folder: Path, keep: int = KEEP) -> list[Path]:
    """Remove all but the newest `keep` dumps; returns what was removed."""
    dumps = sorted(folder.glob("sejm-*.dump"))
    gone = dumps[:-keep] if keep and len(dumps) > keep else []
    for path in gone:
        path.unlink()
    return gone


def make_backup(url: str, folder: Path, *, keep: int = KEEP, brake: Brake | None = None) -> Path:
    """`pg_dump -Fc` of the database into `folder`, then the old ones rotated away.

    Custom format: compressed, and restorable in parallel and selectively.  A
    dump reads one consistent snapshot, so it can run beside a job that is
    writing - which is the point of taking it before a session and not after.
    """
    (brake or Brake()).checkpoint()
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"sejm-{datetime.now():%Y%m%d-%H%M%S}.dump"
    conn, env = _connection_args(url)
    database = make_url(url).database
    done = subprocess.run([pg_tool("pg_dump"), *conn, "-Fc", "-Z", "6", "-f", str(out), database],
                          env=env, capture_output=True, text=True)
    if done.returncode != 0:
        out.unlink(missing_ok=True)
        raise RuntimeError(f"pg_dump nie powiódł się: {done.stderr.strip()[:500]}")
    rotate(folder, keep)
    return out


def restore_backup(url: str, dump: Path, *, jobs: int = 2, brake: Brake | None = None) -> None:
    """Drop the database and make it again from `dump`.

    Recreated with the locale it had, read before it is dropped: a database
    made with another collation would sort every text differently.  `-j 2` and
    not more - every worker is a process with its own working memory, on a
    machine that has already run out once.
    """
    parsed = make_url(url)
    database = parsed.database
    admin = parsed.set(database="postgres").render_as_string(hide_password=False)
    with psycopg.connect(admin.replace("postgresql+psycopg://", "postgresql://"),
                         autocommit=True) as conn:
        row = conn.execute(
            "SELECT datcollate, datctype, pg_encoding_to_char(encoding) "
            "FROM pg_database WHERE datname = %s", (database,)).fetchone()
        collate, ctype, encoding = row or ("C", "C", "UTF8")
        (brake or Brake()).checkpoint()
        conn.execute(f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)')
        conn.execute(f'CREATE DATABASE "{database}" TEMPLATE template0 '
                     f"ENCODING '{encoding}' LC_COLLATE '{collate}' LC_CTYPE '{ctype}'")
    args, env = _connection_args(url)
    done = subprocess.run([pg_tool("pg_restore"), *args, "-j", str(jobs), "-d", database,
                           "--no-owner", str(dump)], env=env, capture_output=True, text=True)
    if done.returncode != 0:
        raise RuntimeError(f"pg_restore nie powiódł się: {done.stderr.strip()[:500]}")


def cmd_kopia(args: argparse.Namespace) -> int:
    settings = settings_from_args(args.data_dir)
    started = time.perf_counter()
    try:
        if args.przywroc:
            dump = Path(args.przywroc)
            if not dump.is_file():
                _print(f"Nie ma pliku {dump}")
                return 2
            _print(f"Przywracam {safe_url(settings.database_url)} z {dump} ...")
            restore_backup(settings.database_url, dump, jobs=args.jobs)
            _print(f"Gotowe w {time.perf_counter() - started:.0f} s.")
        else:
            out = make_backup(settings.database_url, backups_dir(settings), keep=args.zachowaj)
            _print(f"Kopia: {out} ({out.stat().st_size / 1024 ** 2:.0f} MB, "
                   f"{time.perf_counter() - started:.0f} s)")
    except (RuntimeError, FileNotFoundError, MemoryExhausted) as exc:
        _print(str(exc))
        return 1
    return 0


# --------------------------------------------------------------------- pamiec


def _backends(url: str) -> str:
    try:
        with psycopg.connect(url.replace("postgresql+psycopg://", "postgresql://"),
                             autocommit=True, connect_timeout=3) as conn:
            rows = conn.execute(
                "SELECT datname, COUNT(*), COUNT(*) FILTER (WHERE state = 'idle in transaction') "
                "FROM pg_stat_activity WHERE datname IS NOT NULL GROUP BY datname "
                "ORDER BY datname").fetchall()
        return " ".join(f"{d}:{n}" + (f"(!{i})" if i else "") for d, n, i in rows) or "-"
    except psycopg.Error:
        return "brak połączenia"


def cmd_pamiec(args: argparse.Namespace) -> int:
    """Print the memory the server dies of, once or on an interval."""
    settings = settings_from_args(args.data_dir)
    if args.sprawdz:
        memory = read_memory()
        _print(describe(memory))
        _print(f"  PostgreSQL (pamięć prywatna procesów): {private_by_name('postgres.exe') / GIB:.2f} GB")
        _print(f"  sesje: {_backends(settings.database_url)}")
        if memory.commit_free < Brake().warn_free:
            _print(f"Za mało: poniżej {Brake().warn_free / GIB:.0f} GB wolnego commitu "
                   "nie zaczynam ciężkiego kroku.")
            return 1
        return 0

    started = time.time()
    lowest, peak_pg = 1 << 62, 0
    writer = None
    handle = None
    if args.csv:
        path = Path(args.csv)
        path.parent.mkdir(parents=True, exist_ok=True)
        handle = path.open("a", newline="", encoding="utf-8")
        writer = csv.writer(handle)
        if path.stat().st_size == 0:
            writer.writerow(["czas", "commit_wolny_GB", "ram_wolny_GB", "postgres_prywatna_GB", "sesje"])
    log_dir = Path(args.log) if args.log else Path("C:/PostgreSQL/17/data/log")
    try:
        while True:
            memory = read_memory()
            postgres = private_by_name("postgres.exe")
            lowest, peak_pg = min(lowest, memory.commit_free), max(peak_pg, postgres)
            sessions = _backends(settings.database_url)
            stamp = datetime.now().strftime("%H:%M:%S")
            _print(f"{stamp}  {describe(memory)}  postgres {postgres / GIB:.2f} GB  [{sessions}]")
            if writer:
                writer.writerow([stamp, f"{memory.commit_free / GIB:.2f}",
                                 f"{memory.physical_free / GIB:.2f}", f"{postgres / GIB:.2f}", sessions])
                handle.flush()
            for line in server_crashes(log_dir, started):
                _print(f"  !! {line}")
            if args.raz:
                break
            time.sleep(args.co)
    except KeyboardInterrupt:
        pass
    finally:
        if handle:
            handle.close()
    _print(f"Najmniej wolnego commitu: {lowest / GIB:.2f} GB; szczyt PostgreSQL: {peak_pg / GIB:.2f} GB")
    return 0


# -------------------------------------------------------------------- przenies


def cmd_przenies(args: argparse.Namespace) -> int:
    from ...transfer import TransferRefused, transfer

    settings = settings_from_args(args.data_dir)
    try:
        check_database_ready(settings.database_url)
        report = transfer(Path(args.plik), settings.database_url,
                          resume=args.wznow, verify=not args.bez_weryfikacji, say=_print)
    except (TransferRefused, DatabaseUnavailable) as exc:
        _print(str(exc))
        return 1
    except MemoryExhausted as exc:
        _print(str(exc))
        _print("Wznów tym samym poleceniem z --wznow.")
        return 3
    low = f", najmniej wolnego commitu {report.lowest_free_commit / GIB:.2f} GB" \
        if report.lowest_free_commit else ""
    _print(f"{'Zgodne' if report.ok else 'RÓŻNICE'}: {len(report.tables)} tabel w "
           f"{report.seconds:.0f} s{low}.")
    return 0 if report.ok else 1


# -------------------------------------------------------------------- pliki


def cmd_pliki(args: argparse.Namespace) -> int:
    """`pliki status` counts what each place holds; `pliki przenies` moves the files across."""
    from ...filestore import FileStore

    settings = settings_from_args(args.data_dir)
    store = FileStore(settings)
    if args.pliki_command == "status":
        counts = store.count()
        _print("Nowe pliki zapisują się: " + ("w PostgreSQL" if store.in_postgres else "na dysku"))
        _print(f"  dysk:       {counts['disk_files']} plików, {counts['disk_bytes'] / 1024 ** 2:.1f} MB")
        _print(f"  PostgreSQL: {counts['postgres_files']} plików, {counts['postgres_bytes'] / 1024 ** 2:.1f} MB")
        return 0
    if args.do_postgresa == args.na_dysk:
        _print("Wybierz kierunek: --do-postgresa albo --na-dysk.")
        return 1
    say = lambda text: _print("  " + text)      # noqa: E731
    if args.do_postgresa:
        moved = store.move_to_postgres(remove_from_disk=args.usun_zrodlo, progress=say)
        target = "do PostgreSQL"
    else:
        moved = store.move_to_disk(remove_from_postgres=args.usun_zrodlo, progress=say)
        target = "na dysk"
    _print(f"Przeniesiono {target}: {moved.files} plików ({moved.bytes / 1024 ** 2:.1f} MB), "
           f"{moved.skipped} już tam było.")
    return 0
