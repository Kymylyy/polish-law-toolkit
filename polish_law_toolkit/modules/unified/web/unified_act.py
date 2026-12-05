"""One act's tekst ujednolicony, as a place of its own.

Under `/ujednolicone/{publisher}/{year}/{position}`.  Most of what is here is
not written here: the reading view, one provision, the kontrola with its
pominięte / cytaty / poprawki, the PDF and its pages are the core's own handlers, registered a second time under this prefix (`_shared`).  They are
the same functions on purpose - two copies of the kontrola page would drift
within a month - and they answer for this area because the router puts the
request in it (`unified_view.unified_area`), which `navigation.viewing` and
`navigation.nav` consult.  Nothing about a handler's own code or signature
differs between the two addresses.

What *is* written here is what has no counterpart there: the list of
publications (`/wersje`), the freshness page (`/zrodlo`), the export page and
the buttons that ask the source.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Callable

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from polish_law_toolkit.modules.unified import changes, jobs as unified_jobs
from polish_law_toolkit.modules.unified.schedule import schedule_state
from polish_law_toolkit.kinds import UNIFIED_ARCHIVE_KIND
from polish_law_toolkit.web.deps import Deps
from polish_law_toolkit.web.navigation import nav, viewing
from polish_law_toolkit.modules.unified.web.cards import _unified_state
from polish_law_toolkit.modules.unified.web.ujednolicone import enrich_rows
from polish_law_toolkit.modules.unified.web.view import asked_of_a_person, unified_area
from polish_law_toolkit import modules
from polish_law_toolkit.web.routes import act, corrections, files, imports, review, stan

ACT = "/act/{publisher}/{year}/{position}"
OWN = "/ujednolicone/{publisher}/{year}/{position}"

#: What of the act's pages is also a page about the text being read, as path
#: prefixes after the act's own address.  Everything not named stays where it
#: is - `/stan`, `/przeglad`, `/metadane` and the pages of the other modules -
#: and is simply not registered here, so there is no address in this area that leads there.
SHARED = ("/unit/", "/kontrola", "/roznice", "/pominiete", "/cytaty", "/poprawk", "/wizualna",
          "/strona/", "/pdf", "/export.zip", "/metadane", "/aktualizuj")

#: The act's pages that have no copy here, and the page of this area that
#: answers the same question, for `act_fallback`.
ELSEWHERE = {"/stan": "/zrodlo", "/przeglad": "/kontrola", "/akt": "/metadane"}

_ACT_PATH = re.compile(r"^/act/([^/]+)/(\d+)/(\d+)(/.*)?$")


def act_fallback(path: str) -> str | None:
    """The page of this area for one of the act's own pages (`Module.act_fallback`).

    Asked only where no module owns the act's own area: then the act's pages
    are this area's, and a link into `/act/...` - a search result, a
    provision, an old bookmark - lands on the same view here, or on the page
    that answers its question where this area has no copy of it.
    """
    match = _ACT_PATH.match(path)
    if match is None:
        return None
    publisher, year, position, suffix = match.groups()
    base = f"/ujednolicone/{publisher}/{year}/{position}"
    suffix = suffix or ""
    if suffix == "" or suffix.startswith(SHARED):
        return base + suffix
    return base + ELSEWHERE.get(suffix.rstrip("/"), "")

#: The core's routers with pages about one text.
_CORE = (act, review, corrections, files, imports, stan)


def _shared(deps: Deps, target: APIRouter) -> None:
    """Register the act's handlers for the text under this area's prefix.

    The core's, and any other module's that serves one of `SHARED` or names a
    path of its own to share (`Module.shared_text_paths`) - a check it offers
    a button for on these pages - taken from the registry rather than
    imported, so this module does not depend on one it only offers a button
    of.  A handler taken from another module answers whether that module is on
    by itself, by whatever it asks first.
    """
    shared = SHARED + tuple(path for _module, path in modules.contributions("shared_text_paths"))
    others = [modules.load(spec) for owner, (_order, spec) in modules.contributions("routers")
              if owner.name != "unified"]
    for module in (*_CORE, *others):
        for route in module.router(deps).routes:
            path = getattr(route, "path", "")
            if not path.startswith(ACT):
                continue
            suffix = path[len(ACT):]
            if suffix != "" and not suffix.startswith(shared):
                continue
            if suffix == "":
                continue                  # the act's own page: `read_act` in `router`, which asks first
            target.add_api_route(
                OWN + suffix, route.endpoint, methods=sorted(route.methods or ()),
                response_class=route.response_class, name="u_" + route.name,
                status_code=route.status_code)


def _plain(address: str) -> str:
    return re.sub(r"[^\w.-]+", "-", address)


def router(deps: Deps) -> APIRouter:
    settings, templates, get_db = deps.settings, deps.templates, deps.get_db
    router = APIRouter(dependencies=[Depends(unified_area)])
    _shared(deps, router)
    core_read = next(route.endpoint for route in act.router(deps).routes
                     if getattr(route, "path", "") == ACT)

    @router.get(OWN, response_class=HTMLResponse)
    def read_act(request: Request, publisher: str, year: int, position: int,
                 na: str | None = None, export: bool = False,
                 wydanie: str | None = None, pokaz: str | None = None):
        """The act's text - or, for an act the program holds no text of, its documents page.

        Such an act used to answer 404, so the one thing a reader could do with it, fetch a
        text, was reachable only from the list.  Now it opens at what it has: the metadata
        and the buttons that fetch each of its texts.
        """
        with get_db() as db:
            known = db.get_act(f"{publisher.upper()}/{year}/{position}")
            if known is not None and not db.get_texts(known["id"]):
                return RedirectResponse(
                    f"/ujednolicone/{known['publisher']}/{known['year']}/{known['position']}/dokumenty",
                    status_code=303)
        return core_read(request, publisher, year, position, na, export, wydanie, pokaz)

    @router.get(OWN + "/dokumenty", response_class=HTMLResponse)
    def documents_view(request: Request, publisher: str, year: int, position: int):
        """Every text of the act, its state, and everything that can be done with each.

        The one place for an act's actions: the list's row and its folded table are
        shortcuts to the same buttons (`_dokumenty_aktu.html`).  It works for an act with
        no text at all, which has no reading view to put them on.
        """
        with get_db() as db:
            known = db.get_act(f"{publisher.upper()}/{year}/{position}")
            if known is None:
                raise HTTPException(404, "Tego aktu nie ma jeszcze w programie. Dodaj go na stronie "
                                         "„Polskie akty prawne”, podając jego adres.")
            rows = [r for r in db.list_unified_texts(known["eli"]) if r["eli"] == known["eli"]]
            if not rows:
                raise HTTPException(404, "Tego aktu nie ma w spisie.")
            enriched, _marks, _forms = enrich_rows(db, rows)
            row = enriched[0]
            return templates.TemplateResponse(
                request, "u_dokumenty.html",
                {"r": row, "stan": _unified_state(row)})

    # ------------------------------------------------------------------ pages

    @router.get(OWN + "/wersje", response_class=HTMLResponse)
    def versions_view(request: Request, publisher: str, year: int, position: int):
        """Every PDF the source has served for this act, and when it was seen.

        The honest reading of the dates is stated on the page rather than left
        to a tooltip: a period is when the source was *seen* serving a file,
        bounded by the checks either side of it - not when the Kancelaria
        published it.
        """
        with get_db() as db:
            view = viewing(db, publisher, year, position)
            navigation = nav(db, view, "/wersje")
            u = navigation.u
            summaries = {}
            for pub in u.publications:
                if pub["text_id"] is None:
                    continue
                summaries[pub["id"]] = {
                    "units": db.count_units([pub["text_id"]]).get(pub["text_id"], 0),
                    # The number the "Kontrola" tab shows for that version.
                    "open": sum(asked_of_a_person(
                        db, view.act["id"], pub["text_id"],
                        archival=pub["ordinal"] != u.current_ordinal).values()),
                    "archived": (db.get_text(pub["text_id"])["kind"] == UNIFIED_ARCHIVE_KIND),
                }
            return templates.TemplateResponse(
                request, "u_wersje.html",
                {"act": view.act, "view": view, "text": view.text, "nav": navigation,
                 "summaries": summaries, "hours": settings.unified_check_hours,
                 "has_file": {p["id"]: bool(p["archive_path"] and Path(p["archive_path"]).is_file())
                              for p in u.publications}})

    @router.get(OWN + "/zrodlo", response_class=HTMLResponse)
    def source_view(request: Request, publisher: str, year: int, position: int):
        """How fresh what we hold is: the last look at the source, and what came of it."""
        with get_db() as db:
            view = viewing(db, publisher, year, position)
            navigation = nav(db, view, "/zrodlo")
            return templates.TemplateResponse(
                request, "u_zrodlo.html",
                {"act": view.act, "view": view, "text": view.text, "nav": navigation,
                 "checks": db.unified_checks(view.act["id"]),
                 "schedule": schedule_state(db, settings)})

    @router.get(OWN + "/zmiany", response_class=HTMLResponse)
    def changes_view(request: Request, publisher: str, year: int, position: int,
                     od: str | None = None, tylko: bool = False):
        """The act's text as tracked changes from a day: what goes, what comes, and by which act.

        The default day is the first of January of next year, which is the question
        that is asked of an act most often: what will be different from the new year.
        The text is the one the reader is on (the current tekst ujednolicony unless a
        publication was picked); the wordings and their dates are the ones the
        Kancelaria printed in it, so an act with no announced changes shows none.
        """
        try:
            day = date.fromisoformat(od) if od else date(date.today().year + 1, 1, 1)
        except ValueError:
            raise HTTPException(400, "Data ma mieć postać RRRR-MM-DD.")
        with get_db() as db:
            view = viewing(db, publisher, year, position)
            rows = db.get_units(view.text["id"])
            body = [r for r in rows if r["unit_type"] != "annex"]
            items = changes.compute(body, db.get_margin_notes(view.text["id"]), day.isoformat())
            total = changes.count(items)
            undated = changes.undated_count(items)
            sources = changes.sources_of(items)
            if tylko:
                items = changes.only_changed(items)
            return templates.TemplateResponse(
                request, "u_zmiany.html",
                {"act": view.act, "view": view, "text": view.text, "nav": nav(db, view, "/zmiany"),
                 "od": day.isoformat(), "tylko": tylko, "items": items, "total": total,
                 "undated": undated, "sources": sources})

    @router.get(OWN + "/eksport", response_class=HTMLResponse)
    def export_view(request: Request, publisher: str, year: int, position: int):
        """The version being read and its original PDF, to take away."""
        with get_db() as db:
            view = viewing(db, publisher, year, position)
            return templates.TemplateResponse(
                request, "u_eksport.html",
                {"act": view.act, "view": view, "text": view.text,
                 "nav": nav(db, view, "/eksport")})

    @router.get(OWN + "/wersje/{ordinal}/pdf")
    def archived_pdf(publisher: str, year: int, position: int, ordinal: int):
        """The very file the source served as this publication, from our archive.

        Never the download cache, which holds whichever file was fetched last.
        """
        with get_db() as db:
            act_row = db.get_act(f"{publisher.upper()}/{year}/{position}")
            publication = db.unified_publication(act_row["id"], ordinal) if act_row else None
        if publication is None or not publication["archive_path"] \
                or not Path(publication["archive_path"]).is_file():
            raise HTTPException(
                404, "Tego pliku nie ma w archiwum — ta wersja została zarejestrowana "
                     "na podstawie tekstu odczytanego, zanim archiwum istniało.")
        return Response(
            Path(publication["archive_path"]).read_bytes(), media_type="application/pdf",
            headers={"Content-Disposition":
                     f'inline; filename="{_plain(publication["file_name"] or "u.pdf")}"',
                     "ETag": f'"{publication["sha256"]}"',
                     "Cache-Control": "private, max-age=86400"})

    # ---------------------------------------------------------------- actions

    def _start(claim, starter: Callable[[int], None]):
        if not claim.started:
            return deps.already_running(claim)
        starter(claim.run_id)
        return RedirectResponse(f"/importy/{claim.run_id}", status_code=303)

    @router.post(OWN + "/sprawdz")
    def check_one(publisher: str, year: int, position: int):
        """Ask the source about this act now: fetch, compare, archive, read what is new."""
        eli = f"{publisher.upper()}/{year}/{position}"
        with get_db() as db:
            if db.get_act(eli) is None:
                raise HTTPException(404, "Tego aktu nie ma jeszcze w programie.")
            claim = unified_jobs.claim(db, [eli])
        return _start(claim, lambda run_id: unified_jobs.start_check_job(settings, run_id, [eli]))

    @router.post(OWN + "/odczytaj")
    def read_one(publisher: str, year: int, position: int):
        """Read the publications of this act that were archived and are still waiting."""
        eli = f"{publisher.upper()}/{year}/{position}"
        with get_db() as db:
            if db.get_act(eli) is None:
                raise HTTPException(404, "Tego aktu nie ma jeszcze w programie.")
            claim = unified_jobs.claim(db, [eli], reading=True)
        return _start(claim, lambda run_id: unified_jobs.start_read_job(settings, run_id, [eli]))

    return router
