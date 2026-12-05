"""What this act is made of, and every action that changes it.

Both halves used to live somewhere else, and neither somewhere a reader would
look.  The cards - one button for each artefact - hung on the page of the act's
versions, between the heading and the chronology, which made that page a
chronicle and a control panel at once and buried "pobierz wszystko" in a grey
footer.
The provenance table - the only control in the application that re-parses
anything - sat folded shut on `/kontrola`, where everything else records a
human verdict rather than starting a job.

So: the page of versions says what an act consists of over time, and this page says
what we hold of it and what to do about it.  The order the sections come in
is the distinction nothing on the old pages made - **fetching reaches the
network; processing recomputes what is already on disk** - because a person
who wants the text read again should not have to learn which of those two a
button belongs to by pressing it.

Not `act.py` (that router is about reading one text at one date) and not the
page of versions (adding to it the page we are taking out of it would defeat
the point): a small act-wide page in a module of its own concern.

Note that `GET /stan` also exists, globally - `routes/zadania.py` serves the
status strip's polling fragment under that name.  Different path, no
shadowing, and `tests/test_surface.py` says so.

One of the routers `create_app` mounts; `web/deps.py` says why they are built
by a factory rather than declared at module level.
"""

from __future__ import annotations

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ... import jobs
from ...visual.act import page_range
from ..cards import state_panel
from ..cards.stan import visual_panel
from ..deps import Deps
from ..navigation import nav, viewing
from ..rendering import eksport
from ..status import describe_run


