"""`/automaty`: does everything process by itself, answered the same way for every module.

The schedule page lists work by the plan; a person thinks in the path of a text
(`stages.STEPS`).  This page reads the same plans through each module's pipeline
(`Module.pipeline`) and shows, for every module, who moves a text to each of the five
steps - an automat, "zaraz po", a button, a person, or nothing - and whether the
automat runs.  `/automaty/{module}` is the same answer for one module with the
numbers at each step and the rhythm in force beside the recommended one.

Written only from a server listening on this machine, like the schedule: switching
a fetch on spends the source's budget.
"""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ... import modules, stages
from ...plans import spec, view
from ..deps import Deps


def router(deps: Deps) -> APIRouter:
    settings = deps.settings
    templates = deps.templates
    get_db = deps.get_db
    router = APIRouter()

    def local_only() -> None:
        if not deps.can_change:
            raise HTTPException(403, "Automaty zmienia się tylko z serwera nasłuchującego na tym komputerze.")

    def back(path: str, **query: str) -> RedirectResponse:
        suffix = "&".join(f"{k}={quote(v)}" for k, v in query.items())
        return RedirectResponse(path + ("?" + suffix if suffix else ""), status_code=303)

    @router.get("/automaty", response_class=HTMLResponse)
    def overview(request: Request, zapisano: str | None = None, blad: str | None = None):
        with get_db() as db:
            items = stages.overview(db, settings)
        return templates.TemplateResponse(request, "automaty.html", {
            "items": items, "editable": deps.can_change, "zapisano": zapisano, "blad": blad,
            "steps": stages.STEPS})

    @router.post("/automaty/wlacz-zalecane")
    def enable_recommended():
        """Switch on every automat that is only waiting for a switch; the questions stay for a person."""
        local_only()
        switched, asked = [], []
        with get_db() as db:
            for row in view.rows(db, settings):
                plan = row["plan"]
                if row["verdict"]["fix"] == "decide":
                    asked.append(plan.module_label)
                elif row["verdict"]["fix"] == "enable" and plan.enable is not None:
                    plan.enable(db, settings)
                    switched.append(plan.title)
            db.conn.commit()
        text = (f"Włączono z zalecanym rytmem: {len(switched)}." if switched
                else "Nic do włączenia: każdy automat, który da się włączyć przyciskiem, już działa.")
        if asked:
            return back("/automaty", zapisano=text, blad="Czekają na Twoją decyzję: " + ", ".join(asked) + ".")
        return back("/automaty", zapisano=text)

    @router.get("/automaty/{module}", response_class=HTMLResponse)
    def one_module(module: str, request: Request, zapisano: str | None = None, blad: str | None = None):
        with get_db() as db:
            found = stages.overview(db, settings, only=module)
        if not found:
            raise HTTPException(404, "Ten moduł nie ma ścieżki etapów.")
        return templates.TemplateResponse(request, "automaty_modul.html", {
            "m": found[0], "editable": deps.can_change, "zapisano": zapisano, "blad": blad})

    @router.post("/automaty/{module}/decyzja")
    def decide(module: str, wybor: str = Form("")):
        local_only()
        if wybor not in ("pobieraj", "paczki"):
            raise HTTPException(400, "Wybierz: pobieraj albo paczki.")
        with get_db() as db:
            found = stages.overview(db, settings, only=module)
            plan = found[0]["decision"]["plan"] if found and found[0]["decision"] else None
            if plan is None:
                raise HTTPException(404, "Ten moduł nie zadaje takiego pytania.")
            plan.decision.apply(db, settings, wybor == "pobieraj")
            db.conn.commit()
        return back(f"/automaty/{module}", zapisano=(
            "Ten komputer pobiera; automaty włączone z zalecanym rytmem." if wybor == "pobieraj"
            else "Ten komputer tylko wczytuje paczki. To poprawny stan, nic nie jest zepsute."))

    return router
