"""Running one job, and being able to stop it.

Every job is the same shape: claim the run so a second click cannot start it
twice, do the work somewhere else, and finish the run whatever happens -
because a run left at 'running' is a lie the interface repeats until somebody
restarts the server.

"Somewhere else" used to mean a daemon thread, and that made the work
unstoppable: CPython cannot kill a thread, so the only way out of a two-hour
sweep started by mistake was to restart the server.  The work happens in a
child process now (`jobs.worker`), and what is left here is a thread that holds
`import_lock`, spawns that child, waits for it, and closes the run if the child
did not.  A process can be killed; that is the whole reason for the change.
"""

from __future__ import annotations

import itertools
import json
import subprocess
import sys
import threading
import time
from typing import Any, Callable, Mapping, Sequence

from .. import modules
from ..config import Settings
from ..db import Database
from ..eli_client import EliClient
from ..ids import ActIdError, parse_act_id


#: Who goes first when several jobs wait for the queue; a smaller number goes
#: first.  The schedule's own sweep of the source is `HIGH`: it is what keeps
#: the library current, and a person's click on one act should not leave it
#: waiting behind an hour of someone's bulk import.  A job about one act,
#: asked for by a person, is `NORMAL`; a pass over the whole library asked for
#: by hand is `LOW`, because it is the one that can afford to wait.
HIGH, NORMAL, LOW = 0, 1, 2

#: The "worker" of a job that took every place at once.  Places are numbered
#: from 1, so 0 can only mean the whole queue, and the page says so in words.
EXCLUSIVE = 0


class Abandoned(Exception):
    """A job gave up its place in the line before its turn came."""