def router(deps: Deps) -> APIRouter:
    router = APIRouter()
    templates, get_db = deps.templates, deps.get_db

    @router.get("/act/{publisher}/{year}/{position}/stan",
                response_class=HTMLResponse)
    def state_view(request: Request, publisher: str, year: int, position: int,
                   na: str | None = None):
        """Everything this act is assembled from, and the button per gap.

        `na` is carried so the act bar keeps the date a reader arrived with;
        `wydanie` deliberately is not, and `/stan` is deliberately absent from
        `navigation.TEXT_VIEWS`.  This page is about the act's materials, not
        about one rendition of it, so a rendition selector here would select
        nothing and say otherwise.
        """
        with get_db() as db:
            view = viewing(db, publisher, year, position, na=na)
            page_nav = nav(db, view, "/stan")
            return templates.TemplateResponse(
                request, "stan.html",
                {
                    "act": view.act, "view": view, "nav": page_nav,
                    **state_panel(db, view, page_nav),
                    # What was last run here and how it ended.  Today a click
                    # lands on `/importy/{id}` and coming back the page is
                    # silent about it, so "did my click do anything" has no
                    # answer on the page that offered the button.
                    "ostatnie_zadania": [
                        describe_run(r)
                        for r in db.runs_for_act(view.act["id"], limit=8)],
                },
            )

    @router.get("/act/{publisher}/{year}/{position}/wizualna",
                response_class=HTMLResponse)
    def visual_view(request: Request, publisher: str, year: int, position: int,
                    na: str | None = None, wydanie: str | None = None,
                    poziom: str = "przejrzenia", strona: int = 1, na_stronie: int = 25):
        """The OCR tab (the visual check) of this act: what exists and by which script,
        and what it found on the version being read.

        A tab of its own, because the section on `/stan` was one of six and a
        reader looking for the check did not look there.  The same panel
        (`_wizualna_panel.html`) and the same `POST` below.

        The findings are cards, like the differences on `/roznice`: the page
        cropped around the finding, the block of text the OCR read there with
        the fragment marked, and the evidence from the database - the file's
        lines around it, each with the provision it reached, and that
        provision as it now stands.  A table of "„3” (92%)" against "13 — 13)
        ubezpieczycielu…" could not answer the one question a person has: who
        is wrong, the OCR or the import.
        """
        from ...visual.check import (COMPARED_WITH, FINDING_FILTERS, KIND_LABELS, LEVEL_HELP,
                                     LEVEL_LABELS, ocr_explained, ocr_explained_fingerprint,
                                     review_pages, visual_findings)
        from ...visual.render import page_sizes
        from ..paging import Page
        from ..rendering import visual_cards
        from .corrections import ROLE_LABELS
        from .files import saved_pdf
        from .review import _ocr_explained_view

        poziom = poziom if poziom in FINDING_FILTERS else "przejrzenia"
        with get_db() as db:
            view = viewing(db, publisher, year, position, na, wydanie)
            text = view.text
            found = visual_findings(db, text["id"])
            counts = {key: sum(1 for f in found or [] if f["level"] in levels)
                      for key, (_label, levels) in FINDING_FILTERS.items()}
            chosen = sorted((f for f in found or [] if f["level"] in FINDING_FILTERS[poziom][1]),
                            key=lambda f: (f["page"], f["level"] != "tusz"))
            page = Page(total=len(chosen), number=strona, size=na_stronie)
            cards = visual_cards(db, text["id"], chosen[page.offset:page.offset + page.size],
                                 ROLE_LABELS)
            # The pages' sizes, for the crop of each card.  Without the file on
            # this machine the cards are drawn without the picture rather than
            # the tab refusing to open.
            sizes = {}
            if cards:
                try:
                    pdf = saved_pdf(db, deps.settings, view.act, text)
                    if pdf is not None:
                        sizes = page_sizes(pdf, {c["f"]["page"] for c in cards})
                except Exception:  # noqa: BLE001 - a crop is a convenience
                    sizes = {}
            # What the program explained on the OCR's word alone, with the
            # person's approval of exactly that list: it lives here, not on the
            # differences, because it is not a difference of the import.
            explained = ocr_explained(db, text["id"])
            fingerprint = ocr_explained_fingerprint(explained) if explained else None
            return templates.TemplateResponse(
                request, "wizualna.html",
                {"act": view.act, "view": view, "text": text,
                 "nav": nav(db, view, "/wizualna", export_mode=eksport(request)),
                 "wizualna": visual_panel(db, view.act["id"]),
                 # The state in one line - pages seen, the queue, the version.
                 "wyniki": review_pages(db, text["id"]),
                 "ocr_wyjasnione": _ocr_explained_view(db, view.act["id"], explained, fingerprint),
                 "cards": cards, "sizes": sizes, "page": page,
                 "poziom": poziom, "filters": FINDING_FILTERS, "filter_counts": counts,
                 "level_labels": LEVEL_LABELS, "level_help": LEVEL_HELP,
                 "kind_labels": KIND_LABELS, "role_labels": ROLE_LABELS,
                 "compared_with": COMPARED_WITH})

    @router.post("/act/{publisher}/{year}/{position}/wizualna")
    def generate_visual(publisher: str, year: int, position: int,
                        ocr: str = Form("1"), strony: str = Form(""),
                        tekst: str = Form(""), zalegle: str = Form("")):
        """Start the visual check (BETA) of this act's stored PDFs.

        The button `polish_law_toolkit wizualna` never had: the command's only other
        entry points are the import and a reprocess, and both leave the reading
        of the pages to a job - so the panel is the way to ask for it by hand.

        `ocr` is "1" or "0" - layer 1 alone is seconds, OCR about 1.5 s a page.
        `zalegle` ("1") reads only the pages an import left waiting - the
        button that finishes the queue after a restart took its run with it.
        `strony` is `--strony`'s syntax and is checked here, before a run is
        claimed: a typo must come back as a refusal, not as a finished job
        that quietly did all the pages.  Claimed under the act's own target, so
        it queues behind an import of the same act instead of racing it.
        """
        try:
            page_range(strony)
            only = int(tekst) if tekst.strip() else None
        except ValueError:
            raise HTTPException(
                400, "Zakres stron: podaj numer, zakres (2-5) albo listę (2-5,9).")
        reference = f"{publisher.upper()}/{year}/{position}"
        with get_db() as db:
            act = db.get_act(reference)
            if act is None:
                raise HTTPException(404, "Tego aktu nie ma jeszcze w programie.")
            if only is not None and not any(
                    t["id"] == only for t in db.get_texts(act["id"])):
                raise HTTPException(404, "Tej wersji aktu nie ma w programie.")
            claim = db.claim_run(reference, act["eli"], None, kind="update",
                                 act_id=act["id"], job="wizualna",
                                 target=jobs.target_of(reference))
        if not claim.started:
            return deps.already_running(claim)
        jobs.start_visual_job(deps.settings, claim.run_id, reference,
                              ocr=ocr != "0", pages=strony.strip(), text_id=only,
                              pending=zalegle == "1",
                              variant="OCR stron z kolejki" if zalegle == "1"
                              else "kontrola wizualna")
        return RedirectResponse(f"/importy/{claim.run_id}", status_code=303)

    return router
