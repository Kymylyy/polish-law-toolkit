"""The queue and the batch: planning what is due, and doing a few acts of it politely.

Planning (`plan`) puts every act the catalog wants, and every favorite, in the
queue as one row, saying whether it is to be fetched (we do not hold it) or
looked at again (we do).  A batch (`run_batch`) takes the few that are due, most
important first, and hands each to the provider that knows its kind of document.

Politeness is decided here and nowhere else: before each act the budget is
asked whether the act's requests fit, after each the source's answer is read
(did it refuse anything?), and between acts the batch waits.  Anything that
goes wrong with one act is that act's: it is rescheduled and the batch goes on.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable, Mapping

from polish_law_toolkit.fetching import (ABSENT, CHANGED, FAILED, FETCHED, UNCHANGED, FetchContext,
                               FetchResult, Provider)
from polish_law_toolkit.ids import eli_citation
from polish_law_toolkit.memwatch import Brake, MemoryExhausted
from polish_law_toolkit.jobs.runner import target_of
from polish_law_toolkit.modules.harvest import budget, control

#: After a failure: an hour, four hours, a day, two days.  A row that has failed
#: `GIVE_UP_AFTER` times is put aside (`wstrzymany`) until a person resumes it.
BACKOFF = (timedelta(hours=1), timedelta(hours=4), timedelta(days=1), timedelta(days=2))
GIVE_UP_AFTER = 5
#: The source advertised a text and then did not have it: look again in a week.
ABSENT_RETRY = timedelta(days=7)
#: Somebody else (a click, another server) is working on this act just now.
BUSY_RETRY = timedelta(minutes=15)

PRIORITY_FAVORITE, PRIORITY_PERSON, PRIORITY_CHECK, PRIORITY_FILL = 0, 1, 2, 3


def interval_for(settings, favorite: bool) -> timedelta:
    hours = settings.harvest_interval_favorite_h if favorite else settings.harvest_interval_other_h
    return timedelta(hours=max(1, int(hours)))


def priority_for(favorite: bool, held: bool) -> int:
    if favorite:
        return PRIORITY_FAVORITE
    return PRIORITY_CHECK if held else PRIORITY_FILL


@dataclass
class PlanReport:
    planned: int = 0
    to_fetch: int = 0
    to_check: int = 0
    favorites: int = 0

    def stats(self) -> dict:
        return {"w kolejce": self.planned, "do pobrania": self.to_fetch,
                "do sprawdzenia": self.to_check, "ulubionych": self.favorites}


def plan(db, available: Mapping[str, Provider], settings) -> PlanReport:
    """Make the queue say what the catalog and the favorites say; touches nothing else."""
    report = PlanReport()
    favorites = {kind: p.favorites(db) for kind, p in available.items()}
    held = {kind: (p.held(db) if p.held else None) for kind, p in available.items()}
    planned: set[str] = set()

    def put(provider: Provider, eli: str) -> None:
        is_held = (eli in held[provider.kind]) if held[provider.kind] is not None \
            else provider.have(db, eli)
        favorite = eli in favorites[provider.kind]
        db.enqueue(eli, provider.kind, "sprawdz" if is_held else "pobierz",
                   priority_for(favorite, is_held))
        planned.add(eli)
        report.planned += 1
        report.to_check += 1 if is_held else 0
        report.to_fetch += 0 if is_held else 1
        report.favorites += 1 if favorite else 0

    for row in db.catalog_entries(int(settings.harvest_max_wave)):
        provider = available.get(row["provider"])
        if provider is not None:
            put(provider, row["eli"])
    # A favorite is looked after whatever the catalog says: it may be an act
    # the source's lists no longer give a status we recognise, or one not
    # listed yet.
    for kind, provider in available.items():
        for eli in sorted(favorites[kind] - planned):
            put(provider, eli)
    db.conn.commit()
    return report


@dataclass
class BatchReport:
    done: int = 0
    fetched: int = 0
    changed: int = 0
    unchanged: int = 0
    absent: int = 0
    busy: int = 0
    failed: list[str] = field(default_factory=list)
    requests: int = 0
    #: Why the batch ended before the queue was empty, if it did.
    stopped: str = ""
    throttled: bool = False

    def stats(self) -> dict:
        return {
            "aktów przerobionych": self.done, "pobranych": self.fetched,
            "zmienionych u źródła": self.changed, "bez zmian": self.unchanged,
            "bez tekstu u źródła": self.absent, "zajętych (pominiętych)": self.busy,
            "błędów": len(self.failed), "żądań do źródła": self.requests,
            **({"przerwano": self.stopped} if self.stopped else {}),
            **({"nieudane": self.failed} if self.failed else {}),
        }


def run_batch(
    db, client, settings, available: Mapping[str, Provider], *, run_id: int | None = None,
    limit: int | None = None, seconds: float | None = None,
    clock: Callable[[], datetime] = control.utcnow,
    sleep: Callable[[float], None] = time.sleep, monotonic: Callable[[], float] = time.monotonic,
    brake: Brake | None = None, on_progress: Callable[[str], None] | None = None,
) -> BatchReport:
    """Do the acts that are due, most important first, until the batch's limits or the budget run out."""
    report = BatchReport()
    client.background = True
    brake = brake or Brake()
    limit = int(limit if limit is not None else settings.harvest_batch)
    seconds = float(seconds if seconds is not None else settings.harvest_batch_seconds)
    began = monotonic()
    favorites = {kind: p.favorites(db) for kind, p in available.items()}
    rows = db.due_queue(control.iso(clock()), limit)
    requests_before = budget.COUNTER.requests_total

    for index, row in enumerate(rows, start=1):
        eli, provider = row["eli"], available.get(row["provider"])
        if provider is None:
            continue                                   # its module is off; the row waits
        if monotonic() - began >= seconds:
            report.stopped = "czas przebiegu"
            break
        now = clock()
        if control.is_paused(db):
            report.stopped = "wstrzymane"
            break
        if control.brake_until(db, now):
            report.stopped = "przerwa po odmowie źródła"
            break
        held = provider.have(db, eli)
        cost = provider.requests_per_check if held else provider.requests_per_fetch
        if budget.allowance(db, settings, now).left < cost:
            report.stopped = "budżet żądań"
            break
        try:
            brake.checkpoint()
        except MemoryExhausted:
            report.stopped = "brak pamięci"
            break
        if db.running_run_for_target(target_of(eli), None) is not None:
            db.postpone_queue_row(eli, control.iso(now + BUSY_RETRY))
            db.conn.commit()
            report.busy += 1
            continue
        if on_progress:
            on_progress(f"{'sprawdza' if held else 'pobiera'} {eli_citation(eli)} ({index} z {len(rows)})")

        throttled_before = budget.COUNTER.throttled_total
        ctx = FetchContext(db, client, settings, run_id)
        try:
            result = (provider.check if held else provider.fetch)(ctx, eli)
        except Exception as exc:                       # noqa: BLE001 - this act's, not the rest's
            db.conn.rollback()
            result = FetchResult(FAILED, error=f"{type(exc).__name__}: {exc}")
        try:
            budget.COUNTER.flush(db)
        except Exception:                              # noqa: BLE001 - the counter, not the work
            db.conn.rollback()
        throttled = budget.COUNTER.throttled_total > throttled_before

        _settle(db, settings, row, provider, held, result, favorites[provider.kind], clock(),
                report, count_failure=not throttled)
        if throttled:
            until = control.register_throttle(db, clock(), budget.COUNTER.retry_after_last)
            if not result.ok:
                db.postpone_queue_row(eli, control.iso(until))
            report.throttled, report.stopped = True, "odmowa źródła"
            db.conn.commit()
            break
        db.conn.commit()
        if index < len(rows) and settings.harvest_pause_s:
            sleep(settings.harvest_pause_s)

    if not report.throttled and report.done >= 5:
        control.register_calm(db)
    report.requests = budget.COUNTER.requests_total - requests_before
    db.harvest_set(control.LAST_BATCH, control.iso(clock()))
    db.conn.commit()
    return report


