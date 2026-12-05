"""The log of work done - imports, and runs a module sends to an external service.

Part of `Database`; `db/__init__.py` says why it is a mixin.
"""

from __future__ import annotations

from polish_law_toolkit.db._row import Row
from polish_law_toolkit.db.conn import Conn

import json
import re
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from ..rows import now as _now
from ._shared import RunClaim
from .conn import UniqueViolation


def new_run_id() -> str:
    """A name for a run, which is also how it is resumed and cancelled.

    A UTC timestamp to the second.  Here rather than with the runs of the module that
    first needed it, because the visual check stamps its
    pages with the same kind of name and the core may not borrow from a
    module (docs/plan-modularyzacji.md, §1).
    """
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")


#: The targets of jobs that go over the whole library.  Names, not imports: the
#: jobs live above the database layer (`jobs.acts.whole`, `jobs.acts.reprocess`,
#: the unified module's sweep) and each says in its own file that it must match.
WHOLE_LIBRARY_TARGETS = frozenset({
    "wczytanie całej biblioteki od nowa",
    "przetwarzanie wszystkich aktów",
    "sprawdzenie tekstów ujednoliconych",
})

#: The modules panel's run: it touches no act, so it neither waits for a sweep
#: nor holds one back.
MODULES_TARGET = "moduły"

#: What the target of work on one act looks like (`jobs.target_of` gives the
#: ELI address); the sweeps' targets are phrases and never match.
_ACT_TARGET = re.compile(r"^[A-Za-z.]+/[0-9]+/[0-9]+$")


