"""One thread for everything that starts by itself.

Until now each module that fetched on a schedule ran a thread of its own, with
its own tick, its own words for "waiting", and no place that listed them.  The
database, not a timer, still says what is due - a server restarted after a day
catches up on its first look, and several servers on one database do not run
several queues, because every start goes through the claim of the work itself
(`claim_run`) - but the looking is done here, once:

1. the plans a module drives itself (`Plan.tick`: the module's own rule says
   whether a run is due) are asked, each at most every `Plan.every_s`;
2. the repetitions a person asked for (`schedule_plans`) are started when their
   rhythm says so.  A repetition that is overdue starts *one* run, not one per
   missed moment (`cron.is_due`), and a run that could not start (paused,
   outside the window of the source, another run holding the claim) is simply
   asked again at the next look, with the reason kept for the page.

A run a repetition starts is queued at the lowest priority and takes a place
like any other job, so on a machine with one place it waits behind what a
person clicked.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone

from .. import modules
from ..config import Settings
from ..db import Database
from . import cron, spec

log = logging.getLogger(__name__)

#: Seconds between two looks of the thread.
TICK_SECONDS = 60.0

_last_tick: dict[str, float] = {}


def _utc(stamp: str | None) -> datetime | None:
    if not stamp:
        return None
    moment = datetime.fromisoformat(stamp)
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _local(moment: datetime) -> datetime:
    return moment.astimezone().replace(tzinfo=None)


def repeat_status(row, now: datetime | None = None, local_now: datetime | None = None) -> dict:
    """Where one repetition stands: due or not, when next, and why not now."""
    now = now or datetime.now(timezone.utc)
    local_now = local_now or _local(now)
    out = {"due": False, "next": None, "why": "", "error": ""}
    if not row["enabled"]:
        out["why"] = "powtarzanie wyłączone"
        return out
    try:
        rhythm = cron.parse(row["rhythm"])
    except cron.RhythmError as exc:
        out["error"] = str(exc)
        out["why"] = "zły rytm"
        return out
    base = _utc(row["last_started_at"]) or _utc(row["created_at"]) or now
    out["next"] = rhythm.next_after(_local(base))
    out["due"] = out["next"] is not None and local_now >= out["next"]
    if out["due"] and not cron.window_open(row["time_window"], local_now):
        out["due"] = False
        out["why"] = f"poza oknem godzin ({row['time_window']})"
    return out


def _off_because(plan, settings) -> str | None:
    """Why a plan cannot run at all now (its state is `off`), or `None`."""
    from .. import offline

    if plan.network and offline.is_offline(settings):
        return "tryb offline jest włączony (Zadania → Rytm i limity)"
    if plan.state is None:
        return None
    try:
        with Database(settings.database_url) as db:
            state = plan.state(db, settings)
    except Exception:                         # noqa: BLE001 - the start will say what is wrong
        return None
    if state is not None and state.state == spec.OFF:
        return f"czeka na włączenie: {state.why}" if state.why else "czeka na włączenie zadania"
    return None


def tick_repeats(settings: Settings, now: datetime | None = None,
                 local_now: datetime | None = None) -> list[int]:
    """Start every repetition that is due; the run ids started."""
    now = now or datetime.now(timezone.utc)
    started: list[int] = []
    with Database(settings.database_url) as db:
        rows = db.repeats()
    plans = {p.key: p for p in spec.declared()}
    for row in rows:
        plan = plans.get(row["plan_key"])
        if plan is None or plan.start is None or not plan.cyclable:
            continue                          # the module is off or no longer offers it
        status = repeat_status(row, now, local_now)
        if not status["due"]:
            continue
        off = _off_because(plan, settings)
        if off is not None:
            # Switched off where it is set up (a queue with its downloading off,
            # say): asking it to start every minute would only write the same
            # refusal every minute.  The repetition waits, and says what for.
            with Database(settings.database_url) as db:
                db.repeat_not_started(plan.key, off, seen=row["last_started_at"])
            continue
        try:
            run_id, why = plan.start(settings, False)
        except Exception as exc:              # noqa: BLE001 - one bad plan must not stop the rest
            log.exception("repetition of %s failed to start", plan.key)
            run_id, why = None, f"{type(exc).__name__}: {exc}"
        with Database(settings.database_url) as db:
            if run_id is not None:
                db.repeat_started(plan.key, run_id)
                started.append(run_id)
            else:
                # `seen`: another server on this database may have started it a
                # moment ago, and its "started" must not be covered by our
                # "previous run still going".
                db.repeat_not_started(plan.key, why or "", seen=row["last_started_at"])
    return started


def tick(settings: Settings, now: datetime | None = None,
         local_now: datetime | None = None, *, throttle: bool = True) -> list[int]:
    """One look: the module-driven plans, then the repetitions; run ids started."""
    from .. import offline

    started: list[int] = []
    clock = time.monotonic()
    for plan in spec.declared():
        if plan.tick is None:
            continue
        if throttle and clock - _last_tick.get(plan.key, -1e9) < plan.every_s:
            continue
        if plan.network and offline.is_offline(settings):
            continue                          # waits, with its queue intact, until the switch is off
        _last_tick[plan.key] = clock
        try:
            run_id = plan.tick(settings)
        except Exception:                     # noqa: BLE001 - a missed tick outlives a bad one
            log.exception("tick of %s failed", plan.key)
            continue
        if run_id is not None:
            started.append(run_id)
    try:
        started += tick_repeats(settings, now, local_now)
    except Exception:                         # noqa: BLE001
        log.exception("looking at the repetitions failed")
    return started


_thread: threading.Thread | None = None
_stop = threading.Event()


def start_scheduler(settings: Settings, tick_seconds: float = TICK_SECONDS) -> None:
    global _thread
    if _thread is not None:
        return
    _stop.clear()

    def loop() -> None:
        # A server that has just started is busy with its own first sweep.
        if _stop.wait(30):
            return
        while True:
            try:
                tick(settings)
            except Exception:                 # noqa: BLE001
                log.exception("scheduler tick failed")
            if _stop.wait(tick_seconds):
                return

    _thread = threading.Thread(target=loop, daemon=True, name="plans-scheduler")
    _thread.start()


def stop_scheduler() -> None:
    global _thread
    _stop.set()
    if _thread is not None:
        _thread.join(timeout=5)
        _thread = None


def start_with_app(app, settings: Settings, *, interrupt_stale: bool) -> None:
    """Only a real server looks at the plans, never an app built inside a running process."""
    if not interrupt_stale:
        return
    start_scheduler(settings)

    @app.on_event("shutdown")
    def _stop_scheduler() -> None:
        stop_scheduler()
