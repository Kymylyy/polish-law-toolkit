"""The tekst ujednolicony over the JSON/HTML API: its publications and one as HTML.

Served under `/api/unified/...` once the API module mounts it (`service.py`), beside
the core's `/api/acts/...`.  It lives in the
unified module rather than in `web/routes/api.py` because it speaks of the
register of publications and of `unified_viewing`, both of which belong to this
module; the core does not import from it.

One of the routers `create_app` mounts; `web/deps.py` says why they are built
by a factory rather than declared at module level.
"""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, JSONResponse

from polish_law_toolkit.modules.unified.web.view import unified_viewing
from polish_law_toolkit.web.deps import Deps
from polish_law_toolkit.web.navigation import act_or_404
from polish_law_toolkit.web.rendering import nest


def router(deps: Deps) -> APIRouter:
    router = APIRouter()
    get_db = deps.get_db

    @router.get("/{publisher}/{year}/{position}", description="Publikacje tekstu ujednoliconego tego aktu, tak jak trzyma je rejestr.")
    def api_unified(publisher: str, year: int, position: int):
        """Wersje tekstu ujednoliconego tego aktu; `current` to numer, na którym akt się otwiera."""
        #
        # Why `current` exists: it is the number the act itself opens at, so a client can fetch
        # `/html?wersja=N` without guessing.  The archive's path on this machine
        # is left out on purpose: `has_file` says whether `/ujednolicone/.../pdf`
        # has anything to serve, which is all a caller outside it can use.
        with get_db() as db:
            act, current = act_or_404(db, publisher, year, position)
            unified = db.unified_text(act["id"])
            publications = db.unified_publications(act["id"])
            return JSONResponse({
                "act": dict(act),
                "current": next((int(p["ordinal"]) for p in publications
                                 if unified is not None and p["text_id"] == unified["id"]), None),
                "publications": [
                    {**{k: p[k] for k in ("ordinal", "sha256", "byte_size", "file_name",
                                          "source_url", "eli_change_date", "first_seen_at",
                                          "last_seen_at", "text_id")},
                     "read": p["text_id"] is not None,
                     "has_file": bool(p["archive_path"])}
                    for p in publications],
            })

    @router.get("/{publisher}/{year}/{position}/html", description="Tekst ujednolicony jako jeden plik HTML bez zależności; parametr wersja wybiera numer publikacji.", response_class=HTMLResponse)
    def api_unified_html(publisher: str, year: int, position: int,
                         wersja: int | None = None, download: bool = False):
        """Tekst ujednolicony jako jeden plik HTML (`wersja` — numer wersji; `download` — pobierz jako plik)."""
        #
        # The same document `plain.html` in an export holds, resolved the way the
        # `/ujednolicone` area resolves `?wersja=`: the act's current text with
        # none, otherwise that numbered publication - and a 404 that says why for
        # one that is archived but not yet read, rather than the current text
        # under another number's address.  `download` asks for an attachment.
        # Here, not at the top: `web.export` imports `create_app`, which imports
        # the routers.
        from polish_law_toolkit.web.export import render_plain_html

        with get_db() as db:
            view = unified_viewing(db, publisher, year, position, wersja)
            html = render_plain_html(view.act, nest(db.get_units(view.text["id"])),
                                     db.get_margin_notes(view.text["id"]))
        headers = {}
        if download:
            name = f"{view.act['publisher']}-{view.act['year']}-{view.act['position']}"
            headers["Content-Disposition"] = (
                f'attachment; filename="{name}{f"-w{wersja}" if wersja else ""}.html"')
        return HTMLResponse(html, headers=headers)

    return router
