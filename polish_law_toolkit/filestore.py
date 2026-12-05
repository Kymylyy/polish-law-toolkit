"""Where the downloaded source files live: on disk, or in the database.

Everything the importer downloads - the PDFs and HTML of acts, of the acts
that change them, the files a package brings - goes into `Settings.cache_dir`, keyed by
`<publisher>/<year>/<position>/<file>`.  A machine that has the database but not
much disk, or whose data has to move as one thing (`kopia`), may rather keep them
in a table (`stored_files`).  This module is the one place that knows which, so
that a reader asks for "the file at this path" and does not care.

The path stays the key in both places: a caller builds the same
`cache_dir / publisher / year / position / name` it always did, and `FileStore`
turns it into a key relative to `cache_dir`.  That keeps the many callers that
only ever pass such a path (and the columns that store one) as they were.

The two places are not exclusive.  The setting decides where a *write* goes;
a *read* looks there first and then in the other place.  Turning the setting on
therefore does not hide what is already on disk, and turning it off does not
lose what is in the database - `przenies` moves files across when somebody wants
the old place emptied.  Only paths under `cache_dir` are the store's; every other
path (the module archives) is plain disk, and `manages` says so.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from .fileio import write_atomically


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())


@dataclass
class Moved:
    files: int = 0
    bytes: int = 0
    skipped: int = 0


class FileStore:
    """Read and write the files under `settings.cache_dir`, in the place the settings name."""

    def __init__(self, settings) -> None:
        self.settings = settings

    # ------------------------------------------------------------------ where

    @property
    def in_postgres(self) -> bool:
        return bool(getattr(self.settings, "files_in_postgres", 0))

    def key(self, path: Path | str) -> str | None:
        """The key of `path` (relative to `cache_dir`, with slashes), or `None` for a path that is not the cache's."""
        try:
            return Path(path).resolve().relative_to(self.settings.cache_dir.resolve()).as_posix()
        except (ValueError, OSError):
            return None

    def manages(self, root: Path) -> bool:
        """Whether `root` is the folder this store may keep in the database."""
        try:
            return root.resolve() == self.settings.cache_dir.resolve()
        except OSError:
            return False

    def _database(self):
        from .db import Database

        return Database(self.settings.database_url)

    def _query(self, run: Callable, db=None):
        """Run `run(db)`, on the connection given or on one of its own that is closed after.

        A database that cannot be reached is an absent file when only a read of the *other*
        place is asked for - see `_fallback`.
        """
        if db is not None:
            return run(db)
        with self._database() as own:
            return run(own)

    # ------------------------------------------------------------------ reading

    def _from_database(self, key: str, db=None) -> bytes | None:
        row = self._query(lambda d: d.conn.execute(
            "SELECT content FROM stored_files WHERE path = %s", (key,)).fetchone(), db)
        return bytes(row[0]) if row is not None else None

    def _from_disk(self, path: Path) -> bytes | None:
        try:
            if path.is_file() and path.stat().st_size:
                return path.read_bytes()
        except OSError:
            return None
        return None

    def read(self, path: Path, *, db=None) -> bytes | None:
        """The file's bytes, or `None`.  Looks in the configured place first, then in the other."""
        key = self.key(path)
        if key is None:
            return self._from_disk(path)
        order = (("db", "disk") if self.in_postgres else ("disk", "db"))
        for place in order:
            if place == "disk":
                held = self._from_disk(path)
            else:
                try:
                    held = self._from_database(key, db)
                except Exception:       # noqa: BLE001 - see below
                    # When the files are meant to be on disk and the database is not
                    # there, a missing file is the honest answer; it is the caller's
                    # to download again.  When they are meant to be in the database a
                    # failure is real and must not look like an empty cache.
                    if self.in_postgres:
                        raise
                    held = None
            if held is not None:
                return held
        return None

    def has(self, path: Path, *, db=None) -> bool:
        """Whether the file exists, without reading it (a PDF is megabytes, and a package asks of thousands)."""
        try:
            if path.is_file() and path.stat().st_size:
                return True
        except OSError:
            pass
        key = self.key(path)
        if key is None:
            return False
        try:
            return self._query(lambda d: d.conn.execute(
                "SELECT 1 FROM stored_files WHERE path = %s", (key,)).fetchone(), db) is not None
        except Exception:       # noqa: BLE001
            if self.in_postgres:
                raise
            return False

    def sha256(self, path: Path, *, db=None) -> str | None:
        held = self.read(path, db=db)
        return hashlib.sha256(held).hexdigest() if held is not None else None

    def digest_in(self, path: Path, place: str, *, db=None) -> str | None:
        """The checksum of the file as `place` (`"postgres"` or `"dysk"`) holds it, `None` if it does not.

        Asked of one place and not of both: a package decides whether *this* place has the file.
        """
        if place == "dysk":
            if path.is_file() and path.stat().st_size:
                h = hashlib.sha256()
                with path.open("rb") as f:
                    for chunk in iter(lambda: f.read(1 << 20), b""):
                        h.update(chunk)
                return h.hexdigest()
            return None
        key = self.key(path)
        if key is None:
            return None
        row = self._query(lambda d: d.conn.execute(
            "SELECT sha256 FROM stored_files WHERE path = %s", (key,)).fetchone(), db)
        return row[0] if row is not None else None

    def names(self, folder: Path, *, db=None) -> list[Path]:
        """The files directly in `folder`, from both places, sorted by name.

        The paths are those a disk listing would give, whether or not a file is on disk.
        """
        found: set[str] = set()
        if folder.is_dir():
            found.update(p.name for p in folder.iterdir() if p.is_file() and p.stat().st_size)
        key = self.key(folder)
        if key is not None:
            prefix = key.rstrip("/") + "/"
            try:
                rows = self._query(lambda d: d.conn.execute(
                    "SELECT path FROM stored_files WHERE path LIKE %s ESCAPE '\\'",
                    (_like(prefix) + "%",)).fetchall(), db)
            except Exception:       # noqa: BLE001
                if self.in_postgres:
                    raise
                rows = []
            found.update(r[0][len(prefix):] for r in rows if "/" not in r[0][len(prefix):])
        return [folder / name for name in sorted(found)]

    # ------------------------------------------------------------------ writing

    def write(self, path: Path, payload: bytes, *, db=None, to: str | None = None,
              drop_other: bool = True) -> str:
        """Put the file where the settings say (or `to`: `"postgres"` or `"dysk"`).  Returns the place used.

        With `db`, a database write joins that connection's transaction, so a package's file
        and its rows stand or fall together; without it, the write is committed at once.
        """
        place = to or ("postgres" if self.in_postgres else "dysk")
        key = self.key(path)
        if place == "postgres" and key is not None:
            def put(d):
                d.conn.execute(
                    "INSERT INTO stored_files (path, sha256, size, content, stored_at) "
                    "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (path) DO UPDATE SET "
                    "sha256 = EXCLUDED.sha256, size = EXCLUDED.size, "
                    "content = EXCLUDED.content, stored_at = EXCLUDED.stored_at",
                    (key, hashlib.sha256(payload).hexdigest(), len(payload), payload, _now()))
                if db is None:
                    d.conn.commit()
            self._query(put, db)
            # One copy: a file that was on disk and is now in the database is not read from the old one.
            if drop_other:
                path.unlink(missing_ok=True)
            return "postgres"
        write_atomically(path, payload)
        if key is not None and drop_other:
            def drop(d):
                d.conn.execute("DELETE FROM stored_files WHERE path = %s", (key,))
                if db is None:
                    d.conn.commit()
            try:
                self._query(drop, db)
            except Exception:       # noqa: BLE001 - no database is fine for a disk write
                if db is not None:
                    raise
        return "dysk"

    # ------------------------------------------------------------------ moving

    def count(self, db=None) -> dict[str, int]:
        """How many files and bytes each place holds."""
        row = self._query(lambda d: d.conn.execute(
            "SELECT count(*), coalesce(sum(size), 0) FROM stored_files").fetchone(), db)
        files, size = 0, 0
        root = self.settings.cache_dir
        if root.is_dir():
            for p in root.rglob("*"):
                if p.is_file() and not p.name.endswith(".part"):
                    files += 1
                    size += p.stat().st_size
        return {"postgres_files": int(row[0]), "postgres_bytes": int(row[1]),
                "disk_files": files, "disk_bytes": size}

    def move_to_postgres(self, *, remove_from_disk: bool = False,
                         progress: Callable[[str], None] | None = None) -> Moved:
        """Copy every file of `cache_dir` into the database (the ones already there are left)."""
        moved = Moved()
        root = self.settings.cache_dir
        paths = sorted(p for p in root.rglob("*")
                       if p.is_file() and not p.name.endswith(".part")) if root.is_dir() else []
        with self._database() as db:
            for index, path in enumerate(paths, start=1):
                payload = path.read_bytes()
                if not payload:
                    moved.skipped += 1
                    continue
                digest = hashlib.sha256(payload).hexdigest()
                key = self.key(path)
                held = db.conn.execute("SELECT sha256 FROM stored_files WHERE path = %s", (key,)).fetchone()
                if held is None or held[0] != digest:
                    self.write(path, payload, db=db, to="postgres", drop_other=remove_from_disk)
                    moved.files += 1
                    moved.bytes += len(payload)
                else:
                    moved.skipped += 1
                    if remove_from_disk:
                        path.unlink(missing_ok=True)
                db.conn.commit()
                if progress is not None and index % 200 == 0:
                    progress(f"{index} z {len(paths)}")
        return moved

    def move_to_disk(self, *, remove_from_postgres: bool = False,
                     progress: Callable[[str], None] | None = None) -> Moved:
        """Write every stored file back under `cache_dir` (the ones already there, equal, are left)."""
        moved = Moved()
        with self._database() as db:
            keys = [r[0] for r in db.conn.execute("SELECT path FROM stored_files ORDER BY path").fetchall()]
            for index, key in enumerate(keys, start=1):
                target = self.settings.cache_dir / key
                payload = bytes(db.conn.execute(
                    "SELECT content FROM stored_files WHERE path = %s", (key,)).fetchone()[0])
                if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == \
                        hashlib.sha256(payload).hexdigest():
                    moved.skipped += 1
                else:
                    write_atomically(target, payload)
                    moved.files += 1
                    moved.bytes += len(payload)
                if remove_from_postgres:
                    db.conn.execute("DELETE FROM stored_files WHERE path = %s", (key,))
                db.conn.commit()
                if progress is not None and index % 200 == 0:
                    progress(f"{index} z {len(keys)}")
        return moved

    def delete_from_postgres(self, *, only_with_disk_copy: bool = True,
                             progress: Callable[[str], None] | None = None) -> Moved:
        """Delete files from `stored_files`; `Moved.files` counts the deleted, `skipped` the kept.

        With `only_with_disk_copy` a row goes only when the disk holds the same bytes (same
        sha256), so nothing is lost and a read falls back to the disk copy.  Without it every
        row goes, and a file that was only in the database is gone for good: the caller has to
        have asked for that on purpose.  Deleting rows does not shrink the table on disk; that
        is `VACUUM FULL`, which locks the table and so is left to whoever runs the database.
        """
        moved = Moved()
        with self._database() as db:
            held = db.conn.execute("SELECT path, sha256, size FROM stored_files ORDER BY path").fetchall()
            for index, (key, digest, size) in enumerate(held, start=1):
                if only_with_disk_copy:
                    target = self.settings.cache_dir / key
                    on_disk = self._from_disk(target)
                    if on_disk is None or hashlib.sha256(on_disk).hexdigest() != digest:
                        moved.skipped += 1
                        continue
                db.conn.execute("DELETE FROM stored_files WHERE path = %s", (key,))
                db.conn.commit()
                moved.files += 1
                moved.bytes += int(size or 0)
                if progress is not None and index % 200 == 0:
                    progress(f"{index} z {len(held)}")
        return moved


def _like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def store_for(settings) -> FileStore:
    return FileStore(settings)
