"""What a killed job leaves behind, and what to do about it.

A job can be stopped now, which means a process is killed in the middle of
whatever it was doing.  `TerminateProcess` runs no `finally`, so the child
cannot tidy after itself - the parent does it, here, after `communicate()`
returns and while it still holds `import_lock`.

Some of the long jobs delete data and commit the deletion separately, so a
kill leaves a *committed* hole rather than a rolled-back attempt - a module
that rebuilds what it holds clears each piece and commits before rebuilding it,
because one transaction over a large act means a write-ahead log in the
hundreds of megabytes and no visible progress.  That is a deliberate design and
this module does not undo it.  What it does is make sure the act *says* so.

So: finish the repairs the job would have made at its end (they are idempotent
recomputations over whatever is there now, so they are safe on a torn act and
strictly better than leaving them undone), record which stages are torn where
the act's own page already reads such records, and delete the files nobody will
ever come back for.
"""

from __future__ import annotations

import json
from typing import Any

from ..config import Settings
from ..db import Database
from ..ids import ActIdError, parse_act_id
from ..full_import import stage_names


#: The core's jobs whose end repairs the identity chain, and therefore the ones
#: a kill leaves with that repair undone.  Keyed by the `job` recorded on the
#: run - the same vocabulary as `jobs.labels.JOBS` and as the form fields that
#: start these.  The repairs only a module knows about - its own jobs' tails, a
#: module's half-written files - are that module's, offered through
#: `Module.aftermath` (see `_module_hooks`).
_CHAIN = frozenset({"przetworz", "przetworz_wszystko", "import", "wszystko",
                    "wczytaj_wszystko", "przetworz_tekst"})


def tidy(settings: Settings, db: Database, run_id: int) -> None:
    """Clean up after a run that did not finish on its own terms.

    Called for a run killed from the queue page and for one swept at startup,
    because the mess is the same either way - the only difference is who did
    the killing.  Never raises: this runs after the fact, and a tidy-up that
    threw would replace a reported stop with an unreported crash.
    """
    try:
        row = db.get_run(run_id)
        if row is None or row["kind"] == "propose":
            # A propose run is suspended rather than killed, and its work sits
            # at somebody else's service.  Nothing here applies to it.
            return
        job = row["job"] or ""
        act_id = row["act_id"]
        notes: list[str] = []
        if act_id:
            notes = _repair(db, job, int(act_id))
        _mark_torn(db, run_id, row, job, notes)
        _sweep_files(settings, row, job)
    except Exception:  # noqa: BLE001 - see the docstring
        # Rolled back, not only swallowed: the server's start tidies every
        # swept run on one connection, and a statement that failed here would
        # leave it refusing everything after - each later run left untidied,
        # with nothing said.
        try:
            db.conn.rollback()
        except Exception:  # noqa: BLE001
            pass


def _repair(db: Database, job: str, act_id: int) -> list[str]:
    """Run the tail-end repairs the job was killed before reaching.

    Each in its own `try`: a repair that fails on a torn act must not stop the
    next one, and must not cost the record in `_mark_torn`, which is the part a
    person actually sees.  What went wrong is carried back and said on the card
    rather than swallowed.
    """
    notes: list[str] = []
    for hooks in _module_hooks():
        repair = getattr(hooks, "repair_after_kill", None)
        if repair is not None:
            notes.extend(repair(db, job, act_id))
    if job in _CHAIN:
        try:
            from ..identity.chain import reidentify

            # Every text reconciled against a version that has just been
            # deleted now points at nothing.  This is the same repair
            # `import_everything` makes at its end, for the same reason - see
            # `chain.expected_predecessor`.
            reidentify(db, act_id)
            db.mark_in_force(act_id)
            db.conn.commit()
        except Exception as exc:  # noqa: BLE001
            db.conn.rollback()
            notes.append(f"Nie udało się uporządkować kolejności wersji "
                         f"({exc}). Uruchom to działanie ponownie.")
    return notes


