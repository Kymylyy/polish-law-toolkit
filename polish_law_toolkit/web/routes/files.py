"""Bytes rather than a page: the source PDF, and the act as a static export.

One of the routers `create_app` mounts; `web/deps.py` says why they are
built by a factory rather than declared at module level.
"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response

from ...eli_client import EliClient, TextRendition, cached_under
from ...ids import parse_act_id
from ...visual.act import archived_pdf
from ... import jobs, modules
from ..deps import Deps
from ..navigation import act_or_404, nav, viewing
from ..rendering import eksport

#: The roles of a stored line worth saying beside it on the page view: the ones
#: that say the import did not file the line as text of a provision.
ROLES_SHOWN = {"orphan": "bez jednostki", "skipped": "pominięty",
               "running_head": "nagłówek strony"}

logger = logging.getLogger(__name__)


def saved_pdf(db, settings, act, text) -> bytes | None:
    """A version's own PDF as this machine holds it, or `None`; never a download.

    The archive a module keeps (`Module.stored_pdf` - the tekst ujednolicony
    PDFs) is asked first, for every text: the cache is keyed by file name and
    the Kancelaria republishes under one name, so for an older publication it
    holds a later file than the one that was read.  Module-level so that a page
    which only wants the pages' sizes - the crops on `/wizualna` - can ask too.
    """
    if not text["file_name"]:
        return None
    kept = archived_pdf(db, act, text)
    if kept is not None:
        return kept
    held = EliClient(settings).cached(
        cached_under(text, parse_act_id(act["eli"])),
        TextRendition(text["text_type"], text["file_name"], text["source_url"]))
    return held[0] if held is not None else None


def router(deps: Deps) -> APIRouter:
    settings = deps.settings
    get_db = deps.get_db
    templates = deps.templates
    router = APIRouter()

    def cached_pdf(act, text) -> bytes:
        """The saved copy of a version's PDF, never a download.

        The page view is opened by following a link from a finding; fetching a
        multi-megabyte file from the Kancelaria because somebody clicked it
        would make a read-only page do network I/O, so a file the cache no
        longer holds is a 404 that says so.
        """
        if not text["file_name"]:
            raise HTTPException(404, "Ta wersja nie ma własnego pliku PDF.")
        with get_db() as db:
            held = saved_pdf(db, settings, act, text)
        if held is None:
            raise HTTPException(
                404, f"Pliku {text['file_name']} nie ma w pamięci podręcznej - "
                "pobierz go jeszcze raz.")
        return held

    @router.get("/act/{publisher}/{year}/{position}/strona/{page_no}/obraz.png")
    def page_image(publisher: str, year: int, position: int, page_no: int,
                   na: str | None = None, wydanie: str | None = None):
        """One page of the saved PDF as a picture (BETA, see `polish_law_toolkit.visual`)."""
        from ...visual.render import render_png

        with get_db() as db:
            view = viewing(db, publisher, year, position, na, wydanie)
            payload = cached_pdf(view.act, view.text)
        try:
            png = render_png(payload, page_no)
        except LookupError as exc:
            raise HTTPException(404, f"Plik nie ma strony {page_no}.") from exc
        return Response(content=png, media_type="image/png", headers={
            "Cache-Control": "private, max-age=3600"})

    @router.get("/act/{publisher}/{year}/{position}/strona/{page_no}/obraz.jpg")
    def page_jpeg(publisher: str, year: int, position: int, page_no: int,
                  ramka: str | None = None, wycinek: int = 0,
                  na: str | None = None, wydanie: str | None = None):
        """A page, or a strip of it, as a JPEG with a frame around one line.

        `ramka=x0,y0,x1,y1` is the line's box as the database holds it; with
        `wycinek=1` only the few lines around it are returned.  The frame is
        drawn into the picture, so the file can be saved or exported and still
        say where to look.
        """
        from ...visual.render import render_jpeg

        box = None
        if ramka:
            try:
                box = tuple(float(part) for part in ramka.split(","))
            except ValueError:
                box = None
            if box is None or len(box) != 4:
                raise HTTPException(400, "Ramka to cztery liczby: x0,y0,x1,y1.")
        with get_db() as db:
            view = viewing(db, publisher, year, position, na, wydanie)
            payload = cached_pdf(view.act, view.text)
        try:
            jpeg = render_jpeg(payload, page_no, box, crop=bool(wycinek and box))
        except LookupError as exc:
            raise HTTPException(404, f"Plik nie ma strony {page_no}.") from exc
        return Response(content=jpeg, media_type="image/jpeg", headers={
            "Cache-Control": "private, max-age=3600"})

    @router.get("/act/{publisher}/{year}/{position}/strona/{page_no}",
                response_class=HTMLResponse)
    def page_view(request: Request, publisher: str, year: int, position: int,
                  page_no: int, na: str | None = None, wydanie: str | None = None):
        """What the visual check saw on one page: the picture, where ink is
        unread, what OCR found that the text lacks, and the text read from it.

        BETA - every part of it says so, because it is a second reader's
        opinion about a page rather than a finding about the act.
        """
        from ...diffing import INDEPENDENT_KINDS, KIND_LABELS as DIFF_KIND_LABELS
        from ...visual.check import (COMPARED_WITH, KIND_LABELS, LEVEL_HELP, LEVEL_LABELS,
                                     split_stored, voted_pages)
        from ...visual.render import page_size

        with get_db() as db:
            view = viewing(db, publisher, year, position, na, wydanie)
            act, text = view.act, view.text
            payload = cached_pdf(act, text)
            try:
                width, height = page_size(payload, page_no)
            except LookupError as exc:
                raise HTTPException(404, f"Plik nie ma strony {page_no}.") from exc
            stored = {p["page"]: p for p in voted_pages(db, text["id"])}
            lines = [row for row in db.get_source_lines(text["id"])
                     if row["page"] == page_no]
            pages = sorted(stored)
            units = {row["id"]: row for row in db.conn.execute(
                "SELECT id, citation, path FROM units WHERE text_id = %s", (text["id"],))
                if row["citation"]}
            visual = stored.get(page_no)
            # Each finding with its two sides apart - what the database holds
            # and the stored line - and the provision it is about, linked.
            from ...corrections import OUTSIDE_THE_TEXT
            from .corrections import ROLE_LABELS

            by_ordinal = {row["ordinal"]: row for row in lines}

            def where(f) -> str:
                """What became of the finding's line - said beside it, as on `/wizualna`."""
                line = by_ordinal.get(f.get("ordinal"))
                if line is None:
                    return "poza zapisanymi wierszami"
                if line["role"] in OUTSIDE_THE_TEXT:
                    return "wiersz pominięty przy imporcie: " + ROLE_LABELS.get(line["role"], line["role"])
                return "wiersz w przepisie" if line["unit_id"] else "wiersz nie trafił do żadnego przepisu"

            findings = [{**f, "stored_value": split_stored(f)[0], "stored_line": split_stored(f)[1],
                         "citation": units[f["unit_id"]]["citation"] if f["unit_id"] in units else None,
                         "path": units[f["unit_id"]]["path"] if f["unit_id"] in units else None,
                         "where": where(f)}
                        for f in (visual["findings"] if visual else None) or []]
            return templates.TemplateResponse(
                request, "strona.html",
                {
                    "act": act, "text": text, "view": view,
                    # The visual check's page: its tab is the one marked.
                    "nav": nav(db, view, "/wizualna", export_mode=eksport(request)),
                    "page_no": page_no, "width": width, "height": height,
                    "visual": visual, "findings": findings, "lines": lines,
                    # Everything the second reader (PDFium) found on this page, whole
                    # (K15.5): a scan read badly gives a page of them, and the page is
                    # the unit a person looks at.
                    "second_reader": [d for d in db.diffs_on_pages(text["id"], tuple(sorted(INDEPENDENT_KINDS)))
                                      if d["page"] == page_no],
                    "level_labels": LEVEL_LABELS, "kind_labels": KIND_LABELS,
                    "level_help": LEVEL_HELP, "compared_with": COMPARED_WITH,
                    "diff_kind_labels": DIFF_KIND_LABELS,
                    "roles_shown": ROLES_SHOWN,
                    "previous_page": page_no - 1 if page_no > 1 else None,
                    "next_page": next((n for n in pages if n > page_no), None),
                    "page_count": text["page_count"],
                })

    @router.get("/act/{publisher}/{year}/{position}/pdf")
    def source_pdf(request: Request, publisher: str, year: int, position: int,
                   na: str | None = None, wydanie: str | None = None):
        """The original PDF a version of this act was imported from.

        Our saved copy, not a fresh download: its sha256 is recorded, so this is
        provably the file that was parsed.  Re-fetching from the Sejm would give
        whatever is published today, which is not the same guarantee.  Each
        version has its own file, so the date - or `wydanie`, for a rendition
        that has no date - selects which one.
        """
        with get_db() as db:
            view = viewing(db, publisher, year, position, na, wydanie)
            act, text = view.act, view.text
            if not text["file_name"]:
                raise HTTPException(404, "Ta wersja nie ma pliku PDF.")
            etag = f'"{text["sha256"]}"'
            # The file is immutable, so a browser that already has it should be
            # told to keep it rather than sent 3 MB again.
            if request.headers.get("if-none-match") == etag:
                return Response(status_code=304, headers={"ETag": etag})
            rendition = TextRendition(
                text["text_type"], text["file_name"], text["source_url"])
            try:
                payload = archived_pdf(db, act, text)
                if payload is None:
                    payload, _path = EliClient(settings).download(
                        parse_act_id(act["eli"]), rendition)
            except Exception as exc:
                # The exception goes to the log, not the page: its text is an
                # English traceback line nobody reading the act can act on.
                logger.warning("PDF %s unavailable: %s", text["file_name"], exc)
                raise HTTPException(
                    503,
                    f"Nie udało się otworzyć pliku {text['file_name']}. Spróbuj "
                    "ponownie później albo pobierz go jeszcze raz.",
                ) from exc
            return Response(
                content=payload,
                media_type="application/pdf",
                headers={
                    "Content-Disposition": f'inline; filename="{text["file_name"]}"',
                    # The file never changes, so let the browser keep it rather
                    # than re-fetch 2-3 MB for every difference opened.
                    "ETag": etag,
                    "Cache-Control": "private, max-age=86400",
                },
            )


    @router.get("/act/{publisher}/{year}/{position}/export.zip")
    def export_zip(publisher: str, year: int, position: int, na: str | None = None,
                   wydanie: str | None = None, plik: int | None = None):
        """Start a zip of this act's Tekst and Kontrola pages, or hand one over.

        Without `plik` this claims a run and goes to its page, where the
        progress is: the pages are many (the Kontrola's summary leads to every
        view it links to, each with the pictures of the PDF) and rendering them
        inside the request left the reader looking at a spinner for minutes.  A
        second click while the first is running finds the first.  With `plik`
        it serves the archive that run left on disk.  The link stays one
        address so the pages that offer it (and the area that shares this
        handler) did not have to learn a second one.

        `na` exports the version that was being viewed, not whichever is
        current - each version has its own PDF and its own differences - and
        `wydanie` exports a rendition no date reaches, which is what
        `?wydanie=ujednolicony` is for: the act's own current text.
        """
        from ...jobs.acts.export import export_name, export_target

        reference = f"{publisher}/{year}/{position}"
        with get_db() as db:
            act_or_404(db, publisher, year, position)
            if plik is None:
                claim = db.claim_run(
                    reference, None, None, kind="update", job="eksport_aktu",
                    target=export_target(reference, na, wydanie))
        if plik is not None:
            archive = Path(f"{settings.exports_dir / export_name(reference, plik)}.zip")
            if not archive.is_file():
                raise HTTPException(
                    404, "Tego archiwum nie ma na dysku — albo jeszcze się składa, "
                         "albo ktoś je usunął. Zamów je jeszcze raz.")
            return FileResponse(archive, media_type="application/zip",
                                filename=archive.name)
        if not claim.started:
            return RedirectResponse(f"/importy/{claim.run_id}?juz_trwa=1", status_code=303)
        jobs.start_export_job(settings, claim.run_id, reference, na=na,
                              wydanie=wydanie, variant="eksport tekstu do pliku ZIP")
        return RedirectResponse(f"/importy/{claim.run_id}", status_code=303)

    return router