class JobSlots:
    """The queue's lock, widened to `slots` jobs at once for the jobs that may share it.

    It used to be a plain `threading.Lock`: one heavy job at a time, because
    they are all long and CPU-bound on the PDF.  On a machine with cores to
    spare that wastes most of it, so a job that is about *one act* may now take
    one of `slots` places (`shared`), while everything else - sweeps across the
    library, module migrations, exports, the derived tables - still takes
    every place at once (`exclusive`, which is also what `with lock:` means), so
    it never runs beside anything.  With one slot, which is the default, the two
    are the same lock as before.

    Waiters are served by priority (`HIGH` before `NORMAL` before `LOW`), and
    within one priority exclusive waiters go first: a shared job arriving
    behind a queued sweep waits for it, or a steady stream of single-act
    imports would keep the sweep waiting for ever.  Only the head of that order
    may enter, so a later job never overtakes an earlier one it could not have
    run beside.  A job already inside is never pushed out by a more urgent
    arrival; priority decides who is next, not who is stopped.  Not
    reentrant, like the lock it replaces.
    """

    def __init__(self, slots: int = 1) -> None:
        self._cond = threading.Condition()
        self._slots = max(1, slots)
        self._used = 0
        self._exclusive = False
        #: The places in use, by number from 1.  A job is told its number when
        #: it gets in (`_Hold.__enter__`), so the queue's page can say which
        #: worker is doing what; a place keeps its number for as long as the
        #: job holds it and the lowest free one is given out next.
        self._numbers: set[int] = set()
        #: Everyone waiting, as `(priority, 0 exclusive | 1 shared, arrival)`.
        self._waiting: set[tuple[int, int, int]] = set()
        self._arrivals = itertools.count()
        #: The database whose advisory locks make the line shared with the other
        #: servers on it (`jobs.shared_queue`); `None` keeps it this process's.
        self._shared_url: str | None = None

    @property
    def slots(self) -> int:
        return self._slots

    def configure(self, slots: int, shared_url: str | None = None) -> None:
        """Change the number of places; jobs already inside are not disturbed.

        `shared_url` makes the places shared with every other server on that
        database; without it they are this process's own.
        """
        with self._cond:
            self._shared_url = shared_url
            self._slots = max(1, int(slots))
            self._cond.notify_all()

    def wake(self) -> None:
        """Let every waiter look again, e.g. after one of them was abandoned."""
        with self._cond:
            self._cond.notify_all()

    def _wait_turn(self, priority: int, exclusive: bool, free, abandoned=None) -> None:
        """Wait to be the head of the line with a place to go to.

        `abandoned` is asked on every wake: a job a person stopped while it
        stood in line leaves it at once, instead of keeping its ticket until
        its turn - which, for a job wanting every place, held back every
        single-act job behind it for as long as something else was running.
        """
        ticket = (priority, 0 if exclusive else 1, next(self._arrivals))
        self._waiting.add(ticket)
        try:
            while not (free() and ticket == min(self._waiting)):
                if abandoned is not None and abandoned():
                    raise Abandoned()
                self._cond.wait()
            if abandoned is not None and abandoned():
                raise Abandoned()
        finally:
            self._waiting.discard(ticket)
            # Whoever was behind this one may now be the head, entering or not.
            self._cond.notify_all()

    def _acquire_shared(self, priority: int = NORMAL, abandoned=None) -> int:
        with self._cond:
            self._wait_turn(priority, False,
                            lambda: not self._exclusive and self._used < self._slots,
                            abandoned)
            self._used += 1
            number = next(n for n in itertools.count(1) if n not in self._numbers)
            self._numbers.add(number)
            return number

    def _release_shared(self, number: int) -> None:
        with self._cond:
            self._used -= 1
            self._numbers.discard(number)
            self._cond.notify_all()

    def _acquire_exclusive(self, priority: int = NORMAL, abandoned=None) -> int:
        with self._cond:
            self._wait_turn(priority, True, lambda: not self._exclusive and not self._used,
                            abandoned)
            self._exclusive = True
            return EXCLUSIVE

    def _release_exclusive(self, number: int = EXCLUSIVE) -> None:
        with self._cond:
            self._exclusive = False
            self._cond.notify_all()

    def _shared_place(self, whole: bool, abandoned):
        url, slots = self._shared_url, self._slots
        if url is None:
            return None
        from . import shared_queue

        return lambda: shared_queue.take(url, whole=whole, slots=slots, abandoned=abandoned)

    def shared(self, priority: int = NORMAL, abandoned=None) -> "_Hold":
        return _Hold(lambda: self._acquire_shared(priority, abandoned), self._release_shared,
                     self._shared_place(False, abandoned))

    def exclusive(self, priority: int = NORMAL, abandoned=None) -> "_Hold":
        return _Hold(lambda: self._acquire_exclusive(priority, abandoned),
                     self._release_exclusive, self._shared_place(True, abandoned))

    def __enter__(self) -> "JobSlots":
        self._acquire_exclusive()
        return self

    def __exit__(self, *exc) -> None:
        self._release_exclusive()


class _Hold:
    """One hold on the queue; entering it answers with the worker's number."""

    def __init__(self, acquire, release, external=None) -> None:
        self._acquire, self._release, self._external = acquire, release, external
        self._number = EXCLUSIVE
        self._place = None

    def __enter__(self) -> int:
        self._number = self._acquire()
        if self._external is not None:
            # This process's turn has come; the machine's may not have (another
            # server's job holds the place).  Waited for with the local place
            # held, so nothing behind this job in the line overtakes it.
            try:
                self._place = self._external()
            except BaseException:
                self._release(self._number)
                raise
        return self._number

    def __exit__(self, *exc) -> None:
        if self._place is not None:
            self._place.close()
            self._place = None
        self._release(self._number)


#: The queue: shared across every background job, since they are all long and
#: CPU-bound on the PDF.  Not reentrant, and held by `_run` (and by `_detached`,
#: for the child's whole life) so nothing inside a job body may take it again.
import_lock = JobSlots()

#: The jobs that concern one act and nothing else, and so may run beside each
#: other when `Settings.parallel_jobs` is above one.  Everything not named here
#: - sweeps over the library, module changes, exports, a module's derived
#: tables, which read other acts' rows - keeps the whole queue to itself.
PARALLEL_JOBS = frozenset({"import", "przetworz", "przetworz_tekst"})
#: A module can add its own jobs of that kind (`Module.shared_jobs`) without the
#: core having to name them here.


