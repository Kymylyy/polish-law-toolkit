"""The bulk fetching's settings, as fields of `config.Settings`.

`config` composes `Settings` from the core's fields and each module's own
(`Module.settings`); this is the module's part.  The environment variables are
only starting values - what the settings page stores in `data/settings.json`
wins over them - because the machine a server runs on decides what it can
carry and a person who finds the budget too tight should be able to say so on
the page.  The one exception is `POLISH_LAW_TOOLKIT_POBIERANIE=0`, which keeps the
module off for a whole process whatever the database says (`pinned_off`): the
way to say "this machine only imports packages".

Imports nothing from `config` at import time, which reads it while still being
imported itself.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name) or default)
    except ValueError:
        return default


@dataclass
class HarvestSettings:
    #: Requests to the source in one clock hour and in the last twenty-four
    #: hours, counted over everything this installation sends (a person's
    #: clicks too).  Our own figure, not the source's: it publishes no limit.
    harvest_budget_hour: int = field(default_factory=lambda: _int("POLISH_LAW_TOOLKIT_POBIERANIE_GODZINA", 600))
    harvest_budget_day: int = field(default_factory=lambda: _int("POLISH_LAW_TOOLKIT_POBIERANIE_DOBA", 6000))
    #: Hours between two looks at an act: a favorite, and any other.
    harvest_interval_favorite_h: int = field(
        default_factory=lambda: _int("POLISH_LAW_TOOLKIT_POBIERANIE_ULUBIONE_H", 12))
    harvest_interval_other_h: int = field(
        default_factory=lambda: _int("POLISH_LAW_TOOLKIT_POBIERANIE_POZOSTALE_H", 24))
    #: One batch: at most this many acts, and not past this many seconds (the
    #: time is checked between acts).  A batch is a job that takes a place in
    #: the queue, so a short one is what lets a person's click go first; it is
    #: the seconds that keep it short, and the count is high enough for the
    #: seconds to be what ends a batch while there is work, so that a morning's
    #: backlog of checks is not cut into a process every few minutes.
    harvest_batch: int = field(default_factory=lambda: _int("POLISH_LAW_TOOLKIT_POBIERANIE_PORCJA", 50))
    harvest_batch_seconds: int = field(
        default_factory=lambda: _int("POLISH_LAW_TOOLKIT_POBIERANIE_PORCJA_S", 600))
    #: Seconds between two acts of a batch, out of courtesy to the source.
    harvest_pause_s: int = field(default_factory=lambda: _int("POLISH_LAW_TOOLKIT_POBIERANIE_PAUZA_S", 3))
    #: Minutes the schedule leaves between the end of one batch and the start
    #: of the next; 0 starts the next as soon as there is something due (at its
    #: next look, every five minutes).  A person's "Uruchom teraz" does
    #: not wait for it.  Five by default: once the library is fetched, the checks
    #: come due a few at a time all day, and with no gap every look started a
    #: process of its own for two or three acts - twelve an hour, each holding
    #: the queue.  Five minutes skips one look after each batch, which halves
    #: that and still leaves the source well inside the hourly budget.
    harvest_gap_min: int = field(default_factory=lambda: _int("POLISH_LAW_TOOLKIT_POBIERANIE_ODSTEP_MIN", 5))
    #: The widest wave fetched: 1 the in-force statutes, 2 also the other acts
    #: that have a tekst ujednolicony.
    harvest_max_wave: int = field(default_factory=lambda: _int("POLISH_LAW_TOOLKIT_POBIERANIE_FALA", 1))
    #: Local hours in which the work may run, `"1-6"`; empty means any hour.
    #: `"22-6"` runs across midnight.
    harvest_window: str = field(
        default_factory=lambda: os.environ.get("POLISH_LAW_TOOLKIT_POBIERANIE_OKNO", "").strip())

    STORED_FIELDS = (
        "harvest_budget_hour", "harvest_budget_day", "harvest_interval_favorite_h",
        "harvest_interval_other_h", "harvest_batch", "harvest_batch_seconds",
        "harvest_pause_s", "harvest_gap_min", "harvest_max_wave", "harvest_window")
    NUMERIC_FIELDS = STORED_FIELDS[:-1]


def pinned_off() -> bool:
    """Whether the environment keeps the module off in this process (`POLISH_LAW_TOOLKIT_POBIERANIE=0`)."""
    return os.environ.get("POLISH_LAW_TOOLKIT_POBIERANIE", "1") == "0"
