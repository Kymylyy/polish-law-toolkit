"""`/ustawienia/moduly`: which modules this installation has, and what to do
about each.

The panel is a tab of the settings page because it is about this
installation, not about any act (docs/plan-modularyzacji.md, §6).  One row
for the core and one per module found: what it is, what it needs, which
revision the code expects and which the database holds, the state that
follows, and the actions that state allows (`modules.actions.OFFERED`).

Actions are accepted only from a server listening on loopback, like a
secret typed into a settings page: changing a schema because of a request from
the network would be worse than writing a token.  Elsewhere the panel is read
only, and names the command that does the same (`moduly`).  Switching on and
off is a row in `app_modules` and happens at once; installing, updating and
removing data change the schema, take a copy first, and run as a background
job under the import lock.
"""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ... import modules
from ...db import schema
from ...modules import actions, state
from ..deps import Deps


def router(deps: Deps) -> APIRouter:
    settings = deps.settings
    templates = deps.templates
    get_db = deps.get_db
    router = APIRouter()

    @router.get("/ustawienia/moduly", response_class=HTMLResponse)
    def modules_view(request: Request, wynik: str | None = None,
                     blad: str | None = None):
        with get_db() as db:
            found = state.read(db)
            tables = _table_sizes(db, found)
            core = state.versions(db).get("core")
            running = [r for r in db.running_runs() if r["job"] == "moduly"]
        rows = [{
            "state": st,
            "offered": [(a, actions.LABELS[a]) for a in actions.OFFERED.get(st.state, ())],
            "requires": [(name, found[name].label if name in found else "nieobecny")
                         for name in (st.module.requires if st.module else ())],
            "enhances": [(name, found[name].label if name in found else "nieobecny")
                         for name in (st.module.enhances if st.module else ())],
            "tables": tables.get(st.name, []),
            "license": modules.LICENSE_LABELS.get(st.module.license, st.module.license) if st.module else "",
        } for st in found.values()]
        return templates.TemplateResponse(
            request, "moduly.html",
            {"rows": rows, "core": core, "core_expected": schema.head("core"),
             "editable": deps.can_change, "running": running,
             "zapisano": wynik, "blad": blad, "broken": modules.broken()},
        )

    @router.post("/ustawienia/moduly/{name}/{action}")
    def module_action(name: str, action: str, potwierdzenie: str = Form("")):
        if not deps.can_change:
            raise HTTPException(403, (
                "Moduły zmienia tylko administrator. "
                f"W terminalu: python -m polish_law_toolkit moduly {action} {name}"))
        if modules.get(name) is None:
            raise HTTPException(404, f"Nie ma modułu {name!r}.")
        with get_db() as db:
            reason = actions.refusal(db, name, action, confirm=potwierdzenie.strip())
            if reason:
                return RedirectResponse(f"/ustawienia/moduly?blad={quote(reason)}",
                                        status_code=303)
            if action not in actions.SCHEMA_ACTIONS:
                outcome = actions.perform(settings.database_url, name, action)
                return RedirectResponse(
                    f"/ustawienia/moduly?wynik={quote(outcome.note)}", status_code=303)
            claim = actions.claim(db, name, action)
            if not claim.started:
                return RedirectResponse(
                    f"/ustawienia/moduly?blad={quote('Moduły zmienia już przebieg ' + str(claim.run_id) + '.')}",
                    status_code=303)
        actions.start_job(settings, claim.run_id, name, action,
                          confirm=potwierdzenie.strip())
        return RedirectResponse(f"/importy/{claim.run_id}", status_code=303)

    return router


def _table_sizes(db, found) -> dict[str, list[tuple[str, int]]]:
    """Each module's tables with roughly how many rows - from the planner's
    statistics, not `COUNT(*)`, which on `units` would read a million rows to
    print one number.  What would go with "usuń dane modułu"."""
    out: dict[str, list[tuple[str, int]]] = {}
    for name, st in found.items():
        names = st.module.tables if st.module else ()
        if not names:
            continue
        rows = db.conn.execute(
            "SELECT c.relname, GREATEST(c.reltuples, 0)::bigint FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'public' AND c.relkind = 'r' AND c.relname = ANY(%s) "
            "ORDER BY c.relname", (list(names),)).fetchall()
        out[name] = [(r[0], int(r[1])) for r in rows]
    return out