#: Runs a person stopped while they were still waiting for the queue, so that
#: their threads leave the line (`JobSlots._wait_turn`) instead of standing in
#: it until their turn.  Only the server that holds the thread can know; a run
#: stopped through another server on this database leaves its thread to find
#: out at its turn, as it always did.
_abandoned: set[int] = set()


def abandon(run_id: int) -> None:
    """Take a queued run out of the line now."""
    _abandoned.add(run_id)
    import_lock.wake()


def is_shared(job: str) -> bool:
    """Whether a job may share the queue with others (a place) or takes all of it."""
    return job in PARALLEL_JOBS or job in modules.shared_jobs()


def _remember_priority(settings: Settings, run_id: int, priority: int) -> None:
    """Write a job's priority on its row, so the queue's page can say who goes first.

    Best effort, like the options a sweep leaves ahead of the queue: a page
    that does not know a priority assumes the usual one.
    """
    try:
        with Database(settings.database_url) as db:
            db.merge_run_stats(run_id, {"priorytet": priority})
            db.conn.commit()
    except Exception:  # noqa: BLE001
        pass


def lock_for(job: str, priority: int = NORMAL, run_id: int | None = None):
    """The hold a job takes on the queue: a place for its kind, or all of them."""
    gone = (lambda: run_id in _abandoned) if run_id is not None else None
    if job in PARALLEL_JOBS or job in modules.shared_jobs():
        return import_lock.shared(priority, gone)
    return import_lock.exclusive(priority, gone)


#: True while a job's work happens on a thread of this process, as it did
#: before jobs became child processes.
#:
#: This is a mode, not a test hack.  A body that runs here cannot be killed -
#: Python threads cannot be killed, which is the entire reason the detached
#: path exists - so it is off in the server and on in the suite, where every
#: job test monkeypatches a module global (`acts.whole.import_everything`,
#: `runner.EliClient`) that a separate interpreter would never see, and where a
#: five-second interpreter start per job would put minutes on a suite that
#: finishes in seconds.
IN_PROCESS = False


#: run_id -> the child working on it, for as long as it is alive.  The *handle*,
#: not the pid, and deliberately: on Windows an open process handle keeps the
#: pid reserved, so `TerminateProcess` through it cannot reach a process that
#: died and had its number handed to somebody else.  A pid read back out of the
#: database carries no such guarantee, which is why none is stored there.
_children: dict[int, subprocess.Popen] = {}
_children_lock = threading.Lock()


def target_of(reference: str) -> str:
    """Which act a job is for, in the one form two references can be compared in.

    "The same act" has to survive the many shapes a citation takes -
    `DU/1992/86`, `Dz.U. 1992 nr 21 poz. 86` and `WDU19920210086` are one
    bill - or a second form post under a different spelling would start a
    second download of it.  What `parse_act_id` cannot read is keyed on its own
    text, which still stops the same request being sent twice.
    """
    try:
        return parse_act_id(reference).eli
    except ActIdError:
        return " ".join(reference.split()).upper()


#: Re-exported for the jobs: which rendition is the act's own current text
#: is decided in `kinds`.
from ..kinds import UNIFIED_TEXT_TYPE  # noqa: E402,F401


def _run(settings: Settings, run_id: int, body: Callable[[Database, EliClient], None],
         job: str = "", priority: int = NORMAL) -> None:
    """Do one job's body here, on this thread, under `import_lock`.

    What `start` uses when `IN_PROCESS`, and what `jobs.worker` does in the
    child - minus the lock, which the parent is holding on the child's behalf.
    """
    try:
        _run_in_line(settings, run_id, body, job, priority)
    except Abandoned:
        return
    finally:
        _abandoned.discard(run_id)


def decline_offline(settings: Settings, run_id: int) -> None:
    """Close the run of a job that was not started because the installation is offline.

    `cancelled`, not `error`: nothing was tried, so no stage is left half-done
    to tidy, and a page that counts failures has none to count.  The reason is
    written in the words the queue shows, so a person who started it from a
    button sees why nothing happened (`offline.MESSAGE`).
    """
    from .. import offline

    with Database(settings.database_url) as db:
        db.finish_run(run_id, "cancelled", error=offline.MESSAGE,
                      stats={"offline": True})
        db.conn.commit()


