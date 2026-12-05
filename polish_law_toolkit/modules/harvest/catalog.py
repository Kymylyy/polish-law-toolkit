"""Which acts exist, and which of them somebody wants fetched: the catalog.

The source lists a journal's acts one year at a time, in one request each
(`EliClient.year_listing`), with title, kind, status and `changeDate`.  That is
all it takes to know the whole library - about a hundred requests - and it is
what the providers (`Module.fetch_providers`) judge: each says, of an entry,
whether it is a document of its kind and in which wave.  What no provider wants
is not stored, so the table is the size of the work and not of the journal.

The address is made canonical (`parse_act_id(...).eli`) before it is written, so
the catalog, the queue and the favorites can never name one act in two spellings.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable, Mapping

from polish_law_toolkit import modules
from polish_law_toolkit.fetching import Provider
from polish_law_toolkit.ids import ActIdError, parse_act_id
from polish_law_toolkit.modules.harvest import budget, control

#: The journals whose acts are catalogued.  The Monitor Polski has none of the
#: acts this is for (statutes, regulations), only notices.
PUBLISHERS = ("DU",)
KEY_FULL = "discovery_full_at"
KEY_RECENT = "discovery_recent_at"
KEY_REMAINING = "discovery_remaining"
KEY_KIND = "discovery_kind"
#: A whole pass over every year, and a look at the newest years only.
FULL_EVERY = timedelta(days=7)
RECENT_EVERY = timedelta(hours=24)
RECENT_YEARS = 2


@dataclass
class DiscoveryReport:
    kind: str = ""
    years_done: int = 0
    acts_seen: int = 0
    wanted: int = 0
    new: int = 0
    unreadable: int = 0
    failed: list[str] = field(default_factory=list)
    #: Why it stopped before the last year, if it did.
    stopped: str = ""

    def stats(self) -> dict:
        return {
            "wykaz": self.kind, "lat przejrzanych": self.years_done,
            "aktów w wykazach": self.acts_seen, "do pobierania": self.wanted,
            "nowych w katalogu": self.new,
            **({"nieczytelnych adresów": self.unreadable} if self.unreadable else {}),
            **({"przerwano": self.stopped} if self.stopped else {}),
            **({"nieudane lata": self.failed} if self.failed else {}),
        }


def providers() -> dict[str, Provider]:
    """Every provider the modules active offer, by kind."""
    return {p.kind: p for p in modules.loaded("fetch_providers")}


def entry_of(item: Mapping[str, Any]) -> dict[str, Any] | None:
    """One listing item as a catalog row, or `None` for an item with no readable address."""
    try:
        eli = parse_act_id(str(item.get("ELI") or item.get("address") or "")).eli
    except ActIdError:
        return None
    return {
        "eli": eli, "publisher": item.get("publisher"), "year": item.get("year"),
        "position": item.get("pos"), "title": item.get("title") or eli,
        "act_type": item.get("type"), "status": item.get("status"),
        "change_date": item.get("changeDate"),
        "announcement_date": item.get("announcementDate"),
    }


def judge(entry: Mapping[str, Any], available: Mapping[str, Provider]) -> tuple[int | None, str | None]:
    """The earliest wave any provider puts the entry in, and that provider's kind."""
    best: tuple[int, str] | None = None
    for kind, provider in available.items():
        wave = provider.wants(entry)
        if wave is not None and (best is None or wave < best[0]):
            best = (wave, kind)
    return (best[0], best[1]) if best else (None, None)


def discover_year(db, items: list[Mapping[str, Any]], year: int,
                  available: Mapping[str, Provider], report: DiscoveryReport) -> None:
    wanted: list[str] = []
    for item in items:
        report.acts_seen += 1
        entry = entry_of(item)
        if entry is None:
            report.unreadable += 1
            continue
        wave, kind = judge(entry, available)
        if wave is None:
            continue
        wanted.append(entry["eli"])
        report.wanted += 1
        if db.upsert_catalog_entry(entry, wave, kind):
            report.new += 1
    # An act listed before and not wanted now (its status changed) stays
    # as a row, but out of every wave.
    db.conn.execute(
        "UPDATE harvest_catalog SET wave = NULL, provider = NULL "
        "WHERE year = %s AND wave IS NOT NULL AND eli <> ALL(%s)", (year, wanted))
    report.years_done += 1


