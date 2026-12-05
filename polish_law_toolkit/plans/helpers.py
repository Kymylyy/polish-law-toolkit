"""What the three queue modules would otherwise each write the same way.

Every module that fetches from a slow or rationed source (the bulk fetching is one) keeps a persistent queue run in batches:
one run at a time (`claim`), a pause, a brake after a refusal, a window of
hours.  Their plans differ in the words and the rule for "is a run due", not in
how a run is claimed and started or how the table reads their state.
"""

from __future__ import annotations

from typing import Any, Callable

from ..config import Settings
from ..db import Database
from . import spec


def start_batch(settings: Settings, key: str, jobs: Any, *, manual: bool,
                why_not: Callable[[Database], str | None] | None = None
                ) -> tuple[int | None, str | None]:
    """Claim the queue's one run and start a batch; `(run id, None)` or `(None, why not)`.

    `manual` is a person's "uruchom teraz": the window of hours does not hold it
    back (`force_window`), and the run is not marked as the schedule's.
    """
    with Database(settings.database_url) as db:
        reason = why_not(db) if why_not else None
        if reason:
            return None, reason
        claim = jobs.claim(db)
        if not claim.started:
            return None, "poprzedni przebieg jeszcze trwa"
        run_id = claim.run_id
        spec.mark_scheduled(db, run_id, key, manual=manual)
        db.conn.commit()
    jobs.start_batch_job(settings, run_id, force_window=manual)
    return run_id, None


def queue_state(db: Database, *, target: str, control: Any, mode: str, why: str | None,
                next_text: str, last: str | None, note: str = "") -> spec.PlanState:
    """The state of a batch queue from what is common to its modules."""
    running = db.running_run_for_target(target, None)
    if running is not None:
        return spec.PlanState(spec.RUNNING, mode, last=last, next=next_text,
                              run_id=int(running["id"]), note=note)
    if control.is_paused(db):
        return spec.PlanState(spec.PAUSED, mode, why="wstrzymane — „Wznów” w sterowaniu",
                              last=last, next="po wznowieniu", note=note)
    if why:
        return spec.PlanState(spec.WAITS, mode, why=why, last=last, next=next_text, note=note)
    return spec.PlanState(spec.READY, mode, last=last, next=next_text, note=note)


#: The rhythm "Włącz automat" gives a manual plan that runs by repetition.
DEFAULT_CYCLE = "0 */6 * * *"


def cycle_need(db: Database, key: str) -> spec.Need:
    """The need "a repetition is set up and on", for a plan that runs by itself only that way."""
    repeat = db.repeat_of(key)
    ok = repeat is not None and bool(repeat["enabled"])
    return spec.Need(
        "Ustawiony cykl powtarzania", ok,
        how="Ustaw cykl („Uruchamiaj cyklicznie…” w zakładce „Rytm i limity”) albo użyj „Włącz automat”.",
        link=f"/harmonogram#plan-{key.replace('.', '-')}")


def enable_cycle(db: Database, key: str, rhythm: str = DEFAULT_CYCLE) -> None:
    """Switch the repetition on; make one at `rhythm` if the plan has none."""
    repeat = db.repeat_of(key)
    if repeat is None:
        db.save_repeat(key, rhythm, "")
    elif not repeat["enabled"]:
        db.set_repeat_enabled(key, True)

