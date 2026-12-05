"""Fetching an act, and watching the job that fetches it.

One of the routers `create_app` mounts; `web/deps.py` says why they are
built by a factory rather than declared at module level.
"""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ... import jobs, modules
from ...eli_client import EliClient
from ...graph import import_act
from ...jobs import resume
from ...jobs.labels import run_error
from ...full_import import stage_labels, stage_names, stage_retries
from ..deps import Deps
from ..navigation import act_or_404, safe_back
from ..status import describe_run


async def posted_fields(request: Request) -> dict[str, str]:
    """Every field the form posted, for the modules that read their own.

    The core's routes name the fields they know as parameters; what a module
    adds to a form (`Module.import_form`) is not among them, so it is read
    here, once, as text.  A dependency rather than a read in the handler,
    which is synchronous because the import it starts is long.
    """
    form = await request.form()
    return {key: value for key, value in form.items() if isinstance(value, str)}


#: What each stage of `graph.import_act` was doing when it gave up, said to the
#: person at the import form.  The stage names are the graph's node names and
#: its messages are English; the redirect used to carry both straight onto the
#: page - "resolve: Cannot parse act identifier" - which named the code that
#: failed rather than the thing the reader could fix.
_FAILED_AT: dict[str, str] = {
    "resolve": "Nie rozpoznano adresu aktu.",
    "fetch_metadata": "Nie udało się pobrać danych aktu z ELI.",
    "select_rendition": "Nie znaleziono w ELI pliku PDF tego tekstu.",
    "download": "Nie udało się pobrać tekstu.",
    "extract": "Nie udało się odczytać PDF-u.",
    "parse": "Nie udało się podzielić tekstu na przepisy.",
    "validate": "Program rozpoznał w PDF-ie za mało przepisów, żeby go zapisać "
                "— układ tego pliku jest prawdopodobnie nieobsługiwany.",
    "persist": "Nie udało się zapisać tekstu w bazie.",
}


def _failure(stage: str, error: str) -> str:
    """One failed single-text import, as the sentence the form shows.

    The Polish sentence says what went wrong; `labels.run_error` adds the
    cause where it knows one, and otherwise the recorded detail follows as it
    is, because a reader reporting the fault needs it and nobody has worded
    it yet.  An address that did not parse needs no detail beyond an example.
    """
    head = _FAILED_AT.get(stage, "Nie udało się pobrać tekstu.")
    if stage == "resolve":
        return f"{head} Wpisz go np. tak: Dz.U. 1992 nr 21 poz. 86."
    cause = run_error(error)
    if cause == error:
        return f"{head} Sprawdź adres albo spróbuj ponownie. Szczegóły: {error}"
    return f"{head} {cause}"


