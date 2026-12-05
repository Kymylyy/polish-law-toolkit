"""What each waiting job is waiting for, said the way the queue's lock decides it.

`jobs.runner.JobSlots` lets a waiting job in when it heads the line and there is
room: the line is ordered by priority, then jobs that need every place before
jobs that need one, then by when they were asked for.  A job about one act takes
one of `parallel_jobs` places; everything else takes all of them.  This
reproduces that order from what the database knows, so the page lists the jobs
in the order they will really start and gives each the true reason it is not
working yet - instead of "mniej więcej w tej kolejności".

What it cannot know is said, not guessed: a priority that was never written
on the row is taken as the usual one.  Servers on one database share the places
(`jobs.shared_queue`), but each orders its own waiting jobs, so a job waiting in
another server may be let in before one listed above it here when that server
has the room first.
"""

from __future__ import annotations

import json
from typing import Any, Mapping

from ..jobs import runner

PRIORITY_WORDS = {runner.HIGH: "pilne", runner.NORMAL: "zwykłe", runner.LOW: "niskie"}


def priority_of(run: Mapping[str, Any]) -> int:
    try:
        stored = json.loads(run.get("stats_json") or "{}")
        value = stored.get("priorytet", runner.NORMAL) if isinstance(stored, Mapping) else runner.NORMAL
        return int(value)
    except (TypeError, ValueError):
        return runner.NORMAL


def _name(run: Mapping[str, Any]) -> str:
    act = f" ({run['act']})" if run.get("act") and not run.get("batch") else ""
    batch = f", {run['batch']['total']} aktów" if run.get("batch") else ""
    return f"«{run['title']}»{act}{batch}"


def order(queued: list[dict]) -> list[dict]:
    """The waiting runs in the order the lock will let them in."""
    return sorted(queued, key=lambda r: (priority_of(r), 0 if not runner.is_shared(r.get("job") or "") else 1, r["id"]))


def explain(state: dict, slots: int) -> None:
    """Reorder `state["queued"]` as the lock would and put `waits_for` on each run.

    `waits_for` is a list of sentences, empty for a job that starts at once.
    Also sets `state["places"]`: how many places are in use, of how many.
    """
    # Only the runs that took a place of this queue count against its places:
    # a module's own run, on a lock of its own, has no worker number.
    working = [r for r in state["working"] if r.get("worker") is not None]
    exclusive_now = [r for r in working if (r.get("worker") == runner.EXCLUSIVE)]
    shared_now = [r for r in working if r not in exclusive_now]
    state["places"] = {"used": slots if exclusive_now else min(len(shared_now), slots),
                       "of": slots, "all_taken_by": exclusive_now[0] if exclusive_now else None}
    queued = order(state["queued"])
    state["queued"] = queued
    for position, run in enumerate(queued):
        shared = runner.is_shared(run.get("job") or "")
        reasons: list[str] = []
        if exclusive_now:
            reasons.append(f"trwa {_name(exclusive_now[0])} i zajmuje wszystkie miejsca")
        elif not shared and working:
            reasons.append("to zadanie potrzebuje wszystkich miejsc, więc czeka, aż skończy się "
                           + (_name(working[0]) if len(working) == 1 else f"{len(working)} trwających zadań"))
        elif shared and len(shared_now) >= slots:
            reasons.append(f"wszystkie {slots} "
                           + ("miejsce jest zajęte" if slots == 1 else "miejsca są zajęte")
                           + " (" + ", ".join(_name(r) for r in shared_now[:2])
                           + (" i inne" if len(shared_now) > 2 else "") + ")")
        ahead = queued[:position]
        if ahead:
            head = ahead[0]
            reasons.append(f"przed nim w kolejce {len(ahead)} "
                           + ("zadanie" if len(ahead) == 1 else "zadań" if len(ahead) > 4 else "zadania")
                           + f", pierwsze: {_name(head)}"
                           + (" (potrzebuje wszystkich miejsc, więc idzie przed zadaniami pojedynczymi)"
                              if not runner.is_shared(head.get("job") or "") and shared else ""))
        run["waits_for"] = reasons
        run["starts_when"] = _starts_when(run, exclusive_now, shared_now, working, shared, slots, ahead)
        run["priority_word"] = PRIORITY_WORDS.get(priority_of(run), "")


def _starts_when(run, exclusive_now, shared_now, working, shared, slots, ahead) -> str:
    """The same reasons as `waits_for`, as the one sentence a person reads under the job.

    "Czeka, bo: trwa «…» (…) i zajmuje wszystkie miejsca" was the lock's own account; what a
    reader wants is when it will start and that they need not do anything about it.
    """
    if exclusive_now:
        why = f"gdy skończy się „{exclusive_now[0]['title'].lower()}”"
    elif not shared and working:
        why = (f"gdy skończy się „{working[0]['title'].lower()}”" if len(working) == 1
               else "gdy skończą się trwające prace")
    elif shared and len(shared_now) >= slots:
        why = "gdy zwolni się miejsce"
    elif ahead:
        why = "po pracach, które są przed nią"
    else:
        return "Rusza za chwilę."
    return f"Ruszy sama, {why}."
