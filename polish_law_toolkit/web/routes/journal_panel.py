"""`/ustawienia/dziennik-zmian`: the journal of what the program did to a text, switched on, off and emptied here.

The journal (`db/journal.py`) exists for tests and for comparing two versions of
the parser: with it on, every write of a text appends a row saying how many
units the fresh reading added, removed and changed against the one it replaced.
It is off by default, so nothing is recorded - and nothing is slowed - until a
person turns it on here.

Written only where the rest of the settings are (`deps.can_change`): emptying a
journal somebody was about to compare is not something a request from the
network should be able to do.
"""

from __future__ import annotations

import csv
import io
import json
from urllib.parse import quote

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from ...db.journal import EVENTS
from ..deps import Deps

PAGE = "/ustawienia/dziennik-zmian"
LIMIT = 200

_REFUSAL = ("Dziennik zmian włącza, wyłącza i czyści tylko administrator albo serwer "
            "nasłuchujący tylko na tym komputerze.")


def router(deps: Deps) -> APIRouter:
    get_db = deps.get_db
    templates = deps.templates
    router = APIRouter()

    def rows_for(act: str | None):
        with get_db() as db:
            return db.journal_enabled(), db.journal_count(), db.journal_rows(act or None, LIMIT)

    @router.get(PAGE, response_class=HTMLResponse)
    def journal_view(request: Request, akt: str | None = None,
                     zapisano: str | None = None):
        enabled, total, rows = rows_for(akt)
        shown = [{**dict(row), "examples": json.loads(row["detail"] or "{}").get("przyklady", [])}
                 for row in rows]
        return templates.TemplateResponse(
            request, "dziennik_zmian.html",
            {"enabled": enabled, "total": total, "rows": shown, "events": EVENTS,
             "act": akt or "", "limit": LIMIT, "editable": deps.can_change,
             "zapisano": zapisano})

    @router.get(PAGE + ".csv")
    def journal_csv(akt: str | None = None):
        """Every row, not just the page's: the file is for comparing runs in a spreadsheet."""
        with get_db() as db:
            rows = db.journal_rows(akt or None, 1_000_000)
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(["id", "czas", "akt", "rodzaj_tekstu", "plik", "zdarzenie",
                         "parser_przed", "parser_po", "jednostek_przed", "jednostek_po",
                         "dodane", "usuniete", "zmienione", "sha256_przed", "sha256_po"])
        for row in rows:
            writer.writerow([row["id"], row["at"], row["act_eli"], row["text_type"],
                             row["file_name"], row["event"], row["parser_before"],
                             row["parser_version"], row["units_before"], row["units_after"],
                             row["added"], row["removed"], row["changed"],
                             row["sha256_before"], row["sha256"]])
        return Response(out.getvalue(), media_type="text/csv; charset=utf-8", headers={
            "Content-Disposition": 'attachment; filename="dziennik-zmian.csv"'})

    def back(message: str) -> RedirectResponse:
        return RedirectResponse(PAGE + "?zapisano=" + quote(message), status_code=303)

    @router.post(PAGE + "/wlacz")
    def journal_on():
        if not deps.can_change:
            raise HTTPException(403, _REFUSAL)
        with get_db() as db:
            with db.conn:
                db.set_journal_enabled(True)
        return back("Dziennik jest włączony. Zapisuje każdy następny zapis tekstu.")

    @router.post(PAGE + "/wylacz")
    def journal_off():
        if not deps.can_change:
            raise HTTPException(403, _REFUSAL)
        with get_db() as db:
            with db.conn:
                db.set_journal_enabled(False)
        return back("Dziennik jest wyłączony. Dotychczasowe wpisy zostają.")

    @router.post(PAGE + "/wyczysc")
    def journal_clear(potwierdz: str = Form("")):
        if not deps.can_change:
            raise HTTPException(403, _REFUSAL)
        if potwierdz != "tak":
            return back("Nic nie usunięto: zaznacz potwierdzenie.")
        with get_db() as db:
            with db.conn:
                gone = db.clear_journal()
        return back(f"Wyczyszczono dziennik: usunięto wpisy ({gone}).")

    return router