def router(deps: Deps) -> APIRouter:
    settings = deps.settings
    templates = deps.templates
    get_db = deps.get_db
    import_lock = deps.import_lock
    already_running = deps.already_running
    router = APIRouter()

    @router.post("/import")
    def do_import(reference: str = Form(...), text_type: str = Form(""),
                 mode: str = Form(""), zakres: str = Form("wszystko"),
                 od_nowa: str = Form(""), wroc: str = Form(""),
                 posted: dict = Depends(posted_fields)):
        """Import an act - by default, everything the API says belongs to it.

        `wroc` is the page the form was on, honoured only where it is an
        address of this application's tekst-ujednolicony area (`safe_back`):
        the form on `/ujednolicone` adds an act by fetching its text alone and
        comes back to that area, not to another module's act page.

        The default used to be one rendition, which is what this application
        did when fetching one text was all it was for.  It left an act that
        could not answer most of the questions the interface asks of it, and
        nothing said so - the reader found out by opening an empty page.

        `zakres="tylko-tekst"` keeps the old behaviour, and it stays
        synchronous because it is a minute: a person who asked for one text
        gets the act itself, not a progress page.  `mode`/`text_type` are the
        old field names and still work, so a bookmarked form does not break.
        `od_nowa` re-downloads every file rather than trusting the cache -
        the act's own `U` is republished under the same name after every
        change, so without it a re-import re-read the copy on disk.

        Either way the act is claimed first (`Database.claim_run`): a second
        request for an act already being fetched is sent to watch the run that
        is fetching it, rather than starting a second downloader over the same
        PDFs.

        What a module adds to the form - an optional check of the consolidated
        text once the import is done, say - is read from the posted fields by
        that module (`Module.import_options`) and handed to the follow-ups the
        modules queue (`Module.after_import`).  Such work is a *second run*,
        not a stage of this one - the module says why - so it gets its own row
        on `/zadania` and can be stopped without touching the import.
        """
        settings.ensure_dirs()
        back_to = safe_back(wroc, modules.import_page())
        options, notes = modules.import_options(posted, settings)
        if mode == "history":                       # the old checkbox
            zakres = "wszystko"
        target = jobs.target_of(reference)
        if zakres == "tekst-ujednolicony":
            # One text, but queued like any other job.  The synchronous path
            # below waits on `import_lock`, which another job (a sweep, a long
            # import) may hold for an hour; the browser then sat on "loading"
            # and the act showed up nowhere, not even in the queue.  The search
            # on `/ujednolicone/szukaj` adds acts this way.
            with get_db() as db:
                claim = db.claim_run(reference, None, "U", kind="single",
                                     target=target, job="ujednolicony")
            if not claim.started:
                return already_running(claim)
            jobs.start_unified_job(settings, claim.run_id, reference,
                                   variant="pobierz tekst ujednolicony",
                                   refresh=bool(od_nowa), options=options)
            return RedirectResponse(f"/importy/{claim.run_id}", status_code=303)
        if zakres != "tylko-tekst":
            with get_db() as db:
                claim = db.claim_run(reference, None, None, kind="full",
                                     target=target, job="import")
            if not claim.started:
                return already_running(claim)
            jobs.start_full_import_job(settings, claim.run_id, reference,
                                       refresh=bool(od_nowa), options=options)
            if notes:
                # A request the module could not honour, recorded on the
                # import rather than dropped: one that disappears without a
                # word looks like a checkbox that does nothing.
                with get_db() as db:
                    db.merge_run_stats(claim.run_id, notes)
            return RedirectResponse(f"/importy/{claim.run_id}", status_code=303)
        with get_db() as db:
            # Claimed like a background job, and for the same reason: this one
            # is synchronous, but two of them are still two downloads of one
            # act - and it now leaves a record of itself in the run log, which
            # the only unclaimed import path never did.
            claim = db.claim_run(reference, None, text_type or None, kind="single",
                                 target=target, job="tekst")
            if not claim.started:
                return already_running(claim)
            # This one works in the request, so it is working now and not in
            # the queue: unmarked, the queue page showed it as waiting, offered
            # to remove it, and the removal closed a row the request then
            # overwrote when it finished.
            db.mark_run_working(claim.run_id, None)
            db.conn.commit()
            client = EliClient(settings)
            try:
                # One import at a time: they are long and CPU-bound on the PDF.
                # `od_nowa` reaches this path too.  It used to stop at the
                # background job, so asking for one text "from scratch"
                # re-read the cached copy - of the one rendition, `U`, that
                # is republished under an unchanged name.
                with import_lock:
                    result = import_act(reference, client, db,
                                        text_type=text_type or None,
                                        refresh=bool(od_nowa))
            except Exception as exc:                # noqa: BLE001 - see below
                # A run left at 'running' holds this act's claim until the
                # server restarts, so no failure may skip `finish_run`.
                recorded = f"{type(exc).__name__}: {exc}"
                db.conn.rollback()      # a failed statement poisons the connection
                db.finish_run(claim.run_id, "error", error=recorded)
                # Back to the form with a sentence, not on to a bare "Internal
                # Server Error": the person asked for one text and needs to
                # know it did not come, and roughly why.
                message = f"{_FAILED_AT['download']} {run_error(recorded)}"
                return RedirectResponse(f"{back_to}?error={quote(message)}", status_code=303)
            if result.get("error"):
                stage = result.get("failed_stage") or ""
                detail = f"{stage}: {result['error']}"
                db.finish_run(claim.run_id, "error", error=detail)
                return RedirectResponse(
                    f"{back_to}?error={quote(_failure(stage, result['error']))}",
                    status_code=303)
            act = result["act"]
            stored = db.get_act(act.eli)
            db.finish_run(
                claim.run_id, "ok", eli=act.eli,
                act_id=stored["id"] if stored else None,
                stats={"jednostek": result.get("unit_count", 0)})
            # A text fetched from the act's own address is a sighting of what
            # the source serves, like the scheduled one; a module that keeps
            # such a record hears of it (`unified.registry`).
            try:
                modules.emit(modules.TEXT_FETCHED, db=db, client=client,
                             act_id=stored["id"] if stored else None,
                             text_type=getattr(result.get("rendition"), "text_type", None))
            except Exception:                       # noqa: BLE001 - the text is on file
                # The import has succeeded and its row is closed; a module's
                # listener failing must not turn that into a 500.
                db.conn.rollback()
        # Once the claim is released and the text is on file, so the check
        # reads units that have finished being rewritten - and outside the
        # `with`, because the follow-up opens a connection of its own.
        try:
            follow_up = jobs.runner.follow_ups(settings, act.eli, options)
            if follow_up is not None:
                follow_up()
            # The same for the pages the import left to be read: a synchronous
            # import never passes through `runner.start`, which is where the
            # background ones get this.  Its own row, on `/zadania`.
            jobs.visual_follow_up(settings, act.eli)()
        except Exception:                           # noqa: BLE001 - see above
            pass
        if back_to.startswith("/ujednolicone"):
            return RedirectResponse(
                f"/ujednolicone/{act.publisher}/{act.year}/{act.position}", status_code=303)
        return RedirectResponse(
            f"/act/{act.publisher}/{act.year}/{act.position}", status_code=303
        )


    @router.post("/przetworz-wszystko")
    def reprocess_everything(etap: str = Form(""), wszystkie_wersje: str = Form("")):
        """Redo, across the whole collection, what an older script produced.

        The question this answers is one about the collection rather than about
        an act: "is anything I hold the work of code I have since fixed?"  Until
        the stages recorded which version of themselves had run, it could not be
        asked at all, and the only answer available was to rebuild everything
        and compare.

        Stale-only by default, and that default is the whole point: rebuilding
        artefacts already stamped with today's version is hours of work to
        arrive back where it started.  `wszystkie_wersje` lifts it for whoever
        deliberately wants everything done again.

        Claimed under a target of its own, so a metadata sweep and a reprocess
        do not block each other and neither is reported as the other.  What
        they do share is `import_lock`, which the job holds for its whole run:
        nothing else happens until it finishes.  It *can* be stopped early -
        `POST /zadania/{id}/zatrzymaj` kills the process doing it - and every
        act it had already committed stays, while the act it was torn out of
        says so on its own page (`jobs.aftermath`).  Said in the button's own
        confirmation, not only here.
        """
        settings.ensure_dirs()
        with get_db() as db:
            claim = db.claim_run(
                "wszystkie akty", None, None, kind="update",
                job="przetworz_wszystko", target=jobs.WHOLE_LIBRARY)
        if not claim.started:
            return already_running(claim)
        jobs.start_reprocess_all_job(
            settings, claim.run_id, stage=etap,
            only_stale=not wszystkie_wersje,
            variant=f"przetwórz wszystko od nowa: {etap or 'wszystko'}")
        return RedirectResponse(f"/importy/{claim.run_id}", status_code=303)


    @router.post("/wczytaj-wszystko")
    def reload_everything():
        """Refetch every imported act from the API, from scratch.

        Unlike "Przetwórz od nowa" this downloads: every stage of an ordinary
        import, `refresh=True` throughout, for every act already held - the
        collection-wide form of `import --refresh`. Claimed under a target of
        its own, so it neither blocks nor is reported as the metadata sweep or
        the reprocess sweep, which ask different questions about the same
        collection. It shares `import_lock` with the rest, so nothing else
        heavy runs at the same time, and it can be stopped from the queue page
        - what has already been re-fetched stays.
        """
        settings.ensure_dirs()
        with get_db() as db:
            claim = db.claim_run(
                "wszystkie akty", None, None, kind="update",
                job="wczytaj_wszystko", target=jobs.RELOAD_LIBRARY)
        if not claim.started:
            return already_running(claim)
        jobs.start_reload_all_job(
            settings, claim.run_id, variant="wczytaj wszystko od nowa")
        return RedirectResponse(f"/importy/{claim.run_id}", status_code=303)


    @router.post("/zaktualizuj-wszystko")
    def update_everything():
        """Bring every imported act up to date, fetching only what is new.

        The collection-wide form of "Pobierz wszystko" on one act: every stage
        for every act, with the download cache honoured and the stages
        incremental - what the source has not changed is not read again, and
        the intervals of reconstructed versions nothing touched are not
        rebuilt.  The same job and the same target as `/wczytaj-wszystko`,
        which is the version that fetches everything again, so the two cannot
        run at once and neither is reported as the other.
        """
        settings.ensure_dirs()
        with get_db() as db:
            claim = db.claim_run(
                "wszystkie akty", None, None, kind="update",
                job="wczytaj_wszystko", target=jobs.RELOAD_LIBRARY)
        if not claim.started:
            return already_running(claim)
        jobs.start_reload_all_job(
            settings, claim.run_id, refresh=False,
            variant="zaktualizuj wszystkie akty")
        return RedirectResponse(f"/importy/{claim.run_id}", status_code=303)


    @router.get("/importy/{run_id}", response_class=HTMLResponse)
    def job_status(request: Request, run_id: int, fragment: int = 0,
                   juz_trwa: int = 0, wznow: str = ""):
        """Where a background import is sent, so the browser is never left hanging.

        `juz_trwa=1` says the caller was sent here instead of starting a
        second download of this act (`Database.claim_run`), which the page has
        to say out loud - a form post that silently lands on somebody else's
        run looks like a button that did nothing.

        `fragment=1` returns just the body of the report, for the page's own
        poller.  The page used to promise "odświeża się sama co kilka sekund"
        and had not since the `<meta refresh>` came out - the refresh that was
        reloading a review page under a reviewer mid-correction.  This
        one replaces its own contents and reloads nothing.
        """
        with get_db() as db:
            run = db.get_run(run_id)
            if run is None:
                raise HTTPException(404, "Nie ma takiego zadania — mogło zostać usunięte. Zobacz listę na stronie Zadania.")
            act = db.get_act_by_id(run["act_id"]) if run["act_id"] else None
            # What the run *is*, by the same catalogue the queue uses.  The
            # page was headed "Import:" for every job that redirects here -
            # an export, a reprocess, a model reading - and named it by the
            # ELI id it was asked about.
            job = describe_run(run)
            return templates.TemplateResponse(
                request, "_import_report.html" if fragment else "importy.html",
                {"run": run, "act": act, "job": job, "stage_labels": stage_labels(),
                 "stage_order": stage_names(),
                 "stage_retry": stage_retries(), "already_running": bool(juz_trwa),
                 "not_resumed": wznow == "nie",
                 "can_resume": resume.can_resume_by_hand(run)},
                # What the poller reads to know the run has ended, instead of
                # looking for a word of the label in the markup.
                headers={"X-Run-Status": str(run["status"])},
            )


    @router.post("/act/{publisher}/{year}/{position}/aktualizuj")
    def update_act(publisher: str, year: int, position: int,
                   ujednolicony: str = Form(""), wszystko: str = Form(""),
                   przetworz: str = Form(""), tylko_przestarzale: str = Form(""),
                   przetworz_tekst: str = Form(""), od_nowa: str = Form(""),
                   posted: dict = Depends(posted_fields)):
        """Fetch one of the things an act is assembled from.

        One endpoint, one field per artefact, because they are separate work:

        `wszystko`          every stage of the import, in order, from the
                            readable text outwards - what `POST /import` does
        `ujednolicony`      the act's own current text - one PDF, one minute
        `przetworz`         read the stored PDFs again from the disk and
                            recompute a stage (or all of them) for every version
        `przetworz_tekst`   the same for one stored edition, whose id this
                            carries.  Fetches nothing

        A module adds fields of its own (`Module.update_actions`), claimed and
        run like these; they are asked after the fields above, so a form
        carrying two runs the one that subsumes the other.  `od_nowa` fetches
        every file again instead of reading the copies in the cache.

        A field a module adds as an `update_fields` handler is the odd one out
        and is handled before everything else, including before the claim: it
        starts work that fetches nothing and changes nothing and waits on
        somebody else's queue, so holding this act's import target for its
        whole run - which is what going through the claim below would do - is
        exactly what putting that work on its own lock was meant to avoid.
        """
        for field, handler in modules.update_field_handlers().items():
            if posted.get(field):
                return handler(deps, publisher, year, position, posted[field])

        # Before `claim_run`: a value that fails `int()` further down would
        # leave the run it claimed at "running" with nothing working on it.
        przetworz_tekst = przetworz_tekst.strip()
        if przetworz_tekst and not przetworz_tekst.isdigit():
            raise HTTPException(400, "Pole przetworz_tekst musi być numerem tekstu.")

        # What the form is asking for: this application's own work first, then
        # whatever a module reads out of it.  `variant` is the sentence the run
        # log keeps, `field` the job's own name.
        if wszystko:
            variant, field, start = "pobierz wszystko", "wszystko", None
        elif przetworz:
            variant, field, start = f"przetwórz od nowa: {przetworz}", "przetworz", None
        elif przetworz_tekst:
            variant, field, start = (f"przetwórz od nowa wersję: {przetworz_tekst}",
                                     "przetworz_tekst", None)
        elif ujednolicony:
            variant, field, start = "pobierz tekst ujednolicony", "ujednolicony", None
        else:
            chosen = modules.update_action(posted)
            if chosen is None:
                # Refused before the claim: a form that names nothing this
                # install can do used to open a run called "Aktualizacja aktu"
                # and close it `ok` with a note, which put an empty success in
                # the queue's history for a click that did nothing.
                raise HTTPException(400, "Formularz nie wskazuje żadnego działania do wykonania.")
            variant, field, start = chosen.variant, chosen.field, chosen.start
        reference = f"{publisher.upper()}/{year}/{position}"
        with get_db() as db:
            # An act that holds no text yet is a legitimate target: fetching its first
            # text is exactly what it needs, so the lookup is by address and only a
            # missing act gets the usual 404.
            act = db.get_act(reference)
            if act is None:
                act, _text = act_or_404(db, publisher, year, position)
            # Before anything is changed or fetched: an act already being
            # worked on is not worked on twice, and what a module throws away
            # for a rebuild (`UPDATE_CLAIMED`) must not go for a run that is
            # then refused.
            claim = db.claim_run(reference, act["eli"], None, kind="update",
                                 act_id=act["id"], job=field,
                                 target=jobs.target_of(reference))
            if not claim.started:
                return already_running(claim)
            run_id = claim.run_id
            try:
                with db.conn:
                    modules.emit(modules.UPDATE_CLAIMED, db=db, act_id=act["id"],
                                 fields=tuple(key for key, value in posted.items() if value))
            except Exception as exc:                # noqa: BLE001 - release the claim
                # The run is claimed and nothing is going to work on it: left
                # at 'running' it holds the act until the server restarts.
                db.conn.rollback()
                db.finish_run(run_id, "error", error=f"{type(exc).__name__}: {exc}")
                raise
        # Dispatched widest-first, so a form carrying two fields runs the job
        # that subsumes the other rather than silently dropping one.
        try:
            if wszystko:
                # Widest of all: it subsumes every other field on this form.
                jobs.start_full_import_job(settings, run_id, reference, variant=variant,
                                           refresh=bool(od_nowa))
            elif przetworz:
                # After `wszystko`, which subsumes it: a re-run redoes several of
                # the stages the narrower buttons start, so a form carrying both is
                # asking for this one.
                jobs.start_reprocess_job(
                    settings, run_id, reference, stage=przetworz,
                    only_stale=bool(tylko_przestarzale), refresh=bool(od_nowa),
                    variant=variant)
            elif przetworz_tekst:
                # After `przetworz`, which subsumes it: that one redoes these
                # stages for every version.
                jobs.start_reprocess_text_job(
                    settings, run_id, reference, text_id=int(przetworz_tekst),
                    variant=variant)
            elif ujednolicony:
                jobs.start_unified_job(settings, run_id, reference, variant=variant,
                                       refresh=True)
            elif start is not None:
                start(settings, run_id, reference, variant)
            else:
                with get_db() as db:
                    db.finish_run(run_id, "ok", stats={"note": variant})
        except Exception as exc:                    # noqa: BLE001 - release the claim
            # Starting the job failed after the act was claimed; with no job
            # to close the row it would keep the act 'running' until a restart.
            with get_db() as db:
                db.conn.rollback()
                db.finish_run(run_id, "error", error=f"{type(exc).__name__}: {exc}")
            raise
        return RedirectResponse(f"/importy/{run_id}", status_code=303)

    return router