def discovery_due(db, now: datetime) -> str | None:
    """`"pelny"`, `"ostatnie"` or `None`: which pass over the source's lists is due."""
    if db.harvest_get(KEY_REMAINING):
        return db.harvest_get(KEY_KIND) or "pelny"
    full = control.parse(db.harvest_get(KEY_FULL))
    if full is None or now - full >= FULL_EVERY:
        return "pelny"
    recent = control.parse(db.harvest_get(KEY_RECENT))
    if recent is None or now - recent >= RECENT_EVERY:
        return "ostatnie"
    return None


def discover(db, client, settings, kind: str, *, now: datetime | None = None,
             sleep: Callable[[float], None] = time.sleep,
             on_progress: Callable[[str], None] | None = None) -> DiscoveryReport:
    """Read the source's yearly lists (all of them, or the newest) into the catalog.

    The years still to read are kept in `harvest_state`, so a pass cut short -
    the budget ran out, the source asked for quiet - goes on from where it was
    and is not counted as done until the last year is in.  A year the source
    would not give is reported and the pass goes on; it is tried again at the
    next pass of the same kind.
    """
    now = now or control.utcnow()
    available = providers()
    remaining = _remaining(db, client, kind)
    # A pass that was cut short goes on as the kind it was.
    kind = db.harvest_get(KEY_KIND) or kind
    report = DiscoveryReport(kind=kind)
    done_all = True
    # Fixed before the loop: `remaining` shrinks as years are read, and a total
    # taken from it on every turn read "64 z 42".
    total = len(remaining)
    for position, (publisher, year) in enumerate(list(remaining)):
        # Read from the database on every turn: a pause pressed in the panel
        # must stop a pass already under way, not only keep the next one from starting.
        if control.is_paused(db):
            report.stopped, done_all = "wstrzymane", False
            break
        if budget.allowance(db, settings, now).left < 1:
            report.stopped, done_all = "budżet żądań", False
            break
        if control.brake_until(db, now):
            report.stopped, done_all = "przerwa po odmowie źródła", False
            break
        if on_progress:
            # Said as a person would: the queue and the strip print it as is.
            journal = {"DU": "Dziennika Ustaw", "MP": "Monitora Polskiego"}.get(publisher, publisher)
            on_progress(f"czyta spis {journal} z {year} r. ({position + 1} z {total})")
        throttled_before = budget.COUNTER.throttled_total
        try:
            items = client.year_listing(publisher, year)
        except Exception as exc:                      # noqa: BLE001 - one year must not stop the rest
            db.conn.rollback()
            report.failed.append(f"{publisher}/{year}: {type(exc).__name__}: {exc}")
            remaining = [r for r in remaining if r != (publisher, year)]
            _save_remaining(db, remaining)
            db.conn.commit()
            if budget.COUNTER.throttled_total > throttled_before:
                control.register_throttle(db, now, budget.COUNTER.retry_after_last)
                db.conn.commit()
                report.stopped, done_all = "odmowa źródła", False
                break
            continue
        discover_year(db, items, year, available, report)
        remaining = [r for r in remaining if r != (publisher, year)]
        _save_remaining(db, remaining)
        _flush(db)
        db.conn.commit()
        if remaining and settings.harvest_pause_s:
            sleep(settings.harvest_pause_s)
    if done_all and not _remaining_saved(db):
        stamp = control.iso(now)
        db.harvest_set(KEY_RECENT, stamp)
        if kind == "pelny":
            db.harvest_set(KEY_FULL, stamp)
        db.harvest_del(KEY_KIND)
        db.conn.commit()
    return report


def _flush(db) -> None:
    try:
        budget.COUNTER.flush(db)
    except Exception:                                  # noqa: BLE001 - the counter, not the work
        pass


def _remaining(db, client, kind: str) -> list[tuple[str, int]]:
    saved = db.harvest_get(KEY_REMAINING)
    if saved:
        return [(p, int(y)) for p, y in json.loads(saved)]
    todo: list[tuple[str, int]] = []
    for publisher in PUBLISHERS:
        years = client.publisher_years(publisher)
        # Newest first: if a pass is cut short, what is missing is the old
        # years, which change least.
        chosen = years[-RECENT_YEARS:] if kind == "ostatnie" else years
        todo += [(publisher, y) for y in sorted(chosen, reverse=True)]
    db.harvest_set(KEY_KIND, kind)
    _save_remaining(db, todo)
    db.conn.commit()
    return todo


def _save_remaining(db, remaining: list[tuple[str, int]]) -> None:
    if remaining:
        db.harvest_set(KEY_REMAINING, json.dumps(remaining))
    else:
        db.harvest_del(KEY_REMAINING)


def _remaining_saved(db) -> bool:
    return bool(db.harvest_get(KEY_REMAINING))