def _run_in_line(settings: Settings, run_id: int, body: Callable[[Database, EliClient], None],
                 job: str, priority: int) -> None:
    from .. import offline

    with lock_for(job, priority, run_id) as worker_number:
        # It may have waited a long time for its turn, and the person may have
        # gone offline in the meantime.
        if offline.holds_back(settings, job):
            decline_offline(settings, run_id)
            return
        with Database(settings.database_url) as db:
            # Inside the lock, before anything else: until this moment the run
            # was claimed but waiting behind somebody else, and saying so is
            # the difference between a queue and a lie about how much is going
            # on at once.  See `Database.mark_run_working`.
            if not db.mark_run_working(run_id, worker_number):
                return
            client = EliClient(settings)
            try:
                body(db, client)
            except Exception as exc:  # noqa: BLE001 - must not leave the run stuck "running"
                # After a failed statement PostgreSQL refuses every other one on
                # the connection until it is rolled back - `finish_run` included,
                # which would leave the run at "running" for good.
                db.conn.rollback()
                db.finish_run(run_id, "error", error=f"{type(exc).__name__}: {exc}")


# --------------------------------------------------------------- the detached path


def start(settings: Settings, run_id: int, job: str, reference: str | Sequence[str],
          options: Mapping[str, Any] | None = None,
          after: Callable[[], None] | None = None, priority: int = NORMAL) -> None:
    """Begin a job, on a thread that waits on the process actually doing it.

    The thread is still here and still takes `import_lock` - one heavy job at a
    time is unchanged - but it no longer does the work.  That is what makes
    "zatrzymaj" mean what it says: the lock is held by the *parent*, so a child
    killed halfway cannot take the queue down with it.

    `after` runs on this thread once the job is over, **outside** the lock and
    in *this* process.  It exists for work that has to follow an import and
    must not be part of it: the check a module queues from `POST /import` is a run
    of its own, on its own lock, and starting it from inside the body would
    start it in the child - a thread that dies with the child, for a job that
    outlives it by minutes.  It runs whatever the job came to, including a
    failure: what there is to check is a question about the database
    afterwards, which the follow-up asks for itself.

    `priority` (`HIGH`, `NORMAL`, `LOW`) only orders the jobs waiting for the
    queue; it is not stored with the run and changes nothing once the job runs.
    """
    from .. import offline
    from . import worker

    if offline.holds_back(settings, job):
        # Before a thread, a place in the line or a priority: a job that cannot
        # work must not stand in front of the ones that can.  The row was
        # claimed by the caller, so it is closed here, with the reason.
        decline_offline(settings, run_id)
        return

    if job not in NO_FOLLOW_UP | modules.no_follow_up():
        from .acts.visual import visual_follow_up

        # The reading of whatever pages this job left for later.  Last, so a
        # check the caller queued does not wait behind ten minutes of OCR.
        after = _both(after, visual_follow_up(settings, reference))

    # Shared with the other servers on this database, except where jobs run in
    # this process (the test suite), which has no neighbours to share with.
    import_lock.configure(getattr(settings, "parallel_jobs", 1),
                          None if IN_PROCESS else settings.database_url)
    if priority != NORMAL:
        _remember_priority(settings, run_id, priority)
    describe = {"job": job, "run_id": run_id, "reference": reference,
                "options": dict(options or {})}
    if IN_PROCESS:
        body = worker.build_body(settings, describe)
        work = lambda: _closing_on_failure(  # noqa: E731
            settings, run_id, lambda: _run(settings, run_id, body, job, priority))
    else:
        work = lambda: _closing_on_failure(  # noqa: E731
            settings, run_id, lambda: _detached(settings, run_id, describe, priority))
    threading.Thread(target=lambda: _then(work, after), daemon=True).start()


