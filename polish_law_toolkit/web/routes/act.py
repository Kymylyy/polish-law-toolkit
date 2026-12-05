"""Reading the act: its text, its metadata, one provision.

One of the routers `create_app` mounts; `web/deps.py` says why they are
built by a factory rather than declared at module level.
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ...diffing import KIND_LABELS
from ...evidence import checks_with_items
from ...margin import inline_wordings, notes_by_citation, wording_states
from ...parsing.markers import SYSTEMATISATION
from ..cards import rendition_rows
from ..cards.stan import visual_panel
from ..deps import Deps
from ..navigation import act_views, nav, review_counts, text_extras, unit_marks, viewing
from ..rendering import nest
from .review import _tabs


def router(deps: Deps) -> APIRouter:
    templates = deps.templates
    get_db = deps.get_db
    router = APIRouter()

    @router.get("/act/{publisher}/{year}/{position}", response_class=HTMLResponse)
    def text_view(request: Request, publisher: str, year: int, position: int,
                  na: str | None = None, export: bool = False,
                  wydanie: str | None = None, pokaz: str | None = None):
        """The act itself, whole, on one page - as it stood on a given date.

        With no date it opens at the tekst ujednolicony, which is what "as it
        stands" means; `wydanie=ujednolicony` asks for that text explicitly even
        while a date is being carried between pages.
        """
        with get_db() as db:
            view = viewing(db, publisher, year, position, na, wydanie)
            act, text = view.act, view.text
            rows = db.get_units(text["id"])
            roots = nest(rows)
            # A wording not yet in force (or already replaced) stays out of the
            # reading text unless asked for: an export always carries it, marked,
            # because a file read offline cannot be asked.
            today = (view.at or date.today().isoformat())
            notes = db.get_margin_notes(text["id"])
            wording = wording_states(rows, notes, today)
            inline, carriers = inline_wordings(rows, notes, today)
            # The note beside a provision (keyed by the citation it names, because both
            # wordings share it), so a wording that is shown says why it is not simply
            # the law: which change, from when, by which act.  A note naming several
            # provisions speaks for each, and the points under a rewritten paragraph
            # take the note of the paragraph.
            unit_notes = notes_by_citation(rows, notes)
            # The reader's last choice is remembered in a cookie of their own and
            # changes nothing in the database (N6): `?pokaz=zmiany` turns pending
            # changes on, `?pokaz=ukryj` off, and with neither the last choice stands.
            remembered = request.cookies.get("sejm_pokaz")
            choice = pokaz if pokaz in ("zmiany", "ukryj") else remembered
            response = templates.TemplateResponse(
                request, "text.html",
                {
                    # The cards of /roznice, counted by the page's own rule, so
                    # the line that links there cannot say other numbers.
                    "workload": _tabs(db.diff_verdicts(text["id"]), None)["karty"],
                    "wording": wording, "unit_notes": unit_notes,
                    "inline": inline, "carriers": carriers,
                    "pending_count": sum(1 for v in wording.values() if v in ("oczekuje", "wygasle")),
                    "show_pending": export or choice == "zmiany",
                    "act": act, "text": text, "view": view,
                    "nav": nav(db, view, export_mode=export),
                    "export_mode": export,
                    # Unapproved differences mark their provision in the text.
                    "attention": db.units_needing_attention(text["id"]),
                    # And whatever a module marks.  The version stays readable
                    # either way - what review changes is the marking, not the
                    # availability.
                    "marks": unit_marks(db, text["id"]),
                    "outline": nest([r for r in rows if r["unit_type"] in SYSTEMATISATION]),
                    # Annexes are bulky verbatim tables, so they hang off the end
                    # behind a disclosure rather than padding out the reading text.
                    "body": [n for n in roots if n["unit_type"] != "annex"],
                    "annexes": [n for n in roots if n["unit_type"] == "annex"],
                    "unit_total": len(rows),
                    "wizualna": visual_panel(db, act["id"]),
                },
            )
            if pokaz in ("zmiany", "ukryj"):
                response.set_cookie("sejm_pokaz", pokaz, max_age=60 * 60 * 24 * 365, samesite="lax")
            return response


    @router.get("/act/{publisher}/{year}/{position}/metadane", response_class=HTMLResponse)
    def act_view(request: Request, publisher: str, year: int, position: int,
                 na: str | None = None, wydanie: str | None = None):
        """Everything about the act other than its text and its materials:
        every stored rendition, its own kontrola, footnotes, margin notes and
        references.

        Resolved through `viewing` like every other act page, so metadane
        describes the version you are reading rather than always the current
        one, and so the date - or the rendition - survives a trip through this
        page.  `wydanie` matters here more than anywhere: this is the page that
        lists every stored rendition, so it is the page a reader picks one
        from.
        """
        with get_db() as db:
            view = viewing(db, publisher, year, position, na, wydanie)
            act, text = view.act, view.text
            rows = db.get_units(text["id"])
            outline = [r for r in rows if r["unit_type"] in SYSTEMATISATION]
            articles = [
                r for r in rows
                if r["unit_type"] == "article"
                or (r["unit_type"] == "paragraph" and r["parent_id"] is None)
            ]
            # Which stored text each row is, where it sits, and what its own
            # kontrola found - the panel above the table is about one of them,
            # and until this the table could not say which.
            texts, derived_total = rendition_rows(db, act["id"], text["id"])
            return templates.TemplateResponse(
                request, "metadane.html",
                {
                    "act": act, "text": text, "view": view,
                    "nav": nav(db, view, "/metadane"),
                    "texts": texts, "derived_total": derived_total,
                    "outline": nest(outline), "articles": articles,
                    "checks": checks_with_items(db, act["id"], text["id"]),
                    # What the kontrola panel's verdict is a verdict about.
                    # `None` for a text read from a file, whose two sides are
                    # columns on the text row - see `_zestawienie.html`.
                    **text_extras(db, text, view),
                    "diff_summary": db.diff_summary(text["id"]),
                    # The Polish names of the difference kinds `diff_summary`
                    # counts - without them the panel printed the codes
                    # themselves ("3× unexplained"), where `/kontrola` beside
                    # it says "niewyjaśniona".
                    "kind_labels": KIND_LABELS,
                    "footnotes": db.get_footnotes(text["id"]),
                    "notes": db.get_margin_notes(text["id"]),
                    "references": db.get_references(act["id"]),
                    "unit_total": len(rows),
                },
            )


    @router.get("/act/{publisher}/{year}/{position}/akt")
    def act_view_moved(request: Request, publisher: str, year: int, position: int):
        """`/akt` renamed `/metadane` - Materiały moved off this page onto
        `/stan`, where the fetch button for each artefact sits beside the
        sentence saying what is held of it."""
        query = f"?{request.url.query}" if request.url.query else ""
        return RedirectResponse(
            f"/act/{publisher}/{year}/{position}/metadane{query}", status_code=308,
        )


    @router.get("/act/{publisher}/{year}/{position}/przeglad", response_class=HTMLResponse)
    def review_hub_view(request: Request, publisher: str, year: int, position: int,
                        na: str | None = None):
        """One rozdroże onto the review queues.

        Each queue asks an unrelated question about different material - is
        an import faithful to its PDF, is a correction still applied - and
        used to sit as a tab among many that looked like equivalent
        destinations.  Here they are cards, each naming its own question and
        its own outstanding count; the modules add theirs (`ActViews.review`).
        """
        with get_db() as db:
            view = viewing(db, publisher, year, position, na)
            act_id, text_id = view.act["id"], view.text["id"]
            counts = review_counts(db, act_id, text_id)
            # What each module's own cards need (`ActViews.review`); the
            # template shows a module's cards only where `nav.offers` its
            # queue.
            extra: dict = {}
            for views in act_views():
                if views.review is not None:
                    extra.update(views.review(db, act_id, text_id))
            return templates.TemplateResponse(
                request, "przeglad.html",
                {
                    **extra,
                    "act": view.act, "view": view,
                    "nav": nav(db, view, "/przeglad"),
                    "counts": counts,
                    "diffs_total": sum(row["total"] or 0 for row in db.diff_summary(text_id)),
                    # Where the work is, text by text: whether this one was
                    # ever checked, and what waits in each.
                    "versions": db.review_by_version(act_id),
                },
            )


    @router.get("/act/{publisher}/{year}/{position}/unit/{path:path}", response_class=HTMLResponse)
    def unit_view(request: Request, publisher: str, year: int, position: int, path: str,
                  na: str | None = None, wydanie: str | None = None):
        with get_db() as db:
            view = viewing(db, publisher, year, position, na, wydanie)
            act, text = view.act, view.text
            unit = db.get_unit_by_path(text["id"], path)
            if unit is None:
                raise HTTPException(404, "W tym akcie nie ma takiego przepisu — mógł zostać uchylony albo "
                                    "przenumerowany. Wróć do tekstu aktu i wybierz go ze spisu treści.")
            subtree = db.get_subtree(unit["id"])
            siblings = db.siblings_of(text["id"], unit["unit_type"])
            index = next((i for i, s in enumerate(siblings) if s["id"] == unit["id"]), None)
            return templates.TemplateResponse(
                request, "unit.html",
                {
                    "act": act, "text": text, "view": view,
                    "nav": nav(db, view),
                    "tree": nest(subtree), "unit": unit,
                    "ancestors": db.get_ancestors(unit["id"]),
                    "prev": siblings[index - 1] if index else None,
                    "next": siblings[index + 1] if index is not None and index + 1 < len(siblings) else None,
                    "footnotes": {f["number"]: f["text"] for f in db.get_footnotes(text["id"])},
                    # The marks the whole-act view carries - dropped here
                    # before, so entering a single provision lost every one
                    # the reading view had shown for it.
                    "attention": db.units_needing_attention(text["id"]),
                    "marks": unit_marks(db, text["id"]),
                },
            )

    return router
