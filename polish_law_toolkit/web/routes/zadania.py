"""The work queue: what is running, what is waiting, and what just finished.

One of the routers `create_app` mounts; `web/deps.py` says why they are built
by a factory rather than declared at module level.

Until now this existed in three places and answered in none of them.  A strip
on every page named the act being worked on and not the work; `/importy/{id}`
answered about one run if you already knew its number; a module's page showed
its own service's queue and nothing else; and the front page carried two tables that
were a worse copy of all three.  Nothing anywhere said that of three jobs
marked "w toku", one was working and two were queued behind it on
`jobs.import_lock`.

So: one page, in the order things will actually happen.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from ... import jobs
from ...plans import view
from .. import estimate, waiting
from ..deps import Deps
from ..status import (
    collapse_repeats, describe_run, flag_runs_without_a_process, fold_series, group_runs, page_status)


def router(deps: Deps) -> APIRouter:
    settings = deps.settings
    templates = deps.templates
    get_db = deps.get_db
    router = APIRouter()

    @router.get("/stan", response_class=HTMLResponse)
    def status_fragment(request: Request):
        """The strip itself, rendered, for the page's own poller.

        The strip used to be built twice - once by `_status.html` and once again
        in JavaScript in `base.html` - which is two sources of truth for the
        same six sentences, in two languages, and they had already drifted.
        This is the same idiom `/importy/{id}?fragment=1` uses: the server
        renders, the page swaps one element's contents, and nothing reloads.

        Empty when there is nothing to say; the caller removes the strip.
        """
        return templates.TemplateResponse(
            request, "_status.html", {"status": request.state.status})

    @router.get("/zadania", response_class=HTMLResponse)
    def zadania(request: Request, fragment: int = 0, bez_procesu: int = 0):
        """Everything asked for and not yet done, plus what was done lately."""
        with get_db() as db:
            state = page_status(db, settings)
            # Everything still live is already listed above, under the heading
            # that says what it is doing.  Repeating it here as "ostatnio
            # zakończone" would say it had finished.
            state["working"].sort(key=lambda r: (r.get("worker") is None, r.get("worker") or 0, r["id"]))
            live = {r["id"] for r in state["working"] + state["queued"]}
            recent = [describe_run(r) for r in db.recent_runs(24)
                      if r["id"] not in live][:20]
            slots = max(1, int(getattr(settings, "parallel_jobs", 1) or 1))
            waiting.explain(state, slots)
            estimate.annotate(state, [dict(r) for r in db.recent_runs(60)], slots=slots)
            state["queue_items"] = group_runs(state["queued"])
            # What the schedule says about the same work, so that this page is
            # the one place that answers "what is going on" and points on to
            # `/harmonogram` for "what is planned".
            plans = [p for p in view.rows(db, settings) if not p["info_only"]]
        return templates.TemplateResponse(
            request, "_zadania.html" if fragment else "zadania.html",
            {"stan": state, "recent": fold_series(collapse_repeats(recent))[:10], "bez_procesu": bool(bez_procesu), "plany": plans},
        )

    @router.post("/zadania/{run_id}/zatrzymaj")
    def zatrzymaj(run_id: int):
        """Stop one job: at once if it is queued, by killing it if it is not.

        Two cases, and they are not the same operation.  A run still queued has
        a thread blocked on `jobs.import_lock` behind something that may hold it
        for another two hours; waiting for that to notice anything is not
        stopping.  So its row is closed here, in the request - and then the
        thread declines to start, because `mark_run_working` refuses a row that
        is no longer running.  A run that is *working* cannot be closed from
        here at all until its process is gone: `jobs.stop_job` kills it first
        and writes the row second, so that by the time the waiting thread reads
        the row back it already says who did it.

        The two are told apart by the database rather than by reading the row
        first: `stop_queued_run` updates only where `working_since` is still
        null, and `mark_run_working` writes that same column, so exactly one of
        them changes a row and the loser is told.  Reading and then deciding
        would leave the window where the job starts working in between - and a
        job that then ran to completion over a row a person had been shown as
        stopped.

        A propose run keeps its own meaning: it is suspended, exactly as the
        module's own page does it, because the readings it already sent are
        paid for and resuming collects them.  Cancelling those - which throws
        them away - stays on that page, behind its own warning.

        Pressing this twice is ordinary rather than exceptional: the queue
        replaces itself every five seconds, so a person can press a button that
        names a run which has since finished.  Every branch answers 303.
        """
        with get_db() as db:
            run = db.get_run(run_id)
            if run is None:
                raise HTTPException(404, "Nie ma takiego zadania.")
            if run["status"] != "running":
                return RedirectResponse("/zadania", status_code=303)
            # `suspend_job` is the module's that runs work at an external
            # service (`Module.job_api`); without
            # it no run of this kind can have been started, and the run is
            # stopped like any other.
            suspend = getattr(jobs, "suspend_job", None)
            if run["kind"] == "propose" and suspend is not None:
                suspend(run_id)
                db.update_run_progress(run_id, "wstrzymywanie…")
                return RedirectResponse("/zadania", status_code=303)
            if db.stop_queued_run(run_id):
                jobs.runner.abandon(run_id)
                return RedirectResponse("/zadania", status_code=303)
        if not jobs.stop_job(settings, run_id):
            # No child of this server was working on the run.  The row is
            # closed all the same (it is also the way out of a row a dead
            # server left behind), but the job may be running in another
            # server on this database, which this one cannot kill - so the
            # page says so instead of showing a stopped job as certainly stopped.
            return RedirectResponse("/zadania?bez_procesu=1", status_code=303)
        return RedirectResponse("/zadania", status_code=303)

    @router.post("/zadania/{run_id}/wznow")
    def wznow(run_id: int):
        """Take up a stopped or failed job where it left off, as a run of its own.

        The restart of the server does this by itself (`jobs.resume`); this is
        the same for a job a person stopped, which that never touches.  The new
        run does only what the old one did not finish.  When there is nothing
        to take up (already taken over, or a kind of job that cannot say where
        it stood) the answer is the old run's page, which says so.
        """
        from ...jobs import resume

        new_id = resume.resume_by_hand(settings, run_id)
        if new_id is None:
            # Nothing was started (already taken over, the act is busy, or the
            # start failed), and the old run's page says so.
            return RedirectResponse(f"/importy/{run_id}?wznow=nie", status_code=303)
        return RedirectResponse(f"/importy/{new_id}", status_code=303)

    @router.get("/stan.json")
    def status_json():
        """The status strip's own data, for the page to poll.  The core's:
        the strip is on every page, whichever modules are on."""
        with get_db() as db:
            return JSONResponse(page_status(db, settings))

    return router