def _settle(db, settings, row: Mapping[str, Any], provider: Provider, held: bool,
            result: FetchResult, favorites: set[str], now: datetime, report: BatchReport,
            *, count_failure: bool) -> None:
    eli = row["eli"]
    favorite = eli in favorites
    now_held = provider.have(db, eli) if result.ok and result.outcome != ABSENT else held
    kind = "sprawdz" if now_held else "pobierz"
    if result.outcome == FAILED:
        if count_failure:
            attempts = int(row["attempts"])
            wait = BACKOFF[min(attempts, len(BACKOFF) - 1)]
            db.fail_queue_row(eli, result.error or "błąd", control.iso(now + wait), GIVE_UP_AFTER)
            report.failed.append(f"{eli}: {result.error}")
        return
    report.done += 1
    if result.outcome == ABSENT:
        report.absent += 1
        db.finish_queue_row(eli, outcome=ABSENT, kind=kind, priority=priority_for(favorite, now_held),
                            next_try_at=control.iso(now + ABSENT_RETRY))
        return
    if result.outcome == FETCHED:
        report.fetched += 1
    elif result.outcome == CHANGED:
        report.changed += 1
    elif result.outcome == UNCHANGED:
        report.unchanged += 1
    db.finish_queue_row(eli, outcome=result.outcome, kind=kind,
                        priority=priority_for(favorite, now_held),
                        next_try_at=control.iso(now + interval_for(settings, favorite)))
