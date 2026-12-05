"""Start a batch when there is something due, the work is not paused and the hour suits.

Asked by the core's one scheduler thread (`plans.scheduler`): the
database, not a timer, says what is due, so a server restarted after a day
catches up on its first tick, and several servers on one database do not run
several queues (`jobs.claim`).  A machine that is only to import packages keeps
the module off (`POLISH_LAW_TOOLKIT_POBIERANIE=0`), and then none of this loads.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from polish_law_toolkit import modules
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.modules.harvest import budget, catalog, control, jobs

#: How long a tick may go without a batch before it re-plans on its own: new
#: favorites and freshly fetched acts must reach the queue.
REPLAN_EVERY = timedelta(hours=1)
#: Seconds between two looks of the scheduler thread at the queue.
TICK_SECONDS = 300.0
#: Below this many requests left a batch is not worth starting.
MIN_BUDGET = 10


def why_not(db: Database, settings: Settings, now: datetime | None = None,
            local_now: datetime | None = None) -> str | None:
    """Why no batch should start now, in words; `None` when one should."""
    now = now or control.utcnow()
    if control.is_paused(db):
        return "wstrzymane"
    until = control.brake_until(db, now)
    if until:
        return f"przerwa po odmowie źródła do {control.iso(until)}"
    if not control.window_open(settings.harvest_window, local_now):
        return f"poza oknem godzin ({settings.harvest_window})"
    if budget.allowance(db, settings, now).left < MIN_BUDGET:
        return "budżet żądań wyczerpany"
    last = control.parse(db.harvest_get(control.LAST_BATCH))
    if settings.harvest_gap_min and last is not None \
            and now - last < timedelta(minutes=settings.harvest_gap_min):
        return "odstęp między przebiegami"
    if catalog.discovery_due(db, now):
        return None
    if db.queue_counts(control.iso(now))["due"] > 0:
        return None
    if last is None or now - last >= REPLAN_EVERY:
        return None
    return "nic do zrobienia"


def next_batch(db: Database, settings: Settings, now: datetime | None = None,
               local_now: datetime | None = None) -> str:
    """When the next batch will start, in words, for the panel's status line.

    Not a promise to the minute: the thread only looks every `TICK_SECONDS`,
    so a time given is the moment from which a batch may start, and the next
    look after it is what starts it.  What cannot be said as a time (paused,
    nothing due) is said as the condition that has to change.
    """
    now = now or control.utcnow()

    def at(moment: datetime) -> str:
        return moment.astimezone().strftime("%H:%M")

    if control.is_paused(db):
        return "po wznowieniu"
    until = control.brake_until(db, now)
    if until:
        return f"po przerwie, od {at(until)}"
    if not control.window_open(settings.harvest_window, local_now):
        return f"gdy otworzy się okno godzin ({settings.harvest_window})"
    if budget.allowance(db, settings, now).left < MIN_BUDGET:
        return f"gdy wróci budżet, od {at(now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1))}"
    last = control.parse(db.harvest_get(control.LAST_BATCH))
    if settings.harvest_gap_min and last is not None \
            and now - last < timedelta(minutes=settings.harvest_gap_min):
        return (f"od {at(last + timedelta(minutes=settings.harvest_gap_min))} "
                f"(odstęp {settings.harvest_gap_min} min po poprzedniej), przy najbliższym sprawdzeniu")
    reason = why_not(db, settings, now, local_now)
    if reason == "nic do zrobienia" and last is not None:
        return (f"gdy będzie co robić; plan odświeża się co godzinę, najpóźniej od "
                f"{at(last + REPLAN_EVERY)}")
    return f"przy najbliższym sprawdzeniu harmonogramu (co {int(TICK_SECONDS // 60)} min)"


def tick(settings: Settings, now: datetime | None = None,
         local_now: datetime | None = None) -> int | None:
    """Start a batch if one is due and nobody else has the queue; return its run id."""
    if not modules.is_active("harvest"):
        return None
    with Database(settings.database_url) as db:
        if why_not(db, settings, now, local_now) is not None:
            return None
        claim = jobs.claim(db)
        if not claim.started:
            return None
        run_id = claim.run_id
        db.merge_run_stats(run_id, {"harmonogram": True})
        db.conn.commit()
    jobs.start_batch_job(settings, run_id)
    return run_id