def follow_ups(settings: Settings, reference: str,
               options: Mapping[str, Any] | None) -> Callable[[], None] | None:
    """What the modules queue once an import has finished (`Module.after_import`).

    A check of the new text, say, where the form asked for one (`options`, as
    `Module.import_options` read them) - a run of its own, on its own lock, for
    the reasons the module gives.  `None` when no module has anything to queue,
    so a caller passes this straight to `start(after=...)`.
    """
    from .. import modules

    found = [queue for hook in modules.loaded("after_import")
             if (queue := hook(settings, reference, options)) is not None]
    if not found:
        return None

    def run() -> None:
        for queue in found:
            queue()

    return run


#: Jobs after which no page can be waiting to be read: the check itself - which
#: is what ends the chain of follow-ups - and the modules panel's.  The jobs
#: that only write files out are the modules' (`Module.no_follow_up`).
NO_FOLLOW_UP = frozenset({"wizualna", "moduly", "eksport_aktu"})


def _both(first: Callable[[], None] | None,
          second: Callable[[], None]) -> Callable[[], None]:
    """`first` then `second`, the second whatever became of the first."""
    if first is None:
        return second

    def run() -> None:
        try:
            first()
        finally:
            second()

    return run


def _then(work: Callable[[], None], after: Callable[[], None] | None) -> None:
    """Do the job, then the follow-up, and never let the second bury the first.

    A follow-up that raises must not look like the import failing: by the time
    it runs the job has already closed its own row, and an exception escaping
    this thread would be reported against nothing at all.
    """
    try:
        work()
    finally:
        if after is not None:
            try:
                after()
            except Exception:                 # noqa: BLE001 - see the docstring
                pass


def _detached(settings: Settings, run_id: int, describe: dict,
              priority: int = NORMAL) -> None:
    """Hold the queue's lock for the child's whole life, and account for it after.

    Who closes the run row is decided by who got there first, never by the
    child's exit code: `TerminateProcess` sets the code we hand it, which is
    indistinguishable from a child that raised while importing.  So this reads
    the row back and does nothing to a row somebody has already closed - the
    child on its own verdict, or `stop_job` writing 'stopped'.
    """
    try:
        _detached_in_line(settings, run_id, describe, priority)
    except Abandoned:
        return
    finally:
        _abandoned.discard(run_id)


def _detached_in_line(settings: Settings, run_id: int, describe: dict,
                      priority: int) -> None:
    from .. import offline
    from . import aftermath, worker

    with lock_for(str(describe["job"]), priority, run_id) as worker_number:
        # Asked again here: the job may have stood in line for an hour, and the
        # person may have gone offline meanwhile.  Nothing was started yet, so
        # nothing needs tidying - see `decline_offline`.
        if offline.holds_back(settings, str(describe["job"])):
            decline_offline(settings, run_id)
            return
        with Database(settings.database_url) as db:
            # A run stopped while it was still queued was finished in the
            # request minutes ago, and its target has been free ever since -
            # somebody may already be importing that act again.  So the claim
            # to work is conditional, and whoever it answers 'no' to goes home
            # without spawning anything.
            if not db.mark_run_working(run_id, worker_number):
                return

        try:
            payload = json.dumps({**describe, "settings": worker.settings_as_dict(settings)},
                                 ensure_ascii=False).encode("utf-8")
            proc = subprocess.Popen(
                [sys.executable, "-m", "polish_law_toolkit.jobs.worker"],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            )
        except Exception as exc:  # noqa: BLE001 - must not leave the run stuck "running"
            # The run is already marked working; with no child to close it and
            # this thread about to end, nobody else ever would, and the target
            # would stay claimed.
            _close_unspawned(settings, run_id, exc)
            return
        _kill_with_us(proc)
        with _children_lock:
            _children[run_id] = proc
        try:
            # `communicate`, never `wait`: with stderr captured, a chatty child
            # fills the pipe buffer and blocks forever, and this thread would
            # block with it - holding `import_lock`, which is worse than the
            # bug this whole feature fixes.
            _out, err = proc.communicate(payload)
        finally:
            with _children_lock:
                _children.pop(run_id, None)

        with Database(settings.database_url) as db:
            row = db.get_run(run_id)
            if row is None:
                return
            if row["status"] == "running":
                # The child died without accounting for itself: it raised while
                # importing, ran out of memory, or was killed by something that
                # is not our button.  Its stderr is the only account there is.
                db.finish_run(run_id, "error", error=_abrupt(proc.returncode, err))
            elif row["status"] != "stopped":
                # It closed its own row, on its own terms - including a plain
                # `error`, which is a job that reported what went wrong rather
                # than one that was cut in half.  Tidying after that would put
                # "przerwane" on a stage nothing had started.
                return
            # Killed by us, or dead without a word: the mess is the same either
            # way, and so is the account it owes.  The child's own sessions on
            # the server are ended first, or `tidy` waits behind a statement
            # that is still running on its behalf.
            db.end_backends_of_run(run_id)
            aftermath.tidy(settings, db, run_id)


