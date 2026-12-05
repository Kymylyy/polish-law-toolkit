"""Twice a day, on its own: start the sweep when the last one has gone stale.

Asked by the core's one scheduler thread (`plans.scheduler`) rather than by a cron
entry the installation would have to carry: the server is already the
thing people leave running, and the schedule is a fact about the data (how
old is what we know about the source) rather than about the clock.  It asks
the database, not a timer of its own, when the last sweep finished - so a
server that was off for two days sweeps on the first tick after it starts, and
three servers on one database do not each keep a calendar.

Which of them starts it is settled by the claim (`unified.jobs.claim`), the
same one the terminal command takes: `idx_runs_one_per_target` lets exactly
one `INSERT` through, and the others read that as "somebody has it".
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from polish_law_toolkit import modules
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.modules.unified import jobs

#: How long past the interval before the interface says the schedule is
#: behind rather than merely due.
LATE_AFTER = 2.0


@dataclass(frozen=True, slots=True)
class ScheduleState:
    hours: float
    last_finished_at: str | None
    next_due: datetime | None
    #: Past due - a sweep should be starting.
    overdue: bool
    overdue_hours: float
    #: Past due by more than `LATE_AFTER` intervals: nothing has been sweeping.
    late: bool
    #: A sweep is running now.
    running: bool
    #: Another module keeps this module's texts current (`Module.schedules_fetching`),
    #: so the timer of the sweep is off: reported as disabled, but not for lack of a setting.
    delegated: bool = False

    @property
    def enabled(self) -> bool:
        return self.hours > 0


def _parse(stamp: str | None) -> datetime | None:
    if not stamp:
        return None
    moment = datetime.fromisoformat(stamp)
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def schedule_state(db: Database, settings: Settings,
                   now: datetime | None = None) -> ScheduleState:
    """Where the schedule stands: when it last ran, when it is next due, whether it is behind."""
    now = now or datetime.now(timezone.utc)
    hours = float(settings.unified_check_hours or 0)
    delegated = modules.fetching_is_scheduled()
    if delegated:
        hours = 0.0
    last = db.last_finished_unified_run()
    finished = last["finished_at"] if last else None
    running = db.running_run_for_target(jobs.LIBRARY_TARGET, None) is not None
    if hours <= 0:
        return ScheduleState(0.0, finished, None, False, 0.0, False, running, delegated)
    base = _parse(finished)
    due = base + timedelta(hours=hours) if base else now
    behind = max((now - due).total_seconds() / 3600, 0.0)
    return ScheduleState(
        hours=hours, last_finished_at=finished, next_due=due, overdue=now >= due,
        overdue_hours=behind, late=behind > hours * (LATE_AFTER - 1), running=running)


def header_state(db: Database, settings: Settings) -> dict:
    """What the header badge on every page says: how much waits, and whether the sweep is behind.

    Two cheap queries and no outside service: this runs for every page the server
    renders, so it must never be the reason one is slow.  It also never
    raises - a header that could not be drawn must not take the page with it.
    """
    try:
        state = schedule_state(db, settings)
        return {"pending": len(db.pending_unified_reads()),
                "late": state.enabled and state.late,
                "lag_hours": round(state.overdue_hours),
                "running": state.running}
    except Exception:                                 # noqa: BLE001 - a badge, not the page
        db.conn.rollback()
        return {"pending": 0, "late": False, "lag_hours": 0, "running": False}


def tick(settings: Settings, now: datetime | None = None) -> int | None:
    """Start a sweep if one is due and nobody else has it; return its run id.

    `None` when nothing was started: the schedule is off, the last sweep is
    fresh, or another server (or the terminal) holds the claim.
    """
    if not modules.is_active("unified"):
        # Switched off in the modules panel - perhaps by another server on
        # this database - since this one started its schedule.
        return None
    with Database(settings.database_url) as db:
        state = schedule_state(db, settings, now)
        if not state.enabled or not state.overdue:
            return None
        claim = jobs.claim(db)
        if not claim.started:
            return None
        run_id = claim.run_id
        # Marked, so the queue can say the sweep came from the schedule and
        # not from whoever is looking at it.
        db.merge_run_stats(run_id, {"harmonogram": True})
        db.conn.commit()
    from polish_law_toolkit.jobs import runner

    try:
        jobs.start_check_job(settings, run_id, priority=runner.HIGH)
    except Exception as exc:                      # noqa: BLE001 - release the claim
        # Claimed and never started would hold the library target, and with it
        # every later tick, until the server restarted.
        with Database(settings.database_url) as db:
            db.conn.rollback()
            db.finish_run(run_id, "error", error=f"{type(exc).__name__}: {exc}")
        raise
    return run_id


def status(db: Database, settings: Settings, *, probe: bool = True) -> dict:
    """The module's part of `web.status.page_status`: the header's badge."""
    return {"unified": header_state(db, settings)}
