"""The JSON view of the same data, for anything that is not a browser.

One of the routers `create_app` mounts; `web/deps.py` says why they are
built by a factory rather than declared at module level.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse

from ...ids import ActIdError, parse_act_id
from ..deps import Deps
from ..navigation import act_or_404
from ..rendering import snippet_html


def router(deps: Deps) -> APIRouter:
    get_db = deps.get_db
    router = APIRouter()

    @router.get("/api/kontrakt", description="Wersja umowy z programami czytającymi dane i pola, które dokłada.")
    def api_contract():
        """Wersja kontraktu z odbiorcami danych i pola, które dokłada."""
        from ...contract import describe

        return JSONResponse(describe())

    @router.get("/api/acts", description="Akty w bazie; parametr q zawęża je po tytule lub adresie.")
    def api_acts(q: str | None = None):
        """Lista aktów; `q` zawęża po tytule albo adresie."""
        with get_db() as db:
            return JSONResponse([dict(r) for r in db.list_acts(q)])


    @router.get("/api/acts/{publisher}/{year}/{position}", description="Jeden akt z jego tekstem i wszystkimi jednostkami.")
    def api_act(publisher: str, year: int, position: int):
        """Jeden akt z tekstem i wszystkimi jednostkami."""
        with get_db() as db:
            act, text = act_or_404(db, publisher, year, position)
            return JSONResponse(
                {
                    "act": dict(act),
                    "text": dict(text),
                    "units": [dict(r) for r in db.get_units(text["id"])],
                }
            )


    @router.get("/api/acts/{publisher}/{year}/{position}/unit/{path:path}", description="Jedna jednostka aktu (po ścieżce, np. art_4-1/ust_2) i wszystko pod nią.")
    def api_unit(publisher: str, year: int, position: int, path: str):
        """Jednostka aktu (po ścieżce, np. `art_4-1/ust_2`) i wszystko pod nią."""
        with get_db() as db:
            _act, text = act_or_404(db, publisher, year, position)
            unit = db.get_unit_by_path(text["id"], path)
            if unit is None:
                raise HTTPException(404, "No such unit")
            return JSONResponse([dict(r) for r in db.get_subtree(unit["id"])])


    @router.get("/api/search", description="Wyszukiwanie w jednostkach, w jednym akcie (parametr act) albo we wszystkich.")
    def api_search(q: str, act: str | None = None, limit: int = Query(60, ge=1, le=500)):
        """Szukaj w jednostkach: w jednym akcie (`act`) albo we wszystkich."""
        with get_db() as db:
            act_row = None
            if act:
                try:
                    eli = parse_act_id(act).eli
                except ActIdError as exc:
                    raise HTTPException(400, str(exc)) from exc
                act_row = db.get_act(eli)
                if act_row is None:
                    # Not "no filter": a search for one act that is not here
                    # must not quietly search every act.
                    raise HTTPException(404, "No such act")
            rows = db.search(q, act_id=act_row["id"] if act_row else None, limit=limit)
            # The snippet was HTML before it carried markers; it still is, now
            # escaped, so a client that inserts it as markup gets only `<mark>`.
            return JSONResponse([{**dict(r), "snippet": str(snippet_html(r["snippet"]))}
                                 for r in rows])

    return router