def _closing_on_failure(settings: Settings, run_id: int, work: Callable[[], None]) -> None:
    """Run `work`, and see to it that its row does not stay 'running' if it raises.

    The accounting around a job (opening the connection, marking it working,
    reading the row back after the child exits) was outside every `try`: a
    database that went away at that moment ended the thread and left the run
    'running' for good, with its target claimed, so every later import of the
    act was told one was already under way.
    """
    try:
        work()
    except Exception as exc:  # noqa: BLE001 - the thread must end with the row closed
        _close_if_running(settings, run_id, exc)


def _close_if_running(settings: Settings, run_id: int, exc: BaseException,
                      attempts: int = 4) -> None:
    """Close the row as an error unless somebody has closed it, trying a few times.

    The database that just failed may still be coming back (the out-of-memory
    restart this machine has been through), so one more attempt after a pause
    is worth more here than an exception nobody reads.
    """
    for attempt in range(attempts):
        try:
            with Database(settings.database_url) as db:
                db.conn.rollback()
                row = db.get_run(run_id)
                if row is not None and row["status"] == "running":
                    db.finish_run(run_id, "error", error=f"{type(exc).__name__}: {exc}")
            return
        except Exception:  # noqa: BLE001 - try again, then give up quietly
            if attempt + 1 < attempts:
                time.sleep(2 ** attempt)


def _close_unspawned(settings: Settings, run_id: int, exc: BaseException) -> None:
    """Close the row of a run whose child could not be started."""
    with Database(settings.database_url) as db:
        db.conn.rollback()
        db.finish_run(run_id, "error", error=f"{type(exc).__name__}: {exc}")


def _abrupt(code: int | None, err: bytes | None) -> str:
    tail = (err or b"").decode("utf-8", errors="replace").strip().splitlines()[-10:]
    note = f"Proces zadania zakończył się nagle (kod {code})."
    return f"{note}\n" + "\n".join(tail) if tail else note


def kill(run_id: int) -> bool:
    """Kill the child working on `run_id`.  True if there was one to kill.

    Through the handle held since the spawn, never through a pid: a pid can
    have been handed to somebody else's process by the time we read it back.
    """
    with _children_lock:
        proc = _children.pop(run_id, None)
    if proc is None:
        return False
    try:
        proc.kill()
    except OSError:
        # Already gone - it finished between the page rendering and the click.
        return False
    return True


def stop_job(settings: Settings, run_id: int) -> bool:
    """Stop a working run: close its row, then kill the child.

    In that order, and it matters.  `_detached` decides what to do by reading
    the row back after the child exits, so the row must already say 'stopped'
    by then - otherwise a killed child looks exactly like a crashed one and is
    reported as an error.  Killing first left a window in which `communicate`
    returned and the row still said 'running'.  A child that finishes on its
    own in the instant between the two steps has its row closed by the child
    first (`stop_working_run` only touches 'running'), so nothing is
    overwritten the other way round.
    """
    with Database(settings.database_url) as db:
        db.stop_working_run(run_id)
        killed = kill(run_id)
        if not killed:
            # The child may belong to another server on this database, which
            # this one cannot kill.  Its sessions on the database are ended
            # instead (they are named for the run): the child's next statement
            # then fails and it dies, instead of writing on to an act whose
            # target has just been released.
            db.end_backends_of_run(run_id)
    return killed