def _mark_torn(db: Database, run_id: int, row: Any, job: str,
               notes: list[str]) -> None:
    """Say on the run which stages were left half-done.

    Written where the act's own page already looks: `Database.failed_stages`
    reads `stats_json["etapy"]` off finished runs and `web.cards.material`
    turns each entry into a card on the page of what an act is made of, carrying the button that
    starts that stage again.  So a torn stage needs no new page, no new column
    and no new vocabulary - only an entry the reader already knows how to read.

    `stan` is `"przerwane"` rather than `"error"`, and the difference is load
    bearing.  `MaterialCard.held` hides a failure once the artefact is on
    file, which is right for "we tried to fetch this and could not" and wrong
    here: after a killed rebuild some of what it built is still there, so
    "is anything held" answers yes about an act that is half rebuilt.  Torn is
    a fact about the run, not about what is lying on disk.

    Only stages the run had not already finished are marked.  A full import
    killed during its last stage really did import the five before it, and each
    of those wrote its own entry here as it ended.
    """
    from .labels import JOBS

    stages = stage_names()
    described = JOBS.get(job)
    wanted = set(described.touches) & set(stages) if described else set()
    if not wanted:
        return
    try:
        stats = json.loads(row["stats_json"] or "{}")
    except ValueError:
        stats = {}
    # A reprocess can be one stage or all of them and its `job` says only
    # "przetworz", so it writes down what it was asked for before it starts.
    # Where that is on the run, it is the truth and `touches` is the ceiling.
    asked = stats.get("etapy zlecone")
    if isinstance(asked, list):
        wanted &= set(asked)
        if not wanted:
            return
    entries = [e for e in (stats.get("etapy") or []) if isinstance(e, dict)]
    done = {e.get("nazwa") for e in entries}
    torn = [name for name in stages if name in wanted and name not in done]
    if not torn:
        return
    note = ("Zadanie przerwano — to, co widać, może być niepełne. "
            "Zleć ten etap ponownie.")
    if notes:
        note = f"{note} {' '.join(notes)}"
    entries.extend({"nazwa": name, "etykieta": name, "stan": "przerwane",
                    "nota": note, "liczby": {}} for name in torn)
    db.merge_run_stats(run_id, {"etapy": entries})


def _sweep_files(settings: Settings, row: Any, job: str) -> None:
    """Delete what the killed job was in the middle of writing.

    Only two things are ever left.  A module's half-built export directory,
    which carries the run's own id in its name so it can belong to nothing
    else (`Module.aftermath`), and the `.part` files `EliClient.download` writes
    before moving a finished download into place.  Both are litter with no
    reader; neither is data anybody could come back for.
    """
    from .acts.export import sweep_after_kill as sweep_export

    if sweep_export(settings, row, job):
        return
    for hooks in _module_hooks():
        sweep = getattr(hooks, "sweep_after_kill", None)
        if sweep is not None and sweep(settings, row, job):
            return
    eli = row["eli"] or row["requested"] or ""
    try:
        parsed = parse_act_id(eli)
    except ActIdError:
        return
    folder = (settings.cache_dir / parsed.publisher / str(parsed.year)
              / str(parsed.position))
    if not folder.is_dir():
        return
    for stray in folder.glob("*.part"):
        if not _writer_is_alive(stray.name):
            stray.unlink(missing_ok=True)


def _writer_is_alive(name: str) -> bool:
    """Whether the process named in a ".part" file's name is still running.

    The temporary name carries its writer's pid (`fileio.unique_part`:
    `name.<pid>.<token>.part`), because with parallel jobs a second job may be
    writing a download into the same act folder while this sweep runs: its
    in-flight file is not litter, and deleting it would fail that job's
    download.  A name without a pid (older code) or with a dead one is litter.
    """
    stem = name[:-len(".part")]
    parts = stem.rsplit(".", 2)
    try:
        if len(parts) == 3 and parts[1].isdigit():
            pid = int(parts[1])
        else:
            # The earlier spelling, `name.<pid>-<n>-<token>.part`.
            pid = int(stem.rsplit(".", 1)[1].split("-", 1)[0])
    except (ValueError, IndexError):
        return False
    return _process_exists(pid)


def _process_exists(pid: int) -> bool:
    """Whether a process with this pid runs.  `os.kill(pid, 0)` is how POSIX
    asks, but on Windows signal 0 is `CTRL_C_EVENT`: it would send a Ctrl+C to
    a console group instead of asking anything, and refuse a plain pid with
    `WinError 87`."""
    import os
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        handle = kernel32.OpenProcess(0x1000, False, pid)   # QUERY_LIMITED_INFORMATION
        if not handle:
            # Access denied means it exists and is not ours; anything else, not.
            return ctypes.get_last_error() == 5
        try:
            code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == 259                         # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _module_hooks() -> list[Any]:
    """The modules' own tidy-ups: `repair_after_kill(db, job, act_id) -> notes`
    and `sweep_after_kill(settings, row, job) -> handled`, either or both.

    A module knows which of its jobs commit a deletion before rebuilding and
    which leave a half-written directory; the core knows neither, and asks.
    A repair is called for every killed job and decides from `job` whether it
    has anything to do; a sweep returns `True` when the job's files were its
    to remove, which ends the sweep.
    """
    from .. import modules

    return modules.loaded("aftermath")
