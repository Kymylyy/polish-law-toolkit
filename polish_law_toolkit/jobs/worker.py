"""One job, in a process of its own, so that it can be killed.

Everything here used to happen on a daemon thread inside the server, and could
therefore not be stopped: CPython has no way to kill a thread, and the one
thing asked for was stopping a job *now* rather than at the next convenient
line.  So the work moved out, and what is left in the server is a thread that
holds `jobs.import_lock`, spawns this, and waits.

The job arrives on stdin as JSON - not on the command line.  A command line is
readable by every process on the machine and a token in `Settings` is not
something to publish in Task Manager; a reference like `Dz.U. 1992 nr 21 poz.
86` is a quoting problem one way and not the other; and a command line is
capped at 32 767 characters while `sync_body` takes an unbounded list.

Nothing is pickled and no closure crosses the boundary.  A job is
`(name, run_id, reference, options)`: `Settings` is a flat dataclass of paths,
strings and numbers, and every option every job takes is a string, a bool, an
int or a list of strings.  The one exception is a module's options
object, which is a flat dataclass too and travels as a dict.
"""

from __future__ import annotations

import dataclasses
import json
import sys
from pathlib import Path
from typing import Any, Callable, Mapping

from ..config import Settings
from ..db import Database
from ..eli_client import EliClient


def _bodies() -> dict[str, Callable[..., Any]]:
    """Job name -> the factory that builds that job's body.

    The core's own jobs, and every job the modules present offer through their
    descriptors (`Module.jobs`) - so a module whose directory is absent takes
    its jobs with it, and the worker names none of them.  Imported inside the
    function because `jobs.acts` imports `jobs.runner`, which imports this
    module to reach `settings_as_dict` and `build_body`.  The names are the
    same vocabulary as `jobs.labels.JOBS` and the form fields on
    `/act/.../aktualizuj`, so a job has one name wherever it is spoken of.
    """
    from .. import modules
    from ..modules import actions as module_actions
    from .acts import documents, export, reprocess, whole
    from .acts import visual

    bodies: dict[str, Callable[..., Any]] = {
        "import": whole.full_import_body,
        "wczytaj_wszystko": whole.reload_all_body,
        "poprawki": documents.correction_body,
        "przetworz": reprocess.reprocess_body,
        "przetworz_tekst": reprocess.reprocess_text_body,
        "przetworz_wszystko": reprocess.reprocess_all_body,
        "wizualna": visual.visual_body,
        "moduly": module_actions.job_body,
        "eksport_aktu": export.export_body,
    }
    for module, spec in modules.contributions("jobs"):
        for name, factory in modules.load(spec).items():
            if name in bodies:
                raise RuntimeError(
                    f"Zadanie {name!r} modułu {module.name!r} nazywa się tak samo "
                    "jak zadanie, które już jest.")
            bodies[name] = factory
    return bodies


def settings_as_dict(settings: Settings) -> dict:
    """`Settings` as JSON can carry it - paths as text, everything else as is."""
    out = dataclasses.asdict(settings)
    out["root"] = str(settings.root)
    return out


def settings_from_dict(raw: Mapping[str, Any]) -> Settings:
    """Rebuild what the parent had, rather than re-reading the environment.

    The difference matters: the settings a run was started under are the ones
    it must finish under, and the settings page can change several of them while a
    job is in flight.  A child that read `os.environ` for itself would quietly
    use the new value halfway through.
    """
    fields = {f.name for f in dataclasses.fields(Settings)}
    values = {k: v for k, v in raw.items() if k in fields}
    values["root"] = Path(values["root"])
    return Settings(**values)


def _job_owners() -> dict[str, str]:
    """The module each job of a module belongs to, by the job's name."""
    from .. import modules

    return {name: module.name for module, spec in modules.contributions("jobs")
            for name in modules.load(spec)}


def build_body(settings: Settings, describe: Mapping[str, Any]):
    """The body this description names, ready to be called with `(db, client)`."""
    from .. import modules

    bodies = _bodies()
    job = str(describe["job"])
    if job not in bodies:
        raise KeyError(f"nie ma zadania o nazwie {job!r}")
    # Whatever started the job - a page, a command, a schedule - the module it
    # belongs to must be switched on now: a job of one that is not would
    # reach tables that are not there, or work its owner has been told to stop.
    owner = _job_owners().get(job)
    if owner is not None and not modules.is_active(owner):
        raise RuntimeError(
            f"Zadanie {job!r} należy do modułu {owner!r}, który nie jest teraz czynny "
            "(nie jest zainstalowany albo jest wyłączony).")
    options = {k: v for k, v in (describe.get("options") or {}).items()}
    return bodies[job](settings, int(describe["run_id"]),
                       describe.get("reference") or "", **options)


def _orphaned() -> bool:
    """Whether this process outlived the server that started it.

    `jobs.runner._kill_with_us` puts every child in a job object that the
    kernel empties when the server dies, but it can only do that once the child
    exists - and for those few microseconds a server that died would leave this
    running against a database it has already declared interrupted.  Checking
    once, here, before any work, closes that window from this side.
    """
    if sys.platform != "win32":       # pragma: no cover - Windows is the target
        return False
    import ctypes

    in_job = ctypes.c_int(0)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    if not kernel.IsProcessInJob(kernel.GetCurrentProcess(), None,
                                 ctypes.byref(in_job)):
        return False
    return not in_job.value


def main(argv: list[str] | None = None) -> int:      # noqa: ARG001
    """Do one job and account for it, exactly as the old in-process runner did.

    `jobs.import_lock` is *not* taken here: the parent holds it for this
    process's whole life, and a lock in this interpreter would guard nothing.
    """
    describe = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    settings = settings_from_dict(describe["settings"])
    run_id = int(describe["run_id"])
    # A job runs the stages, listeners and cards of the modules switched on
    # now, as the server's pages do (`modules/state.py`).
    from ..modules.state import install_source

    install_source(settings.database_url)
    if _orphaned():
        # The server that asked for this is gone and has already swept the row.
        return 3
    with Database(settings.database_url) as db:
        db.name_session(db.run_session_name(run_id))
        if not db.mark_run_working(run_id):
            # Stopped while it was still queued; the row is closed and its act
            # may already be claimed by somebody else.
            return 0
        client = EliClient(settings)
        try:
            build_body(settings, describe)(db, client)
        except Exception as exc:  # noqa: BLE001 - must not leave the run stuck "running"
            db.conn.rollback()      # see `runner._run`: a failed statement poisons the connection
            db.finish_run(run_id, "error", error=f"{type(exc).__name__}: {exc}")
            return 1
    return 0


if __name__ == "__main__":      # pragma: no cover - `python -m` goes through runpy
    sys.exit(main())