# ------------------------------------------------- children die with the parent

_job_handle: Any = None
_job_lock = threading.Lock()


def _kill_with_us(proc: subprocess.Popen) -> None:
    """Put a child in a Windows job object that kills it when we exit.

    A thread died with the server; a process does not.  Restart the server
    while a child is halfway through rebuilding an act and it keeps going -
    downloading, parsing, writing progress onto a row that
    `interrupt_running_runs` has just marked 'error', and finally finishing a
    run another import may by then have re-claimed.  Threads never had this
    failure and nothing else in the design brings it back.

    A heartbeat the child checks would be a checkpoint, which is the thing this
    feature exists to avoid depending on.  `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`
    needs nothing of the child: when this process dies, for any reason, the
    handle closes and the kernel kills everything in the job.

    The child is assigned the moment it exists rather than created suspended,
    because `subprocess.Popen` closes the new process's thread handle before
    returning and there is nothing left to resume.  The window is the few
    microseconds between the two calls; `worker.main` closes it from its own
    side by refusing to work when it is in no job at all.
    """
    if sys.platform != "win32":       # pragma: no cover - Windows is the target
        return
    import ctypes
    from ctypes import wintypes

    global _job_handle
    with _job_lock:
        if _job_handle is None:
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            handle = kernel.CreateJobObjectW(None, None)
            if not handle:
                return
            class _BASIC(ctypes.Structure):
                _fields_ = [("PerProcessUserTimeLimit", wintypes.LARGE_INTEGER),
                            ("PerJobUserTimeLimit", wintypes.LARGE_INTEGER),
                            ("LimitFlags", wintypes.DWORD),
                            ("MinimumWorkingSetSize", ctypes.c_size_t),
                            ("MaximumWorkingSetSize", ctypes.c_size_t),
                            ("ActiveProcessLimit", wintypes.DWORD),
                            ("Affinity", ctypes.POINTER(wintypes.ULONG)),
                            ("PriorityClass", wintypes.DWORD),
                            ("SchedulingClass", wintypes.DWORD)]

            class _IO(ctypes.Structure):
                _fields_ = [("ReadOperationCount", ctypes.c_ulonglong),
                            ("WriteOperationCount", ctypes.c_ulonglong),
                            ("OtherOperationCount", ctypes.c_ulonglong),
                            ("ReadTransferCount", ctypes.c_ulonglong),
                            ("WriteTransferCount", ctypes.c_ulonglong),
                            ("OtherTransferCount", ctypes.c_ulonglong)]

            class _EXTENDED(ctypes.Structure):
                _fields_ = [("BasicLimitInformation", _BASIC), ("IoInfo", _IO),
                            ("ProcessMemoryLimit", ctypes.c_size_t),
                            ("JobMemoryLimit", ctypes.c_size_t),
                            ("PeakProcessMemoryUsed", ctypes.c_size_t),
                            ("PeakJobMemoryUsed", ctypes.c_size_t)]

            info = _EXTENDED()
            info.BasicLimitInformation.LimitFlags = 0x2000   # KILL_ON_JOB_CLOSE
            if not kernel.SetInformationJobObject(
                    handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
                kernel.CloseHandle(handle)
                return
            _job_handle = (kernel, handle)
        kernel, handle = _job_handle
    try:
        kernel.AssignProcessToJobObject(handle, int(proc._handle))  # noqa: SLF001
    except Exception:  # noqa: BLE001 - a child we cannot adopt is still a child
        pass


def _act_id(db: Database, reference: str) -> int | None:
    try:
        eli = parse_act_id(reference).eli
    except ActIdError:
        return None
    stored = db.get_act(eli)
    return stored["id"] if stored else None


def _variant_stats(variant: str | None) -> dict:
    return {"variant": variant} if variant else {}
