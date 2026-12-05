"""The application itself: what it is made of, and in what order.

Everything a page is rendered with is plain HTML and one stylesheet, so it
works offline and needs no build step.  There is one inline script, and it
does one thing: refresh the status strip in place.  It replaced two
`<meta http-equiv="refresh">` tags, one of which reloaded a review page
under a reviewer every five seconds and took their half-typed correction with
it.  Every page is rendered whole by the server and is
correct without it; the static export carries neither.

The routes themselves live in `routes/`, one module per group of screens;
`deps.py` says why each is built by a factory.  What is left here is the
assembly: the template environment, the status strip that goes on every
page, and the order the routers are mounted in.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote, urlsplit

from fastapi import Depends, FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import FileResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from ..config import Settings
from ..offline import is_offline
from ..db import Database
from ..eli_client import TEXT_TYPE_LABELS
from ..ids import eli_citation
from ..diffing import NEEDS_ATTENTION, NEIGHBOUR_KINDS, STRUCTURAL, direction_of
from .. import i18n, jobs, modules
from ..modules import state as module_state
from . import machinery, person
from .gate import module_gate
from .hook_slot import hook_slot
from .komunikaty import komunikaty
from .version import server_version
from ..jobs import labels as job_labels, liveness
from . import root_path, status
from .deps import Deps
#: Re-exported on purpose: `web.app` is the name the suite and
#: `web/export.py` know these by, and moving where a helper is defined
#: should not move where it is found.
from .cards import material_cards  # noqa: F401
from .kinds import CORE_ORDER, KINDS, ORDER, kind_of, kind_of_view  # noqa: F401
from ..kinds import has_file
from .navigation import area_of, viewing  # noqa: F401
from .paging import PAGE_SIZES, Page  # noqa: F401
from .rendering import (check_value, eksport,  # noqa: F401
                        tryb_ocen,
                        field_diff, nest,
                        pdf_fragment, plural, render_unit_text,
                        line_hit, mark_target, script_version,
                        diagnosis, frame_of, gap_neighbours, target_ordinal,
                        search_phrase, snippet_html, unit_marker, word_diff)
from ..provenance import STAGES, consequence
from ..words import file_size, number
from ..verify.labels import CHECK_KIND
from ..verify.structural import DIFF_BACKED_CHECKS
from .routes import mounted
from .routes.home import (area_css, areas as home_areas, sub_areas as home_sub_areas, badges as pill_badges,
                          settings_tabs, task_tabs, tools as nav_tools)

TEMPLATES = Path(__file__).parent / "templates"


#: Hosts from which only this machine can reach the server.
LOOPBACK = frozenset({"127.0.0.1", "::1", "localhost", ""})


#: What the framework says when no handler of ours refused, in the page's language.
_GENERIC_REFUSALS = {
    "Not Found": "Nie ma takiej strony. Sprawdź adres albo wróć do listy aktów.",
    "Method Not Allowed": "Tej strony nie otwiera się w ten sposób. Wróć i użyj przycisku na stronie.",
    "Internal Server Error": "Coś poszło nie tak w programie. Spróbuj ponownie.",
}


def create_app(settings: Settings, host: str = "127.0.0.1",
               interrupt_stale: bool = True,
               get_db: Callable[[], Any] | None = None,
               resume_jobs: bool = False) -> FastAPI:
    """`host` is the address the server was told to bind.

    It decides one thing: whether a settings page will accept a secret typed into
    a form.  Writing a bearer token to disk over a request is
    reasonable when only this machine can send that request and not otherwise,
    and `serve --host 0.0.0.0` is offered.

    `interrupt_stale` is what makes a fresh process honest about the runs the
    last one left at "running": nothing is working on them any more, and the
    interface would otherwise repeat that claim for ever.  It is off for the
    one caller that builds an app *inside* a running process - the review
    a module's exporter - because there the runs marked "running" include the
    job doing the building, and it would declare itself interrupted at the
    moment it started.

    `resume_jobs` goes on with the jobs the last process was killed in the
    middle of (`jobs.resume`).  Off by default and on only in `serve`: a test
    or an exporter that builds an app must not start a continuation of a run
    it happens to find.
    """
    settings.ensure_dirs()
    bound_to_loopback = host in LOOPBACK
    # Which modules are switched on is the database's to say, and is asked
    # again every few seconds - another server may change it (`modules/state.py`).
    module_state.install_source(settings.database_url)
    if interrupt_stale and liveness.register_and_check_alone(settings.database_url):
        from ..jobs import aftermath

        with Database(settings.database_url) as db:
            # Tidied, not only marked: a server that died mid-job leaves
            # the same half-done act as the stop button does, and an act that
            # says nothing about it is the failure this whole feature is about.
            swept_runs = db.interrupt_running_runs()
            for swept in swept_runs:
                aftermath.tidy(settings, db, swept)
        if resume_jobs and swept_runs:
            from ..jobs import resume

            resume.resume_interrupted(settings, swept_runs)
    app = FastAPI(title="Polskie prawo — API", docs_url="/api/docs", openapi_url="/api/openapi.json")
    # The core's templates first, then each module's own (`web/templates/` in
    # its directory), so a module brings its pages with it and a name the
    # core defines cannot be shadowed by one.
    templates = Jinja2Templates(directory=[str(TEMPLATES), *map(str, modules.template_dirs())])
    templates.env.filters["fromjson"] = lambda s: json.loads(s) if s else []
    templates.env.filters["snippet_html"] = snippet_html
    # Whether this installation serves a page at all: a published page may point at
    # one a module brings only where the module is present (`/paczki`), and the
    # link is simply not drawn where it is not.
    templates.env.globals["page_exists"] = lambda path: any(
        getattr(route, "path", None) == path for route in app.routes)
    templates.env.globals["server_version"] = server_version
    # The banner of `base.html`: read afresh for each page, because a switch made
    # through another server on the same data directory must show here too.
    templates.env.globals["offline_mode"] = lambda: is_offline(settings)
    templates.env.globals["pdf_fragment"] = pdf_fragment
    templates.env.globals["search_phrase"] = search_phrase
    templates.env.globals["line_hit"] = line_hit
    templates.env.globals["mark_target"] = mark_target
    from .routes.corrections import ROLE_LABELS
    templates.env.globals["role_names"] = ROLE_LABELS
    templates.env.globals["diagnosis"] = diagnosis
    templates.env.globals["frame_of"] = frame_of
    templates.env.globals["gap_neighbours"] = gap_neighbours
    templates.env.globals["target_ordinal"] = target_ordinal
    templates.env.globals["direction_of"] = direction_of
    templates.env.globals["neighbour_kinds"] = NEIGHBOUR_KINDS
    templates.env.globals["word_diff"] = word_diff
    templates.env.globals["render_unit_text"] = render_unit_text
    templates.env.globals["field_diff"] = field_diff
    templates.env.globals["marker"] = unit_marker
    templates.env.globals["needs_attention"] = NEEDS_ATTENTION
    templates.env.globals["check_kind"] = CHECK_KIND
    templates.env.globals["diff_backed_checks"] = DIFF_BACKED_CHECKS
    templates.env.globals["structural"] = STRUCTURAL
    templates.env.globals["plural"] = plural
    # Numbers and sizes in a sentence, written the Polish way (`words`).
    templates.env.filters["liczba"] = number
    templates.env.filters["rozmiar"] = file_size
    # `DU/1993/1` -> "Dz.U. 1993 poz. 1", for every place that holds only the
    # ELI id of an act; see `ids.eli_citation`.
    templates.env.filters["adres"] = eli_citation
    # A stored UTC moment as "dziś o 10:44" in local time (`estimate.when_text`).
    from .estimate import when_text, left_text
    templates.env.filters["kiedy"] = when_text
    templates.env.filters["zostalo"] = left_text
    templates.env.globals["tryb_ocen"] = tryb_ocen
    templates.env.globals["eksport"] = eksport
    templates.env.globals["area_of"] = area_of
    # The interface's language (`polish_law_toolkit/i18n.py`): `tr(...)` in
    # a template, and the language switch in the header.
    templates.env.globals["tr"] = i18n.tr
    templates.env.filters["tr_"] = i18n.tr
    templates.env.finalize = i18n.finalize
    templates.env.globals["languages"] = i18n.LANGUAGES
    templates.env.globals["language"] = i18n.CURRENT.get
    # The bar's areas and whether a module is on, asked on every render: the
    # modules panel can change either without a restart (`modules/state.py`).
    templates.env.globals["areas"] = home_areas
    templates.env.globals["sub_areas"] = home_sub_areas
    templates.env.globals["tools"] = nav_tools
    templates.env.globals["pill_badges"] = pill_badges
    templates.env.globals["area_css"] = area_css
    templates.env.globals["settings_tabs"] = settings_tabs
    templates.env.globals["task_tabs"] = task_tabs
    templates.env.globals["module_on"] = modules.is_active
    # What the modules put into the slots the core's templates leave open
    # (`Module.fragments`), asked on every render for the same reason.
    templates.env.globals["fragments"] = modules.fragments
    # What other modules put into a place a module's template leaves for them
    # (`modules/hooks.py`): each contribution rendered on its own, so that one
    # which fails is said and the page stays.
    templates.env.globals["slot"] = hook_slot
    templates.env.globals["komunikaty"] = komunikaty
    templates.env.globals["act_switch"] = modules.act_switch
    # The kinds the legend lists: the ones a module that is on names, not every
    # one a module present could (`modules.dormant_keys`).
    templates.env.globals["legend_kinds"] = lambda: [
        key for key in ORDER
        if key in CORE_ORDER or key not in modules.dormant_keys("WEB_KINDS")]
    # The captions and the specially shaped keys of a run's figures that the
    # modules add to the core's own (`_run_figures.html`), and the names of the
    # renditions - read on every render, as the vocabulary is plain data.
    templates.env.globals["run_figure_labels"] = lambda: modules.vocabulary_dict("RUN_FIGURE_LABELS")
    templates.env.globals["run_figure_special"] = lambda: modules.vocabulary_tuple("RUN_FIGURE_SPECIAL")
    templates.env.globals["rendition_names"] = lambda: TEXT_TYPE_LABELS
    # What a job is, in words, for the pages that hold a bare `job` name rather
    # than a run row - the act list reads one out of `act_summary`.  One
    # vocabulary for every page; see `jobs.labels`.
    templates.env.globals["job_title"] = lambda job: job_labels.describe(job).title
    templates.env.globals["run_status"] = job_labels.run_status
    templates.env.globals["check_value"] = check_value
    # Which script produced an artefact, unknown included - one wording
    # for all of them, so no page can invent its own way of saying that
    # it does not know.  See `rendering.script_version`.
    templates.env.globals["wersja_skryptu"] = script_version
    # The register itself, so a template can ask what today's version of a
    # stage is without the route having to pass it down.
    templates.env.globals["etapy"] = STAGES
    # What a stage's provenance costs, worded by what is known about it -
    # an unstamped artefact must not be described as an old one.
    templates.env.globals["skutek"] = consequence
    # What the modules give their templates (`Module.jinja_globals`), after the
    # core's own so that a module can replace one.
    for provide in modules.loaded("jinja_globals"):
        templates.env.globals.update(provide())
    # The document-kind vocabulary, read by `_rodzaj.html`'s macros -
    # an imported macro sees only `env.globals`, never the caller's context.
    templates.env.globals["rodzaje"] = KINDS
    templates.env.globals["rodzaje_kolejnosc"] = ORDER
    templates.env.globals["rodzaj_tekstu"] = kind_of
    templates.env.globals["rodzaj_widoku"] = kind_of_view
    # Whether a stored text was read from a file of its own (`kinds.has_file`),
    # for the pages that offer to open, download or compare with it.
    templates.env.globals["ma_plik"] = has_file
    # One synchronous import at a time, shared with the background jobs in
    # `jobs.py` - they are all long and CPU-bound on the PDF.
    import_lock = jobs.import_lock

    def open_db() -> Database:
        return Database(settings.database_url)

    def plan_automat(key: str):
        """The verdict row of one plan for a module's own page; `None` when it is not declared."""
        from ..plans import view

        try:
            with (get_db or open_db)() as plan_db:
                return view.row_of(plan_db, settings, key)
        except Exception:                                  # noqa: BLE001 - a page, not the row
            return None

    templates.env.globals["plan_automat"] = plan_automat

    _not_running: dict = {"at": 0.0, "value": []}

    def automaty_stoja():
        """The modules that should run by themselves and do not, for the number in every page's header.

        Asked on every page, so kept for half a minute: it reads every plan's state.
        """
        import time

        from .. import stages as stages_

        if time.monotonic() - _not_running["at"] > 30:
            try:
                with (get_db or open_db)() as header_db:
                    _not_running["value"] = [
                        {"name": m["name"], "label": m["label"]} for m in stages_.not_running(header_db, settings)]
            except Exception:                              # noqa: BLE001 - a number, not the page
                _not_running["value"] = []
            _not_running["at"] = time.monotonic()
        return _not_running["value"]

    templates.env.globals["automaty_stoja"] = automaty_stoja

    def etapy_dla(kind: str, ids: list):
        """`{id: flow}` for the texts of one kind, the same steps for every module (`stages`)."""
        from .. import stages

        try:
            with (get_db or open_db)() as stage_db:
                return stages.of(kind, stage_db, list(ids))
        except Exception:                                  # noqa: BLE001 - a column, not the page
            return {}

    def kroki_dla(kind: str, ids: list):
        from .. import stages

        try:
            with (get_db or open_db)() as stage_db:
                return stages.funnel(kind, stage_db, list(ids))
        except Exception:                                  # noqa: BLE001
            return []

    from .. import stages as _stages
    templates.env.globals["etapy_dla"] = etapy_dla
    templates.env.globals["kroki_dla"] = kroki_dla
    templates.env.globals["stan_etapu"] = _stages.STATE_WORDS
    templates.env.globals["glify"] = _stages.GLYPHS
    # A connection per request, borrowed from the pool and returned when the
    # request ends.  An exporter that makes sixteen thousand requests in a row
    # through a test client lends its own instead so that it does not take
    # that many turns at the pool.
    deps = Deps(settings=settings, templates=templates, get_db=get_db or open_db,
                import_lock=import_lock, bound_to_loopback=bound_to_loopback)

    #: Paths the strip has no business on: the JSON API, its own endpoint, and
    #: the two that stream bytes rather than a page.
    NO_STATUS = ("/api", "/stan.json", "/static")

    @app.middleware("http")
    async def interface_language(request: Request, call_next):
        """Draw the page in the language the reader chose (`i18n`).

        An export is a file for anyone and is always in Polish, whatever
        the reader of the server that built it had picked.
        """
        building = request.headers.get("x-eksport") == "1"
        i18n.CURRENT.set(i18n.DEFAULT if building
                         else i18n.choose(request.cookies.get(i18n.COOKIE)))
        return await call_next(request)

    @app.get("/jezyk/{lang}", include_in_schema=False)
    def set_language(lang: str, wroc: str = "/"):
        """Remember the language for a year and go back to the page it was chosen on."""
        # Only a path of this server: `//host` and `/\\host` would leave it.
        back = wroc if wroc.startswith("/") and not wroc.startswith(("//", "/\\")) else "/"
        response = RedirectResponse(back, status_code=303)
        response.set_cookie(i18n.COOKIE, i18n.choose(lang), max_age=31536000,
                            samesite="lax", path="/")
        return response

    @app.middleware("http")
    async def attach_status(request: Request, call_next):
        """Put the strip's data on every request rather than in every handler.

        `TemplateResponse(request, ...)` already puts `request` into the
        context, so the layout can read it and no route needs to remember -
        the same reasoning the act bar is included under.
        """
        path = request.url.path
        request.state.status = None
        # An exporter renders tens of thousands of pages through this app and
        # throws the strip away on every one of them; asking for it would be
        # a fresh connection and three queries per page, for markup
        # `export_mode` has already removed.
        building = request.headers.get("x-eksport") == "1"
        if not (building or path.startswith(NO_STATUS)
                or path.endswith(("/pdf", "/export.zip"))):
            # Only the strip's own endpoint asks an external service (a
            # module's, `Module.status`); every other page takes what that
            # asking left behind.  The strip is refreshed in
            # place from `/stan` every thirty seconds (see `base.html`), so a
            # page render waiting on three HTTP probes bought nothing and cost
            # up to three seconds each - on the event loop, so it was every
            # concurrent request that waited, not only this one.
            probe = path == "/stan"

            def read() -> dict:
                with deps.get_db() as db:
                    return status.page_status(db, settings, probe=probe)

            try:
                # Off the loop as well: three queries against a gigabyte-sized
                # database are not something an `async` middleware may do
                # in-line.
                request.state.status = await run_in_threadpool(read)
            except Exception:                  # noqa: BLE001 - never break a page
                request.state.status = None
        return await call_next(request)

    @app.middleware("http")
    async def act_pages_without_their_area(request: Request, call_next):
        """Send a reader of an act page to the area that reads it, where the
        act's own area is not installed (`modules.act_page_elsewhere`).

        Only a page being read: a form posted to the act keeps its address,
        and an export renders `/act/...` on purpose and rewrites its links
        from that base, so it is never redirected.
        """
        path = request.url.path
        if (request.method in ("GET", "HEAD") and path.startswith("/act/")
                and request.headers.get("x-eksport") != "1"
                and "export" not in request.query_params):
            target = await run_in_threadpool(modules.act_page_elsewhere, path)
            if target:
                query = f"?{request.url.query}" if request.url.query else ""
                return RedirectResponse(target + query, status_code=307)
        return await call_next(request)

    @app.middleware("http")
    async def refuse_cross_site_writes(request: Request, call_next):
        """Refuse a form posted from another site to this one.

        Every write here is a plain form POST, and the server listens on a
        well-known local port: any page open in the same browser could post
        `.../usun-dane` or `.../zatrzymaj` to it.  The browser says where the
        request came from (`Origin`, or `Sec-Fetch-Site`), so a write whose
        origin is not this very host is refused.  A request with neither header
        (a script, the test client, `curl`) is not a browser being steered by a
        page and passes as before.
        """
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("origin")
            fetch_site = request.headers.get("sec-fetch-site")
            foreign = fetch_site == "cross-site"
            if origin and origin != "null":
                foreign = foreign or urlsplit(origin).netloc != request.headers.get("host", "")
            elif origin == "null":
                foreign = True
            if foreign:
                return PlainTextResponse(
                    "Odmowa: żądanie zapisu przyszło z innej strony niż ta aplikacja.",
                    status_code=403)
        return await call_next(request)

    @app.middleware("http")
    async def shut_machinery_to_strangers(request: Request, call_next):
        """Where nobody is signed in and the server is open to the network, nobody here is a
        person with a role, so the machinery stays shut (as `Deps.can_change` says).

        `/ustawienia` itself holds the address of a service the program sends a secret to: a
        stranger who could point it elsewhere would be handed the secret.  A module that brings
        login (`Module.request_gates`) stands outside this and has already said, by
        `person.LOGIN_ON` or `request.state.gated`, that the person is dealt with by its rules.
        A request from inside this process (the exporter's test client) is not a stranger.
        """
        in_process = bool(request.client and request.client.host == "testclient")
        if (not in_process and not deps.bound_to_loopback and not person.LOGIN_ON.get()
                and not getattr(request.state, "gated", False)
                and machinery.is_machinery(request.method, request.url.path)):
            return PlainTextResponse("Bez logowania zmiany ustawień i uruchamianie pobierania są możliwe "
                                     "tylko na komputerze z serwerem.", status_code=403)
        return await call_next(request)

    # Declared last, so outermost: the modules that stand in front of the whole application
    # (login, if one is installed), before anything else - not even the strip's queries - runs.
    for gate in modules.loaded("request_gates"):
        gate(app, deps, settings)

    @app.exception_handler(StarletteHTTPException)
    async def refusal_page(request: Request, exc: StarletteHTTPException):
        """A refusal a person reads in a browser, and the same refusal as JSON.

        Without this every `HTTPException` reached the browser as a bare
        `{"detail": "..."}` - the reason was there, but on a blank page with
        no way back and no header saying where one was.  Only a request that
        asks for HTML gets the page: a browser does, while the JSON API, the
        status poller and the test client (`Accept: */*`) keep the body they
        have always had, so nothing that reads `detail` has to change.
        """
        wants_page = ("text/html" in request.headers.get("accept", "")
                      and not request.url.path.startswith(NO_STATUS))
        if not wants_page:
            return await http_exception_handler(request, exc)
        # The framework's own refusals carry its English phrase ("Not Found");
        # the page is Polish, and every refusal of ours already says why.
        detail = _GENERIC_REFUSALS.get(exc.detail, exc.detail)
        return templates.TemplateResponse(
            request, "blad.html",
            {"code": exc.status_code, "detail": detail},
            status_code=exc.status_code, headers=getattr(exc, "headers", None))

    # The stylesheet of every page: one file the browser keeps between pages,
    # named by a hash of its content so that a new program is never read with
    # an old sheet (an export carries the same text inline, see `base.html`).
    stylesheet = TEMPLATES / "_base.css"
    css_version = hashlib.sha1(stylesheet.read_bytes()).hexdigest()[:10]
    templates.env.globals["base_css_version"] = lambda: css_version
    templates.env.globals["module_licence_entries"] = modules.licence_entries

    @app.get("/static/base.css", include_in_schema=False)
    def base_css():
        return FileResponse(stylesheet, media_type="text/css",
                            headers={"Cache-Control": "public, max-age=31536000, immutable"})

    # The script that typesets formulas, and KaTeX it draws them with, both
    # served from the program itself: the program runs on networks that cannot
    # reach a CDN.  Named by a hash of the script for the same reason as the
    # stylesheet.  KaTeX is a vendored copy (see its LICENSE beside it).
    static = Path(__file__).parent / "static"
    formulas_js = static / "formulas.js"
    formulas_version = hashlib.sha1(formulas_js.read_bytes()).hexdigest()[:10]
    templates.env.globals["formulas_js_version"] = lambda: formulas_version
    templates.env.globals["katex_available"] = (static / "katex" / "katex.min.js").is_file()

    @app.get("/static/formulas.js", include_in_schema=False)
    def formulas_script():
        return FileResponse(formulas_js, media_type="text/javascript",
                            headers={"Cache-Control": "public, max-age=31536000, immutable"})

    if (static / "katex").is_dir():
        app.mount("/static/katex", StaticFiles(directory=static / "katex"), name="katex")

    for owner, module in mounted():
        # A module's pages are mounted whatever its state and admitted by its
        # gate, so switching it on or off needs no restart (`web/gate.py`).
        app.include_router(module.router(deps), dependencies=(
            [Depends(module_gate(owner))] if owner is not None else []))

    # What each module starts with the server - the tekst ujednolicony's
    # schedule of looking at the source, for one - and stops with it.  Told
    # whether this is a server at all: an app built inside a running process
    # (`interrupt_stale=False`, a module's exporter) must not start
    # threads of its own.
    for start in modules.loaded("on_startup"):
        start(app, settings, interrupt_stale=interrupt_stale)
    # The one thread that starts what is due by itself: the modules' automatic
    # plans and the repetitions a person asked for (`plans/`).
    from ..plans import scheduler as plan_scheduler

    plan_scheduler.start_with_app(app, settings, interrupt_stale=interrupt_stale)

    # Last, so that it is the outermost middleware and also sees the redirects
    # the others return (`web/root_path.py`).
    root_path.install(app)

    return app


def run_server(settings: Settings, host: str = "127.0.0.1", port: int = 8000) -> None:
    import uvicorn

    # Said before the server starts rather than by every page after it: a missing
    # address, a stopped PostgreSQL or a database one migration behind would
    # otherwise be an unreadable 500 on each request.
    from ..db.engine import DatabaseUnavailable, check_database_ready

    try:
        check_database_ready(settings.database_url)
    except DatabaseUnavailable as exc:
        raise SystemExit(str(exc)) from exc
    # `proxy_headers=False`: by default uvicorn trusts `X-Forwarded-For` from
    # loopback and puts its value in `request.client.host`, so a local process (or
    # an `ssh -L` tunnel) could send "testclient" and be taken, by `require_login`,
    # for the exporter's in-process client.  The program sits behind no proxy,
    # so the address of the socket is the only address there is.
    uvicorn.run(create_app(settings, host=host, resume_jobs=True), host=host, port=port,
                proxy_headers=False)