class RunQueries:
    conn: Conn

    # ------------------------------------------------------------- import log

    def start_run(self, requested: str, eli: str | None, text_type: str | None,
                  *, kind: str = "single", act_id: int | None = None,
                  job: str | None = None) -> int:
        cur = self.conn.execute(
            "INSERT INTO import_runs (requested, eli, text_type, status, started_at, "
            "kind, act_id, job) VALUES (%s, %s, %s, 'running', %s, %s, %s, %s) "
            "RETURNING id",
            (requested, eli, text_type, _now(), kind, act_id, job),
        )
        run_id = int(cur.fetchone()[0])
        self.conn.commit()
        return run_id

    def claim_run(self, requested: str, eli: str | None, text_type: str | None,
                  *, target: str, kind: str = "single",
                  act_id: int | None = None, job: str | None = None) -> RunClaim:
        """Start a run for `target`, unless one is already fetching that act.

        The guard against downloading the same bill twice at once.  Every
        download the interface offers is a background job started by a form
        post, and nothing stopped a second click - or a reloaded post, or a
        second person - from starting a second job over the same act.  Both
        were recorded as running, both queued on `jobs.import_lock`, and the
        second then re-fetched and re-parsed everything the first had just
        written, over the top of it.

        `target` is the act being fetched, normalised (`jobs.target_of`), so
        the same act asked for as `DU/1992/86` and as `Dz.U. 1992 nr 21 poz.
        86` is recognised as one.  An act named through the address of
        a publication that stands for it is not - resolving that takes an API call, which is the job's
        own first step - so `act_id` is matched as well, for the callers that
        already know it.

        A propose run is neither claimed nor counted as a blocker: it waits on
        an external service rather than on a PDF, and the two are deliberately
        allowed to run beside each other (the module's own lock).

        Racing callers are settled by `idx_runs_one_per_target` rather than by
        the lookup below, which two connections can pass at the same moment.

        There is no wait-and-retry for a locked database as there was under
        SQLite: PostgreSQL locks rows, not the file, so a background import
        writing a version does not stand in the way of this insert.  A racing
        claim *does* - the second insert waits for the first transaction and
        then fails on the unique index - and that is the one error handled.
        """
        attempts = 5
        for _ in range(attempts):
            running = self.running_run_for_target(target, act_id)
            if running is not None:
                return RunClaim(int(running["id"]), started=False)
            try:
                cur = self.conn.execute(
                    "INSERT INTO import_runs (requested, eli, text_type, status, "
                    "started_at, kind, act_id, target, job) "
                    "VALUES (%s, %s, %s, 'running', %s, %s, %s, %s, %s) RETURNING id",
                    (requested, eli, text_type, _now(), kind, act_id, target, job),
                )
            except UniqueViolation:
                self.conn.rollback()
                # Somebody claimed this act between the lookup and the insert;
                # round again and the lookup will find them.  Anything else
                # wrong with the row is not ours to swallow.
                if self.running_run_for_target(target, act_id) is None:
                    raise
                continue
            claimed = int(cur.fetchone()[0])
            self.conn.commit()
            return RunClaim(claimed, started=True)
        raise RuntimeError(f"nie udało się rozpocząć biegu dla {target}")

    #: What a job's child names its session, before the run's number.
    RUN_SESSION_PREFIX = "polish_law_toolkit-run-"

    @staticmethod
    def run_session_name(run_id: int) -> str:
        return f"{RunQueries.RUN_SESSION_PREFIX}{run_id}"

    def run_sessions(self, run_ids: Sequence[int]) -> set[int]:
        """Which of these runs have a child's session open on the server.

        A job's child names its connection (`run_session_name`) and holds it
        for the whole of its work, so a run that is working and has none is
        one whose process is gone - which a server that did not start it cannot
        see any other way.
        """
        if not run_ids:
            return set()
        names = {self.run_session_name(int(i)): int(i) for i in run_ids}
        rows = self.conn.execute(
            "SELECT DISTINCT application_name FROM pg_stat_activity "
            "WHERE application_name = ANY(%s) AND datname = current_database()", (list(names),)).fetchall()
        return {names[r[0]] for r in rows}

    def end_backends_of_run(self, run_id: int) -> int:
        """End the server-side sessions of a job whose process has been killed.

        Killing the process closes its socket, but the server finds that out
        only when it next reads from it: a statement already running goes on
        to the end, holding its row locks, and `aftermath.tidy` - which runs
        next, under `import_lock` - would wait behind them.  So they are
        ended here, by the name the child gave its session (`name_session`).
        """
        rows = self.conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE application_name = %s AND pid <> pg_backend_pid() AND datname = current_database()",
            (self.run_session_name(run_id),)).fetchall()
        return len(rows)

    def update_run_progress(self, run_id: int, progress: str, *,
                            act_id: int | None = None) -> None:
        """What a background job is doing right now, for a status page to poll.

        `act_id` is filled in once it becomes known - e.g. a brand-new act only
        gets a row partway through its first version - so the status page can
        link to it as soon as there is somewhere to link to.
        """
        self.conn.execute(
            "UPDATE import_runs SET progress = %s, "
            "act_id = COALESCE(%s, act_id) WHERE id = %s",
            (progress, act_id, run_id),
        )
        self.conn.commit()

    def merge_run_stats(self, run_id: int, extra: Mapping[str, Any]) -> None:
        """Fold figures into a run's `stats_json` while it is still running.

        A long import must be able to show what it has already achieved.  Until
        now `stats_json` was written once, by `finish_run`, so a two-hour run
        showed a spinner and nothing else - and a run that died halfway left no
        record of the four stages that had worked.
        """
        # The row is locked first, by a write that changes nothing, and read
        # afterwards.  Without it two writers of one run - the job's child
        # merging a stage, the request that started the job merging the notes
        # of its form - each read the same old text and the later write erased
        # the earlier one's keys.  Under READ COMMITTED the SELECT after the
        # lock sees whatever the other writer committed while this one waited.
        self.conn.execute(
            "UPDATE import_runs SET stats_json = stats_json WHERE id = %s", (run_id,))
        row = self.conn.execute(
            "SELECT stats_json FROM import_runs WHERE id = %s", (run_id,)).fetchone()
        stored = json.loads(row["stats_json"]) if row and row["stats_json"] else {}
        stored.update(extra)
        self.conn.execute(
            "UPDATE import_runs SET stats_json = %s WHERE id = %s",
            (json.dumps(stored, ensure_ascii=False), run_id),
        )
        self.conn.commit()

    def mark_run_working(self, run_id: int, worker: int | None = None) -> bool:
        """Say that this run has stopped waiting and started working.

        Every heavy job queues on one process-wide lock (`jobs.import_lock`),
        because they are all CPU-bound on a PDF and two at once is slower than
        two in a row.  A run claimed while another holds that lock is recorded
        as 'running' and does nothing for minutes - so the strip reported three
        acts as being fetched simultaneously when one was working and two were
        standing in line, and an operator could not tell which.

        `worker` is the number of the place in the queue the run took
        (`jobs.runner.JobSlots`; 0 for a job that took all of them), kept so the
        queue's page can say which worker is doing what.  A caller outside the
        queue (a command line, a module's own lock) leaves it empty.

        Called once, by `jobs.runner`, as the first thing inside the lock.
        Nothing writes it before: the absence of a time *is* "still waiting".

        Answers *whether* this run may begin, not only that it has.  A run
        stopped while it stood in the queue was finished in the request before
        this thread ever got the lock, and there is nothing left to work on:
        its target was released and another import of the same act may already
        be under way.  The `WHERE` is what makes that answer trustworthy - a
        read and then a write would answer about a row that changed in between.
        See `stop_queued_run`, which is the other half of the same decision.
        """
        cur = self.conn.execute(
            "UPDATE import_runs SET working_since = COALESCE(working_since, %s), "
            "worker = COALESCE(worker, %s) "
            "WHERE id = %s AND status = 'running'", (_now(), worker, run_id))
        self.conn.commit()
        return cur.rowcount > 0

    #: The key a run started from a terminal leaves in its `stats_json`.
    TERMINAL_KEY = "uruchomiono"
    TERMINAL_VALUE = "z terminala"

    def mark_run_working_in_this_process(self, run_id: int) -> bool:
        """`mark_run_working` for a run a command line does itself, start to end.

        A job the server starts runs in a child that names its connection after
        the run (`jobs.worker`), so a page can ask the database whether that
        process is still there (`run_sessions`).  A command run in a terminal
        had no such name, and when it was killed - Ctrl+C at the wrong moment,
        a closed window - its row stayed 'running' and every page said "w toku"
        about work nobody was doing.  This names this connection after the run
        (it is the one the command holds until it ends, and the session goes
        when the process does) and says in the run's figures that it came from
        a terminal, which is how the strip knows to look for that name.
        """
        self.name_session(self.run_session_name(run_id))
        self.merge_run_stats(run_id, {self.TERMINAL_KEY: self.TERMINAL_VALUE})
        return self.mark_run_working(run_id)

    def stop_queued_run(self, run_id: int) -> bool:
        """Finish a run that has not started working, and say whether it did.

        The queued half of stopping.  A queued run's thread is blocked on
        `jobs.import_lock` behind something that may hold it for another two
        hours, and waiting for that to notice anything is not stopping in any
        sense a person would recognise.  So the row is closed here, in the
        request - conditional on `working_since` still being null, which is the
        same column `mark_run_working` writes, so exactly one of the two
        changes a row and the loser is told rather than left guessing.

        `stats_json` is deliberately not written: a run that never started has
        no figures, and `finish_run` would replace the column rather than merge
        into it.
        """
        cur = self.conn.execute(
            "UPDATE import_runs SET status = 'stopped', finished_at = %s, "
            "error = %s, progress = NULL "
            "WHERE id = %s AND status = 'running' AND working_since IS NULL",
            (_now(), "Zatrzymane ręcznie, zanim ruszyło.", run_id))
        self.conn.commit()
        return cur.rowcount > 0

    def stop_working_run(self, run_id: int) -> bool:
        """Close the row of a run whose process has just been killed.

        Not `finish_run`, and that is the point: `finish_run` replaces
        `stats_json` wholesale, and everything the job achieved before it was
        killed is already in that column, put there by `merge_run_stats` after
        each act or each stage.  Reading it back to write it again is a chance
        to lose it and no chance to gain anything.  What the kill *adds* -
        which stages are now torn - is merged in afterwards by
        `jobs.aftermath`, on top of what is there.
        """
        cur = self.conn.execute(
            "UPDATE import_runs SET status = 'stopped', finished_at = %s, "
            "error = %s, progress = NULL WHERE id = %s AND status = 'running'",
            (_now(), "Zatrzymane ręcznie — proces zadania został zabity.", run_id))
        self.conn.commit()
        return cur.rowcount > 0

    def get_run(self, run_id: int) -> Row | None:
        return self.conn.execute(
            "SELECT * FROM import_runs WHERE id = %s", (run_id,)
        ).fetchone()

    def delete_finished_run(self, run_id: int) -> bool:
        """Remove the row of a run that is over, and say whether there was one.

        Only a finished row goes: one still `running` or `suspended` belongs to
        a worker that will write to it again, and the way to end it is to stop
        it, not to pull the row from under it.  Everything that points at a run
        (`unified_publications.run_id`, the module state's) is `ON DELETE SET
        NULL`, so nothing else has to be unpicked first.
        """
        cur = self.conn.execute(
            "DELETE FROM import_runs WHERE id = %s "
            "AND status NOT IN ('running', 'suspended')", (run_id,))
        self.conn.commit()
        return cur.rowcount > 0

    def running_runs(self) -> list[Row]:
        """Everything claimed and not yet finished, in the order it will run.

        Oldest first since this is read as a queue: `working_since` says which
        of them is actually working, and the rest are behind it in this order.
        """
        return self.conn.execute(
            "SELECT r.*, a.display_address FROM import_runs r "
            "LEFT JOIN acts a ON a.id = r.act_id "
            "WHERE r.status = 'running' ORDER BY r.id"
        ).fetchall()

    def running_run_for_target(self, target: str,
                               act_id: int | None = None) -> Row | None:
        """The download already under way for this act, if there is one.

        Propose runs are excluded: `claim_run` says why.

        A sweep of the whole library (`WHOLE_LIBRARY_TARGETS`) and the work on
        a single act exclude each other.  `import_lock` keeps them apart only
        inside one server, and `sejm`, `sejm-dev` and `sejm-kolejka` share one
        database: a reload in one and an import of act X in another both
        rewrote X's texts and units at once.  The sweep is therefore refused
        while work on a single act is running, and that work while a sweep is.
        The sweeps are deliberately not held against one another (a reload, a
        reprocess and the metadata sweep are different questions with their own
        targets); nor is the modules panel's run, which touches no act.
        """
        if target in WHOLE_LIBRARY_TARGETS:
            return self.conn.execute(
                "SELECT * FROM import_runs WHERE status = 'running' "
                "AND kind <> 'propose' AND (target = %s OR act_id IS NOT NULL "
                "OR target ~ '^[A-Za-z.]+/[0-9]+/[0-9]+$') "
                "ORDER BY id DESC LIMIT 1",
                (target,),
            ).fetchone()
        if target == MODULES_TARGET:
            return self.conn.execute(
                "SELECT * FROM import_runs WHERE status = 'running' "
                "AND kind <> 'propose' AND (target = %s OR act_id = %s) "
                "ORDER BY id DESC LIMIT 1",
                (target, act_id),
            ).fetchone()
        # Work on one act is held back by a sweep of the library; another sweep
        # or the modules panel is not work on an act.
        on_one_act = act_id is not None or bool(_ACT_TARGET.match(target or ""))
        return self.conn.execute(
            "SELECT * FROM import_runs WHERE status = 'running' "
            "AND kind <> 'propose' AND (target = %s OR act_id = %s "
            "OR target = ANY(%s)) "
            "ORDER BY id DESC LIMIT 1",
            (target, act_id, sorted(WHOLE_LIBRARY_TARGETS) if on_one_act else []),
        ).fetchone()

    def live_runs_for_act(self, act_id: int) -> list[Row]:
        """Every job under way or queued for this act, oldest first.

        `running_run_for_act` answers "is anything happening here", which is
        all a banner needs.  A badge needs more: whether anything is happening
        *to the thing the badge is about* - so a page of versions can stop saying "nie
        sprawdzono" about an odcinek whose check is second in the queue.  The
        matching is by job name; see `jobs.labels.touches`.

        Oldest first, because that is the order they will run in.
        """
        return self.conn.execute(
            "SELECT * FROM import_runs WHERE act_id = %s "
            "AND status IN ('running', 'suspended') ORDER BY id",
            (act_id,),
        ).fetchall()

    def runs_for_act(self, act_id: int, job: str | None = None,
                     limit: int = 20) -> list[Row]:
        """This act's runs, newest first, optionally of one job only.

        `live_runs_for_act` answers what is happening now; this answers what
        happened - which is what a page offering a built file needs, since the
        file outlives the run that made it.
        """
        sql = "SELECT * FROM import_runs WHERE act_id = %s"
        params: list = [act_id]
        if job:
            sql += " AND job = %s"
            params.append(job)
        sql += " ORDER BY id DESC LIMIT %s"
        params.append(limit)
        return self.conn.execute(sql, params).fetchall()

    def runs_for_job(self, job: str, limit: int = 20) -> list[Row]:
        """Runs of one job with no single act to attach to, newest first.

        `runs_for_act`'s counterpart for the jobs claimed under a target of
        their own rather than under one act's `act_id` - the library-wide
        sweeps, `eksport_wszystkich` among them, whose finished run is what a
        page offering the archive it built needs to find again.
        """
        return self.conn.execute(
            "SELECT * FROM import_runs WHERE job = %s AND act_id IS NULL "
            "ORDER BY id DESC LIMIT %s", (job, limit),
        ).fetchall()

    def running_run_for_act(self, act_id: int) -> Row | None:
        """A job already under way for this act, if there is one.

        Checked before offering "aktualizuj" again, so a second click queues a
        second full history import instead of just watching the first.
        """
        return self.conn.execute(
            "SELECT * FROM import_runs WHERE status = 'running' AND act_id = %s "
            "ORDER BY id DESC LIMIT 1",
            (act_id,),
        ).fetchone()

    def interrupt_running_runs(self) -> list[int]:
        """Fail any run still marked 'running' at process startup.

        A run only stays 'running' while its background thread is alive to
        finish it. If the process was killed or crashed mid-import, that
        thread is gone and no one will ever call `finish_run` for it - the
        row would otherwise show "w toku" forever.

        Only 'running' is touched.  A *suspended* propose run is a deliberate
        pause with jobs still queued at an external service under its run tag, and it
        must survive a restart so those can be collected; a 'stopped' one is
        already closed and carries the account of what it tore.

        A run whose child still has its session open on the server
        (`run_session_name`) is left alone.  On Windows the children die with
        the server (`jobs.runner._kill_with_us`), but on a Mac or Linux nothing
        kills them: a restarted server used to mark a still-working child's run
        interrupted, tidy the act it was in the middle of writing and, with
        `resume_jobs`, start the same import again beside it - two writers on
        one act.  The child closes its own row when it is done, as it always
        does, so leaving the row at 'running' until then is the truth.
        """
        # One statement, so a run that finishes between a separate SELECT and
        # UPDATE cannot be reported as swept (and tidied) without being so.
        swept = [int(r["id"]) for r in self.conn.execute(
            """UPDATE import_runs
               SET status = 'error', finished_at = %s, error = %s, progress = NULL
               WHERE status = 'running' AND NOT EXISTS (
                   SELECT 1 FROM pg_stat_activity
                    WHERE datname = current_database()
                      AND application_name = %s || import_runs.id::text)
               RETURNING id""",
            (_now(), "Przerwano: serwer został zrestartowany w trakcie importu.",
             self.RUN_SESSION_PREFIX),
        ).fetchall()]
        self.conn.commit()
        # Named rather than only counted, because the caller has to tidy after
        # them: a restart in the middle of a rebuild leaves exactly the torn act
        # the stop button leaves, and it deserves the same account of itself.
        # See `jobs.aftermath.tidy`, called from `web.app.create_app`.
        return swept

    def finish_run(
        self,
        run_id: int,
        status: str,
        *,
        eli: str | None = None,
        text_type: str | None = None,
        error: str | None = None,
        warnings: Sequence[str] | None = None,
        stats: dict | None = None,
        act_id: int | None = None,
    ) -> None:
        """Close a run.

        `warnings` replace what is stored when given; `stats` are folded into
        it (a key given here wins, a key only stored stays).  Replacing the
        whole text used to lose what others had written to the run meanwhile:
        the notes of the form, the link to the run that took it over, the
        mark of the schedule.  Left `None` both keep what is stored.  An error path that only knows the failure (the runner
        catching an exception, the parent seeing a child die) must not wipe
        what `merge_run_stats` collected stage by stage before things broke.
        """
        if stats is not None:
            # Under the row's lock, as in `merge_run_stats`, so two writers of
            # one run cannot erase each other's keys.
            self.conn.execute(
                "UPDATE import_runs SET stats_json = stats_json WHERE id = %s", (run_id,))
            row = self.conn.execute(
                "SELECT stats_json FROM import_runs WHERE id = %s", (run_id,)).fetchone()
            try:
                stored = json.loads(row["stats_json"]) if row and row["stats_json"] else {}
            except (TypeError, ValueError):
                stored = {}
            if not isinstance(stored, dict):
                stored = {}
            stored.update(stats)
            stats = stored
        self.conn.execute(
            """UPDATE import_runs
               SET status = %s, finished_at = %s, error = %s,
                   warnings_json = COALESCE(%s, warnings_json),
                   stats_json = COALESCE(%s, stats_json),
                   eli = COALESCE(%s, eli), text_type = COALESCE(%s, text_type),
                   act_id = COALESCE(%s, act_id), progress = NULL
               WHERE id = %s""",
            (
                status, _now(), error,
                None if warnings is None else json.dumps(list(warnings), ensure_ascii=False),
                None if stats is None else json.dumps(stats, ensure_ascii=False),
                eli, text_type, act_id, run_id,
            ),
        )
        self.conn.commit()
