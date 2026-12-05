"""What keeps the bulk fetching polite: a pause a person can set, a brake the source can set.

Both live in `harvest_state`, not in memory: a server restarted in the middle of
a pause must still be paused, and three servers on one database must agree on
whether the source has asked to be left alone.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

PAUSED = "paused"
PAUSE_UNTIL = "pause_until"
BRAKE_LEVEL = "brake_level"
SEEDED = "seeded_favorites_at"
LAST_BATCH = "last_batch_at"
LAST_THROTTLE = "last_throttle_at"

#: How long the first refusal silences the work; each further one doubles it.
BRAKE_BASE = timedelta(minutes=15)
BRAKE_CAP = timedelta(hours=24)
BRAKE_MAX_LEVEL = 8


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(moment: datetime) -> str:
    """The form `rows.now` stores: UTC, to the second."""
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


def parse(stamp: str | None) -> datetime | None:
    if not stamp:
        return None
    moment = datetime.fromisoformat(stamp)
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


# ------------------------------------------------------------- the person's pause


def is_paused(db) -> bool:
    return db.harvest_get(PAUSED) == "1"


def set_paused(db, paused: bool) -> None:
    db.harvest_set(PAUSED, "1" if paused else "0")


# ------------------------------------------------------------- the source's brake


def brake_level(db) -> int:
    try:
        return int(db.harvest_get(BRAKE_LEVEL, "0") or 0)
    except ValueError:
        return 0


def brake_until(db, now: datetime | None = None) -> datetime | None:
    """When the work may resume after a refusal; `None` when nothing holds it."""
    until = parse(db.harvest_get(PAUSE_UNTIL))
    return until if until and until > (now or utcnow()) else None


def register_throttle(db, now: datetime | None = None, asked: float | None = None) -> datetime:
    """The source refused (429 or 503): stop for longer each time it happens.

    The wait is what the source asked for in `Retry-After` when that is longer
    than ours.  Raised one level per refusal, so a source that keeps refusing
    is left alone for up to a day, and lowered by `register_calm`.
    """
    now = now or utcnow()
    level = min(brake_level(db) + 1, BRAKE_MAX_LEVEL)
    wait = min(BRAKE_BASE * (2 ** (level - 1)), BRAKE_CAP)
    if asked:
        wait = max(wait, timedelta(seconds=min(asked, BRAKE_CAP.total_seconds())))
    until = now + wait
    db.harvest_set(BRAKE_LEVEL, str(level))
    db.harvest_set(PAUSE_UNTIL, iso(until))
    db.harvest_set(LAST_THROTTLE, iso(now))
    return until


def register_calm(db) -> None:
    """A stretch of work the source had no complaint about: ease the brake one level."""
    level = brake_level(db)
    if level > 0:
        db.harvest_set(BRAKE_LEVEL, str(level - 1))


# --------------------------------------------------------------- the time of day


def parse_window(text: str) -> tuple[int, int] | None:
    """`"1-6"` -> (1, 6); `""` or nonsense -> `None` (any hour)."""
    try:
        start, _, end = (text or "").strip().partition("-")
        first, last = int(start), int(end)
    except ValueError:
        return None
    return (first, last) if 0 <= first <= 24 and 0 <= last <= 24 and first != last else None


def window_open(window: str, local_now: datetime | None = None) -> bool:
    """Whether the hours the work may run in include this moment (server local time)."""
    parsed = parse_window(window)
    if parsed is None:
        return True
    hour = (local_now or datetime.now()).hour
    first, last = parsed
    return first <= hour < last if first < last else hour >= first or hour < last
