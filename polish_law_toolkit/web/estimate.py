"""When the queue will be empty: an end for each job and one for all of them.

The figures are estimates and are said to be: a job that counts its work
(`status.progress_of`) is extrapolated from how long the part done took, and
a job still waiting is taken to last as long as the same kind of job did
lately.  Nothing is invented where there is nothing to go on - a job that has
not finished its first unit, or whose kind has no history, has no end, and the
end of everything is then given as "at least".

The queue is played through with the places it really has (`annotate`): jobs
about one act side by side up to `parallel_jobs`, a whole-queue job alone.
"""

from __future__ import annotations

import statistics
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

#: Finished runs of the same kind that a waiting job is measured by.
HISTORY = 5


def _when(stamp: Any) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(stamp))
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def duration_text(seconds: float) -> str:
    """"ok. 3 h 20 min", "ok. 12 min", "poniżej minuty"."""
    minutes = round(seconds / 60)
    if minutes < 1:
        return "poniżej minuty"
    if minutes < 60:
        return f"{minutes} min"
    hours, minutes = divmod(minutes, 60)
    if hours < 48:
        return f"{hours} h {minutes:02d} min" if minutes else f"{hours} h"
    return f"{round(hours / 24)} dni"


def moment_text(moment: datetime, now: datetime) -> str:
    """When, in the server's local time: "dziś 14:35", "jutro 02:10", "19.10 02:10"."""
    local = moment.astimezone()
    today = now.astimezone().date()
    if local.date() == today:
        day = "dziś"
    elif local.date() == today + timedelta(days=1):
        day = "jutro"
    else:
        day = local.strftime("%d.%m")
    return f"{day} {local:%H:%M}"


def when_text(stamp: Any, now: datetime | None = None) -> str:
    """A stored moment as a person says it, in this machine's local time: "dziś o 10:44",
    "wczoraj o 23:10", "3.12 o 9:05"; "" when there is none.

    The database keeps UTC; the queue used to print that raw ("2026-12-05 09:44" in a mono
    font) an hour off the clock on the wall, and in a form nobody speaks.
    """
    moment = _when(stamp) if stamp else None
    if moment is None:
        return ""
    local = moment.astimezone()
    today = (now or datetime.now(timezone.utc)).astimezone().date()
    if local.date() == today:
        day = "dziś"
    elif local.date() == today - timedelta(days=1):
        day = "wczoraj"
    else:
        day = f"{local.day}.{local.month:02d}"
    return f"{day} o {local.hour}:{local.minute:02d}"


def left_text(eta: Mapping[str, Any] | None) -> str:
    """What is left of a run, for the line under its bar: "zostało ok. 1 h 20 min", or
    "zaraz koniec" where the estimate is under a minute - "za co najmniej poniżej minuty" was
    the sentence the old tile built from the same number."""
    if not eta:
        return ""
    left = str(eta.get("left") or "")
    if not left:
        return ""
    if "poniżej" in left:
        return "zaraz koniec"
    return f"zostało ok. {left}"


def remaining_of(run: Mapping[str, Any], now: datetime) -> float | None:
    """Seconds this working run still needs, from the share of it done so far."""
    progress = run.get("postep")
    began = _when(run.get("working_since") or run.get("started_at"))
    if not progress or began is None or progress["done"] <= 0:
        return None
    done, total = progress["done"], progress["total"]
    if done >= total:
        return 0.0
    elapsed = max((now - began).total_seconds(), 0.0)
    return elapsed * (total - done) / done


def typical_seconds(finished: list[Mapping[str, Any]], job: Any) -> float | None:
    """The median length of the last few finished, successful runs of this job."""
    lengths = []
    for row in finished:
        if row.get("job") != job or row.get("status") != "ok":
            continue
        began, ended = _when(row.get("working_since") or row.get("started_at")), \
            _when(row.get("finished_at"))
        if began and ended and ended > began:
            lengths.append((ended - began).total_seconds())
        if len(lengths) == HISTORY:
            break
    return statistics.median(lengths) if lengths else None


def annotate(state: dict, finished: list[Mapping[str, Any]],
             now: datetime | None = None, slots: int = 1) -> None:
    """Put `eta` on every working and queued run of `state`, and `eta_all` on it.

    `finished` are recent runs, newest first (`Database.recent_runs`).  Each
    `eta` is `{"left": text, "end": text}` or `None`; `eta_all` is the same
    for the whole queue, with `"at_least"` set when some job could not be
    estimated and so is not in the sum.

    The queue is played through the way the lock plays it (`jobs.runner`):
    `slots` places for single-act jobs, a whole-queue job taking all of them,
    and no job starting before the one ahead of it.  `state["queued"]` is
    taken to be in that order already (`web.waiting.explain`).
    """
    from ..jobs import runner

    now = now or datetime.now(timezone.utc)
    slots = max(1, int(slots))
    unknown = 0
    #: When each place is free, in seconds from now.
    places = [0.0] * slots
    whole = [r for r in state["working"] if r.get("worker") == runner.EXCLUSIVE]
    own = [w for w in state["working"] if w.get("worker") is not None]
    taken = sorted(r for r in (remaining_of(w, now) for w in own if w not in whole)
                   if r is not None)
    outside = [remaining_of(w, now) for w in state["working"] if w.get("worker") is None]
    for run in state["working"]:
        left = remaining_of(run, now)
        run["eta"] = _eta(left, now)
        if left is None:
            unknown += 1
    if whole:
        until = remaining_of(whole[0], now) or 0.0
        places = [until] * slots
    else:
        for index, left in enumerate(taken[:slots]):
            places[index] = left
        places.sort()
    started = 0.0
    for run in state["queued"]:
        length = typical_seconds(finished, run.get("job"))
        run["eta"] = None
        if length is None:
            unknown += 1
            continue
        if runner.is_shared(run.get("job") or ""):
            start = max(places[0], started)
            places[0] = start + length
            places.sort()
        else:
            start = max(max(places), started)
            places = [start + length] * slots
        started = start
        end = start + length
        run["eta"] = {"left": duration_text(length), "end": moment_text(now + timedelta(seconds=end), now),
                      "length": True}
    jobs = len(state["working"]) + len(state["queued"])
    everything = max([*places, *(o for o in outside if o is not None)])
    state["eta_all"] = None if not jobs or unknown == jobs else {
        **_eta(everything, now), "at_least": bool(unknown)}


def _eta(left: float | None, now: datetime) -> dict | None:
    if left is None:
        return None
    return {"left": duration_text(left), "end": moment_text(now + timedelta(seconds=left), now)}
