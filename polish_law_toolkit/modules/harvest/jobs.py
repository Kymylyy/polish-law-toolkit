"""The queue's one job: look at the source's lists if they are due, then do a batch of acts.

A run is short on purpose (`harvest_batch` acts, `harvest_batch_seconds`
seconds).  It takes the queue's lowest priority (`runner.LOW`) and a place of
its own while it works, so what a person clicks in the meantime waits at most
one batch, and what a person pauses stays paused: the pause is read at the start
and between acts, not remembered by a process that may be gone.

Terminal, schedule and the panel's button all go through `claim` and `run`, so
there is one version of the loop and one run at a time (`idx_runs_one_per_target`).
"""

from __future__ import annotations

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.eli_client import EliClient
from polish_law_toolkit.jobs import runner
from polish_law_toolkit.modules.harvest import catalog, control, seed, work

JOB = "kolejka_pobierania"
TARGET = "pobieranie masowe"


def claim(db: Database):
    """Claim the one run the bulk fetching may have, or learn whose it is."""
    return db.claim_run(TARGET, None, None, target=TARGET, kind="update", job=JOB)


def run(db: Database, client: EliClient, settings: Settings, run_id: int | None = None, *,
        force_window: bool = False, limit: int | None = None) -> dict:
    """One pass: discovery if due, the seed question, planning, a batch; the figures it made."""
    client.background = True
    stats: dict = {}

    def progress(note: str) -> None:
        if run_id is not None:
            db.update_run_progress(run_id, note)

    available = catalog.providers()
    if not available:
        return {"przerwano": "żaden moduł nie oferuje dokumentów do pobierania"}
    if control.is_paused(db):
        return {"przerwano": "pobieranie jest wstrzymane"}
    if not force_window and not control.window_open(settings.harvest_window):
        return {"przerwano": f"poza oknem godzin ({settings.harvest_window})"}
    until = control.brake_until(db)
    if until:
        return {"przerwano": f"przerwa po odmowie źródła do {control.iso(until)}"}

    kind = catalog.discovery_due(db, control.utcnow())
    if kind:
        stats.update(catalog.discover(db, client, settings, kind, on_progress=progress).stats())
    if seed.needs_decision(db, available):
        # Stamped, so the schedule does not start another pass every few
        # minutes only to find the question still unanswered.
        db.harvest_set(control.LAST_BATCH, control.iso(control.utcnow()))
        db.conn.commit()
        stats["czeka na decyzję"] = ("oznaczyć dotychczasowe akty jako ulubione? "
                                     "Panel „Pobieranie” albo: pobieranie ulubione-start")
        return stats
    stats.update(work.plan(db, available, settings).stats())
    batch = work.run_batch(db, client, settings, available, run_id=run_id, limit=limit,
                           on_progress=progress)
    stats.update(batch.stats())
    if batch.stopped == "wstrzymane":
        stats["przerwano"] = "wstrzymane przez człowieka"
    stats["_failed"] = len(batch.failed)
    return stats


def queue_body(settings: Settings, run_id: int, reference: str = "", *,
               force_window: bool = False, limit: int | None = None):
    """The background job `kolejka_pobierania`."""

    def body(db: Database, client: EliClient) -> None:
        stats = run(db, client, settings, run_id, force_window=force_window, limit=limit)
        failed = stats.pop("_failed", 0)
        db.finish_run(run_id, "ok", stats=stats,
                      error=f"{failed} aktów nie udało się pobrać" if failed else None)

    return body


def start_batch_job(settings: Settings, run_id: int, *, priority: int | None = None,
                    force_window: bool = False, limit: int | None = None) -> None:
    runner.start(settings, run_id, JOB, "",
                 {"force_window": force_window, "limit": limit},
                 priority=runner.LOW if priority is None else priority)


JOBS = {JOB: queue_body}
