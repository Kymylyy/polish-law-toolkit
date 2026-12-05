"""When a plan is due: a cron entry or "every N hours", and an optional window of hours.

Written here rather than taken from a library: five fields and four operators
(`*`, `a-b`, `a,b`, `*/n`) is all a person setting up a repeated job needs, a
dependency for it would be one more thing to install on a laptop, and the one
rule that matters for this application is not in any library - a plan that
fell due three times while the server was off runs *once* when it comes back,
because `due` is asked "has the next moment after the last start already
passed", not "was there a moment since the last tick".

Times are the local time of the machine, as a person writes them ("o 02:00").
The database keeps UTC; the caller converts at the border.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

#: Ready entries for the form: the label a person reads and the entry it stands for.
PRESETS: tuple[tuple[str, str], ...] = (
    ("co 15 minut", "co 15m"),
    ("co godzinę", "0 * * * *"),
    ("co 6 godzin", "0 */6 * * *"),
    ("co 12 godzin", "0 */12 * * *"),
    ("codziennie o 02:00", "0 2 * * *"),
    ("codziennie o 06:00", "0 6 * * *"),
    ("w dni robocze o 06:00", "0 6 * * 1-5"),
    ("w niedzielę o 03:00", "0 3 * * 0"),
    ("co tydzień, w poniedziałek o 04:00", "0 4 * * 1"),
)

_DAYS = ("niedzielę", "poniedziałek", "wtorek", "środę", "czwartek", "piątek", "sobotę")
_EVERY = re.compile(r"^co\s+(\d+)\s*(h|m|d)$", re.IGNORECASE)
#: How far ahead `next_after` looks before it gives up: an entry like `0 0 31 2 *` never fires.
_HORIZON_DAYS = 366 * 5


class RhythmError(ValueError):
    """The entry cannot be read; the message says why, in words for the form."""


def _field(text: str, low: int, high: int, name: str) -> frozenset[int]:
    values: set[int] = set()
    for part in text.split(","):
        step = 1
        if "/" in part:
            part, _, raw = part.partition("/")
            if not raw.isdigit() or int(raw) < 1:
                raise RhythmError(f"Pole „{name}”: krok musi być liczbą dodatnią.")
            step = int(raw)
        if part in ("*", ""):
            first, last = low, high
        elif "-" in part:
            a, _, b = part.partition("-")
            if not (a.isdigit() and b.isdigit()):
                raise RhythmError(f"Pole „{name}”: zakres „{part}” nie jest liczbami.")
            first, last = int(a), int(b)
        elif part.isdigit():
            first = int(part)
            last = high if step > 1 else first
        else:
            raise RhythmError(f"Pole „{name}”: nie rozumiem „{part}”.")
        if first < low or last > high or first > last:
            raise RhythmError(f"Pole „{name}” przyjmuje liczby od {low} do {high}.")
        values.update(range(first, last + 1, step))
    return frozenset(values)


@dataclass(frozen=True, slots=True)
class Cron:
    text: str
    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]          # 0 = Sunday
    days_any: bool
    weekdays_any: bool

    def day_matches(self, day: datetime) -> bool:
        if day.month not in self.months:
            return False
        in_month = day.day in self.days
        in_week = (day.isoweekday() % 7) in self.weekdays
        # Standard cron: when both fields are restricted either one is enough;
        # when one starts with `*` both must hold.  A field that starts with `*`
        # still restricts when it has a step - `*/2` is every other day, not
        # every day - so its values are asked rather than taken as "any".
        if self.days_any or self.weekdays_any:
            return in_month and in_week
        return in_month or in_week

    def next_after(self, moment: datetime) -> datetime | None:
        """The first matching minute strictly after `moment` (naive local time)."""
        start = moment.replace(second=0, microsecond=0)
        for offset in range(_HORIZON_DAYS):
            day = (start + timedelta(days=offset)).replace(hour=0, minute=0)
            if not self.day_matches(day):
                continue
            for hour in sorted(self.hours):
                for minute in sorted(self.minutes):
                    candidate = day.replace(hour=hour, minute=minute)
                    if candidate > start:
                        return candidate
        return None


def parse_cron(text: str) -> Cron:
    parts = text.split()
    if len(parts) != 5:
        raise RhythmError(
            "Wpis w stylu cron ma pięć pól: minuta godzina dzień-miesiąca miesiąc dzień-tygodnia "
            "(np. „30 2 * * 1” to poniedziałek o 02:30).")
    minute, hour, day, month, weekday = parts
    weekdays = {0 if v == 7 else v for v in _field(weekday, 0, 7, "dzień tygodnia")}
    return Cron(text=" ".join(parts),
                minutes=_field(minute, 0, 59, "minuta"), hours=_field(hour, 0, 23, "godzina"),
                days=_field(day, 1, 31, "dzień miesiąca"), months=_field(month, 1, 12, "miesiąc"),
                weekdays=frozenset(weekdays),
                days_any=day.startswith("*"), weekdays_any=weekday.startswith("*"))


@dataclass(frozen=True, slots=True)
class Every:
    text: str
    step: timedelta

    def next_after(self, moment: datetime) -> datetime:
        return moment + self.step


Rhythm = Cron | Every


def parse(text: str) -> Rhythm:
    """A rhythm from its stored form: `co 12h` / `co 30m` / `co 2d`, or a cron entry."""
    text = (text or "").strip()
    match = _EVERY.match(text)
    if match:
        count, unit = int(match.group(1)), match.group(2).lower()
        if count < 1:
            raise RhythmError("Odstęp musi być dodatni.")
        step = {"h": timedelta(hours=count), "m": timedelta(minutes=count),
                "d": timedelta(days=count)}[unit]
        if step < timedelta(minutes=5):
            raise RhythmError("Najkrótszy odstęp to 5 minut.")
        return Every(f"co {count}{unit}", step)
    return parse_cron(text)


def next_after(rhythm: Rhythm, moment: datetime) -> datetime | None:
    return rhythm.next_after(moment)


def describe(text: str) -> str:
    """The rhythm in words a person reads in the table."""
    for label, entry in PRESETS:
        if entry == text:
            return label
    try:
        rhythm = parse(text)
    except RhythmError:
        return text
    if isinstance(rhythm, Every):
        count = int(rhythm.text[3:-1])
        unit = rhythm.text[-1]
        word = {"h": "godz.", "m": "min", "d": "dni" if count != 1 else "dzień"}[unit]
        return f"co {count} {word}"
    c = rhythm
    if len(c.minutes) == 1 and len(c.hours) == 1 and c.days_any and c.weekdays_any \
            and len(c.months) == 12:
        return f"codziennie o {min(c.hours):02d}:{min(c.minutes):02d}"
    return f"wpis cron „{c.text}”"


def is_due(rhythm: Rhythm, base: datetime, now: datetime) -> bool:
    """Whether the moment after `base` (naive local) has already come by `now`.

    One question however long the server was off: a plan three days overdue is
    due once, and starting it moves `base` to `now`, so it is not due again for
    a whole interval - there is no backlog of missed runs to work off.
    """
    due = rhythm.next_after(base)
    return due is not None and now >= due


# --- window of hours ------------------------------------------------------

_WINDOW = re.compile(r"^\s*(\d{1,2})\s*-\s*(\d{1,2})\s*$")


def window_ok(text: str) -> str | None:
    """`None` when `text` is an acceptable window (or empty), else the reason."""
    if not (text or "").strip():
        return None
    match = _WINDOW.match(text)
    if not match or not all(0 <= int(g) <= 24 for g in match.groups()):
        return "Okno godzin zapisz jako „1-6” albo „22-6” (godziny od 0 do 24)."
    return None


def window_open(text: str, local_now: datetime) -> bool:
    """Whether the hour of `local_now` falls in the window; an empty window is always open.

    `1-6` is the hours 1:00 to 5:59, `22-6` runs across midnight.
    """
    match = _WINDOW.match(text or "")
    if not match:
        return True
    start, end = int(match.group(1)), int(match.group(2))
    hour = local_now.hour
    if start == end:
        return True
    return start <= hour < end if start < end else hour >= start or hour < end
