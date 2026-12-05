"""`/pobieranie`: the panel of the bulk fetching - where it stands, and the controls.

Everything here is a button on state kept in the database (`control`), not on a
process: pausing from this page stops the queue of every server on the
database, and a Mac that does the fetching can be paused from the Lenovo's browser.

One of the routers `create_app` mounts; `web/deps.py` says why they are built by
a factory rather than declared at module level.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse

from polish_law_toolkit.config import save_overrides
from polish_law_toolkit.modules.harvest import budget, catalog, control, jobs, schedule, seed
from polish_law_toolkit.plans import view
from polish_law_toolkit.web.deps import Deps

#: Bounds the page accepts, so a typo cannot ask the source for a million requests an hour.
LIMITS = {
    "harvest_budget_hour": (10, 5000), "harvest_budget_day": (100, 100000),
    "harvest_interval_favorite_h": (1, 720), "harvest_interval_other_h": (1, 720),
    "harvest_batch": (1, 500), "harvest_batch_seconds": (30, 7200),
    "harvest_pause_s": (0, 120), "harvest_gap_min": (0, 1440), "harvest_max_wave": (1, 3),
}
LABELS = {
    "harvest_budget_hour": "Żądań na godzinę", "harvest_budget_day": "Żądań na dobę",
    "harvest_interval_favorite_h": "Ulubione co (godz.)",
    "harvest_interval_other_h": "Pozostałe co (godz.)",
    "harvest_batch": "Aktów w jednym przebiegu", "harvest_batch_seconds": "Najdłużej jeden przebieg (s)",
    "harvest_pause_s": "Przerwa między aktami (s)",
    "harvest_gap_min": "Odstęp między przebiegami (min)",
    "harvest_max_wave": "Zakres pobierania",
}
#: One sentence under a field, where its name alone does not say what a bigger number does.
HINTS = {
    "harvest_budget_hour": "Więcej = szybciej, ale mocniej obciąża serwis Sejmu.",
    "harvest_interval_favorite_h": "Ulubione to akty, na których Ci najbardziej zależy.",
    "harvest_gap_min": "0 = następny przebieg od razu, gdy jest co robić.",
}
#: The settings in the groups the page draws them in, the way a person asks about them: what,
#: how often, when, how fast.  A setting missing here still shows, in the last group.
GROUPS = (
    ("Co pobierać", ("harvest_max_wave",)),
    ("Jak często sprawdzać, czy tekst się zmienił", ("harvest_interval_favorite_h", "harvest_interval_other_h")),
    ("Kiedy", ("harvest_gap_min",)),
    ("Tempo", ("harvest_budget_hour", "harvest_budget_day", "harvest_batch",
               "harvest_batch_seconds", "harvest_pause_s")),
)


def local_hour(hour: str) -> str:
    """`YYYY-MM-DDTHH` (UTC, as `harvest_usage` keys it) as the machine's local `YYYY-MM-DD HH:00`.

    The page used to print UTC, which read as "stopped at 4" at what was
    already nearly seven in the morning for the person looking at it.  The
    storage stays UTC (the budget counts clock hours the same everywhere);
    only what is shown changes.
    """
    moment = datetime.strptime(hour, budget.HOUR_FORMAT).replace(tzinfo=timezone.utc)
    return moment.astimezone().strftime("%Y-%m-%d %H:00")


def local_stamp(iso: str) -> str:
    """An ISO timestamp from the database (UTC) as local `YYYY-MM-DD HH:MM:SS`."""
    moment = datetime.fromisoformat(iso)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone().strftime("%Y-%m-%d %H:%M:%S")


def parse_settings(form: dict[str, str]) -> tuple[dict, str | None]:
    """The values to store from a posted form, or the first problem in words."""
    values: dict = {}
    for name, (low, high) in LIMITS.items():
        raw = (form.get(name) or "").strip()
        try:
            number = int(raw)
        except ValueError:
            return {}, f"„{LABELS[name]}” musi być liczbą całkowitą."
        if not low <= number <= high:
            return {}, f"„{LABELS[name]}” musi być od {low} do {high}."
        values[name] = number
    window = (form.get("harvest_window") or "").strip()
    if window and control.parse_window(window) is None:
        return {}, "Okno godzin zapisz jako „1-6” (albo „22-6” przez północ); puste znaczy każda godzina."
    values["harvest_window"] = window
    return values, None


def _run_failures(runs, limit: int | None = 20) -> list[str]:
    """What the recent batches said they could not do, newest batch first.

    The panel shows the first twenty; the full log asks for all of them."""
    found: list[str] = []
    for run in runs:
        if run["error"]:
            found.append(f"{run['started_at'][:16].replace('T', ' ')} — {run['error']}")
        stats = json.loads(run["stats_json"]) if run["stats_json"] else {}
        for item in (stats.get("nieudane") or []) + (stats.get("nieudane lata") or []):
            found.append(f"{run['started_at'][:16].replace('T', ' ')} — {item}")
    return found if limit is None else found[:limit]


def router(deps: Deps) -> APIRouter:
    settings = deps.settings
    router = APIRouter()
    templates, get_db = deps.templates, deps.get_db

    def back(**query: str) -> RedirectResponse:
        suffix = "&".join(f"{k}={quote(v)}" for k, v in query.items())
        return RedirectResponse("/pobieranie" + (f"?{suffix}" if suffix else ""), status_code=303)

    @router.get("/pobieranie", response_class=HTMLResponse)
    def harvest_view(request: Request, zapisano: str | None = None, blad: str | None = None):
        now = control.utcnow()
        available = catalog.providers()
        with get_db() as db:
            counts = db.queue_counts(control.iso(now))
            allowance = budget.allowance(db, settings, now)
            runs = db.runs_for_job(jobs.JOB, limit=15)
            first_hour = budget.hour_key(now - timedelta(hours=budget.DAY_HOURS - 1))
            usage = db.usage_since(first_hour)
            done_per_hour = db.queue_done_per_hour(first_hour)
            recent = db.queue_recent_done(30)
            running = db.running_run_for_target(jobs.TARGET, None)
            context = {
                "settings": settings, "paused": control.is_paused(db),
                "brake": control.brake_until(db, now), "brake_level": control.brake_level(db),
                "window_open": control.window_open(settings.harvest_window),
                "allowance": allowance, "counts": counts, "waves": db.catalog_wave_counts(),
                "catalog_size": db.catalog_size(), "runs": runs, "running": running,
                "held_rows": db.queue_page(state="wstrzymany", limit=20),
                "seed_decided": seed.decided_at(db),
                "seed_preview": seed.preview(db, available) if available else {},
                "why_not": schedule.why_not(db, settings, now),
                "tick_min": int(schedule.TICK_SECONDS // 60),
                "next_batch": schedule.next_batch(db, settings, now),
                "last_batch": (local_stamp(last) if (last := db.harvest_get(control.LAST_BATCH))
                               else ""),
                "plan": view.row_of(db, settings, "harvest.pobieranie"),
                "limits": LIMITS, "labels": LABELS, "hints": HINTS, "groups": GROUPS,
                "zapisano": zapisano, "blad": blad,
                "outcomes": db.queue_outcome_counts(),
                "errors": db.queue_errors(20),
                "usage": [dict(r, local=local_hour(r["hour"]),
                               acts=done_per_hour.get(r["hour"], 0))
                          for r in usage][-24:],
                "recent": [dict(r, local=local_stamp(r["last_done_at"])) for r in recent],
                "brake_local": (control.brake_until(db, now).astimezone()
                                .strftime("%Y-%m-%d %H:%M")
                                if control.brake_until(db, now) else ""),
                "usage_total": sum(int(r["requests"]) for r in usage),
                "throttled_total": sum(int(r["throttled"]) for r in usage),
                "run_failures": _run_failures(runs),
                "stats": [json.loads(r["stats_json"]) if r["stats_json"] else {} for r in runs],
            }
        return templates.TemplateResponse(request, "pobieranie.html", context)

    @router.get("/pobieranie/log", response_class=HTMLResponse)
    def harvest_log(request: Request, format: str = "html"):
        """Every failure the queue and the batches still remember, not the first twenty.

        The panel keeps its short list so it stays readable; this is where a
        person goes to see which acts failed and why - on the page, or as a
        plain-text file (`?format=txt`) to send along.  Unbounded on purpose:
        the rows are one per act and a few hundred lines is what it takes to
        answer "what exactly went wrong".
        """
        with get_db() as db:
            errors = db.queue_errors(None)
            failures = _run_failures(db.runs_for_job(jobs.JOB, limit=500), limit=None)
        if format == "txt":
            lines = [f"{row['eli']} ({row['kind']}, próba {row['attempts']}, {row['state']}) — "
                     f"{row['last_error']}" for row in errors]
            return PlainTextResponse("\n".join(lines + failures) + "\n",
                                     headers={"Content-Disposition":
                                              'attachment; filename="pobieranie-log.txt"'})
        return templates.TemplateResponse(
            request, "pobieranie_log.html", {"errors": errors, "run_failures": failures})


    def local_only() -> None:
        """Refuse the controls of the bulk download to a server open to the network.

        Pause, resume, a batch now and the settings spend the source's request
        budget and rewrite the settings file; the queue's and the modules'
        settings pages already accept them only from a server listening on
        this machine, and these were the one set that did not.
        """
        if not deps.can_change:
            raise HTTPException(403, (
                "Pobieraniem masowym steruje się tylko z serwera nasłuchującego "
                "na tym komputerze."))

    @router.post("/pobieranie/pauza")
    def pause():
        local_only()
        with get_db() as db:
            control.set_paused(db, True)
            # A batch under way sees the pause between two acts; until then the
            # queue page should say so instead of looking untouched.
            running = db.running_run_for_target(jobs.TARGET, None)
            if running is not None:
                db.update_run_progress(int(running["id"]), "wstrzymywanie po bieżącym akcie…")
            db.conn.commit()
        return back(zapisano="Wstrzymano pobieranie masowe.")

    @router.post("/pobieranie/wznow")
    def resume(wszystko: int = Form(0)):
        local_only()
        with get_db() as db:
            control.set_paused(db, False)
            if wszystko:
                db.resume_queue()
            db.conn.commit()
        return back(zapisano="Wznowiono pobieranie masowe.")

    @router.post("/pobieranie/uruchom")
    def run_now():
        local_only()
        with get_db() as db:
            claim = jobs.claim(db)
            if not claim.started:
                return back(blad="Przebieg już trwa.")
            run_id = claim.run_id
            db.conn.commit()
        jobs.start_batch_job(settings, run_id, force_window=True)
        return RedirectResponse(f"/importy/{run_id}", status_code=303)

    @router.post("/pobieranie/wykaz")
    def read_lists_now():
        """Read the source's yearly lists into the catalog now, then run one pass.

        The `wykaz` command of the terminal: it forgets when the last full pass
        was, so that the pass that starts finds the lists due, rather than
        waiting for the schedule to find them so.
        """
        local_only()
        with get_db() as db:
            claim = jobs.claim(db)
            if not claim.started:
                return back(blad="Przebieg już trwa.")
            db.harvest_set(catalog.KEY_FULL, "")
            db.harvest_set(catalog.KEY_REMAINING, "")
            run_id = claim.run_id
            db.conn.commit()
        jobs.start_batch_job(settings, run_id, force_window=True)
        return RedirectResponse(f"/importy/{run_id}", status_code=303)

    @router.post("/pobieranie/zapisz")
    async def save(request: Request):
        local_only()
        form = {k: str(v) for k, v in (await request.form()).items()}
        values, problem = parse_settings(form)
        if problem:
            return back(blad=problem)
        save_overrides(settings, values)
        return back(zapisano="Zapisano ustawienia.")

    @router.post("/pobieranie/ulubione")
    def decide_seed(decyzja: str = Form(...)):
        """The one-time question: mark what is held as favorites (`tak`) or not (`nie`)."""
        local_only()
        available = catalog.providers()
        with get_db() as db:
            if decyzja == "tak":
                marked = seed.apply(db, available)
                note = f"Oznaczono jako ulubione: {sum(marked.values())}."
            else:
                seed.skip(db)
                note = "Nie oznaczono niczego; pytanie nie wróci."
        return back(zapisano=note)

    return router
