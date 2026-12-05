"""`/harmonogram`: what runs by itself, what waits for a click, and what is repeated.

One page for every module's work.  The queue (`/zadania`) says what is running
and waiting *now*; this says what is *planned*: which kinds of work start on
their own, which only when asked, and - for the work a module allows - the
repetition a person set up, in the manner of cron.  The controls here only call
what the modules already have (`Plan.start`, `control.set_paused`); the
settings that decide how a module fetches stay on the module's own page.

Written only from a server listening on this machine, like the queue's
settings: starting work and repeating it spends the machine and the source's
budget.
"""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ... import modules
from ...offline import is_offline
from ...plans import cron, spec, view
from ..deps import Deps
from ..status import page_status


def router(deps: Deps) -> APIRouter:
    settings = deps.settings
    templates = deps.templates
    get_db = deps.get_db
    router = APIRouter()

    def local_only() -> None:
        if not deps.can_change:
            raise HTTPException(403, (
                "Harmonogram zmienia się tylko z serwera nasłuchującego na tym komputerze."))

    def back(**query: str) -> RedirectResponse:
        suffix = "&".join(f"{k}={quote(v)}" for k, v in query.items())
        return RedirectResponse("/harmonogram" + (f"?{suffix}" if suffix else ""), status_code=303)

    def back_to(wroc: str, **query: str) -> RedirectResponse:
        """To the page the button was on; only a path of this server, never another address."""
        if not wroc.startswith("/") or wroc.startswith("//") or "\\" in wroc:
            return back(**query)
        suffix = "&".join(f"{k}={quote(v)}" for k, v in query.items())
        joiner = "&" if "?" in wroc else "?"
        return RedirectResponse(wroc + (joiner + suffix if suffix else ""), status_code=303)

    def plan_of(key: str) -> spec.Plan:
        plan = spec.get(key)
        if plan is None:
            raise HTTPException(404, "Nie ma takiego planu (albo jego moduł jest wyłączony).")
        return plan

    @router.get("/harmonogram", response_class=HTMLResponse)
    def harmonogram(request: Request, zapisano: str | None = None, blad: str | None = None):
        with get_db() as db:
            items = view.rows(db, settings)
            working = len(page_status(db, settings, probe=False)["working"])
        return templates.TemplateResponse(
            request, "harmonogram.html",
            {"items": items, "summary": view.summary(items, settings, working),
             "presets": cron.PRESETS, "editable": deps.can_change,
             # The limits' card at the top says whether the program may go online at all,
             # since an "everything stopped" day is often just that switch.
             "offline_on": is_offline(settings),
             "zapisano": zapisano, "blad": blad})

    @router.post("/harmonogram/{key}/uruchom")
    def run_now(key: str):
        local_only()
        plan = plan_of(key)
        if plan.start is None:
            raise HTTPException(400, "Tego zadania nie uruchamia się stąd.")
        run_id, why = plan.start(settings, True)
        if run_id is None:
            return back(blad=f"Nie uruchomiono „{plan.title}”: {why}.")
        return RedirectResponse(f"/importy/{run_id}", status_code=303)

    @router.post("/harmonogram/{key}/powtarzaj")
    def repeat(key: str, rytm: str = Form(""), wlasny: str = Form(""), okno: str = Form("")):
        local_only()
        plan = plan_of(key)
        if not plan.cyclable:
            raise HTTPException(400, "To zadanie może być tylko ręczne.")
        text = (wlasny.strip() or rytm.strip())
        try:
            cron.parse(text)
        except cron.RhythmError as exc:
            return back(blad=str(exc))
        problem = cron.window_ok(okno)
        if problem:
            return back(blad=problem)
        with get_db() as db:
            db.save_repeat(plan.key, text, okno.strip())
        return back(zapisano=f"„{plan.title}” będzie się powtarzać: {cron.describe(text)}.")

    @router.post("/harmonogram/{key}/automat")
    def switch_on(key: str, wroc: str = Form("")):
        """One button for "make it run by itself": the plan's own list of what to switch on."""
        local_only()
        plan = plan_of(key)
        if plan.enable is None:
            raise HTTPException(400, "Tego nie da się włączyć jednym przyciskiem.")
        with get_db() as db:
            plan.enable(db, settings)
            db.conn.commit()
            row = view.row_of(db, settings, plan.key)
        left = [n.label for n in (row["needs"] if row else []) if not n.ok]
        if left:
            return back_to(wroc, blad=f"Włączono, co się dało. Dalej brakuje: {'; '.join(left)}.")
        return back_to(wroc, zapisano=f"„{plan.title}” będzie działać samo.")

    # Last of the two-segment paths: `{action}` would take "powtarzaj" if it came first.
    @router.post("/harmonogram/{key}/{action}")
    def pause_resume(key: str, action: str):
        local_only()
        plan = plan_of(key)
        if action not in ("pauza", "wznow") or not plan.control:
            raise HTTPException(404, "Nie ma takiej czynności.")
        control = modules.load(plan.control)
        with get_db() as db:
            control.set_paused(db, action == "pauza")
            db.conn.commit()
        return back(zapisano=("Wstrzymano: " if action == "pauza" else "Wznowiono: ") + plan.title)

    @router.post("/harmonogram/{key}/powtarzanie/{action}")
    def repeat_switch(key: str, action: str):
        local_only()
        plan = plan_of(key)
        if action not in ("wlacz", "wylacz", "usun"):
            raise HTTPException(404, "Nie ma takiej czynności.")
        with get_db() as db:
            if action == "usun":
                db.delete_repeat(plan.key)
            else:
                db.set_repeat_enabled(plan.key, action == "wlacz")
        word = {"wlacz": "włączone", "wylacz": "wyłączone", "usun": "usunięte"}[action]
        return back(zapisano=f"Powtarzanie „{plan.title}” {word}. Samo zadanie zostaje ręczne.")

    return router
