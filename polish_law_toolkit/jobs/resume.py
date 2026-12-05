"""Taking up the jobs a restart of the server cut short.

A server that dies in the middle of a two-hour import leaves a run at
'running' that nobody is working on; the next start declares it interrupted
(`Database.interrupt_running_runs`) and tidies what it tore
(`jobs.aftermath.tidy`).  Until now that was the end of it: the person had to
find the run and start the whole thing again.

Here the next start goes on from where the last one stopped, for the jobs that
can say where that was:

- an **import** of one act has the stages it finished on its run
  (`stats_json["etapy"]`) and does only the rest;
- a **sweep over the library** has the acts it finished (`stats_json["akty"]`)
  and goes on with the others, the act it was in the middle of included, from
  its first stage.

The new run is a run of its own, claimed like any other and pointing back at
the one it takes over (`"wznowione z"`), so the list of jobs shows both and a
person can follow the chain.  It is a fresh run, and not the old one set
running again, because the old one has been closed and tidied with an account
of itself that is true of it.

The same continuation is offered by hand for a run that was *stopped* by a
person (or ended in an error): "wznów" on its page (`resume_by_hand`).  A
person who pressed the stop button has said "not now", not "never", and the
run already holds the account of what was finished - so the button asks for
the same thing and does only the rest.  It is not counted against
`MAX_RESUMES`, which exists to stop a restart loop, not a person; and a run
is taken over once (`"wznowiono jako"`), so a second click cannot start a
second continuation beside the first.

A job that a restart keeps killing is not started for ever: a chain stops at
`MAX_RESUMES` links, and the last run says why.  What the restart does not resume is
anything a person stopped (`stopped`, which the sweep does not touch), jobs
that cannot say where they were, and runs older than this feature, which did
not write down what they had been asked for (`"opcje"`).
"""

from __future__ import annotations

import json
from typing import Sequence

from ..config import Settings
from ..db import Database

#: Jobs this can take up, and what each needs from the run it takes over.
RESUMABLE = frozenset({"import", "wczytaj_wszystko"})

#: How many times in a row a restart may interrupt the same piece of work
#: before it is left alone.
MAX_RESUMES = 3


def can_resume_by_hand(row) -> bool:
    """Whether the page of this run may offer "wznów".

    A closed run of a job that can say where it stood, that wrote down what it
    was asked for, and that nobody has taken over yet.  A run that finished
    well has nothing left to do, and one still running is being worked on.
    """
    if row is None or row["job"] not in RESUMABLE or row["status"] not in ("stopped", "error"):
        return False
    stats = _stats_of(row)
    return isinstance(stats.get("opcje"), dict) and not stats.get("wznowiono jako")


def _stats_of(row) -> dict:
    try:
        stats = json.loads(row["stats_json"] or "{}")
    except (TypeError, ValueError):
        return {}
    return stats if isinstance(stats, dict) else {}


def _continue(settings: Settings, db: Database, old_id: int, *, by_hand: bool) -> int | None:
    """Claim a new run that takes over `old_id` and start it; its id, or None."""
    from . import start_full_import_job, start_reload_all_job

    row = db.get_run(old_id)
    if row is None or row["job"] not in RESUMABLE:
        return None
    stats = _stats_of(row)
    options = stats.get("opcje")
    if not isinstance(options, dict):
        return None
    links = int(stats.get("wznowienia") or 0)
    if links >= MAX_RESUMES and not by_hand:
        db.merge_run_stats(old_id, {
            "nie wznowiono": f"zadanie przerywano już {links} razy z rzędu"})
        return None
    claim = db.claim_run(
        row["requested"], row["eli"], row["text_type"], target=row["target"],
        kind=row["kind"], act_id=row["act_id"], job=row["job"])
    if not claim.started:
        return None
    db.merge_run_stats(claim.run_id, {"wznowione z": old_id, "wznowienia": links + 1})
    db.merge_run_stats(old_id, {"wznowiono jako": claim.run_id})
    variant = options.get("variant")
    try:
        if row["job"] == "import":
            start_full_import_job(
                settings, claim.run_id, row["requested"],
                refresh=bool(options.get("refresh")), variant=variant,
                resume_from=old_id)
        else:
            start_reload_all_job(
                settings, claim.run_id, variant=variant,
                refresh=bool(options.get("refresh", True)), resume_from=old_id,
                elis=options.get("elis"), stages=options.get("stages"),
                reprocess=options.get("reprocess"),
                force=bool(options.get("force")))
    except Exception as exc:                      # noqa: BLE001 - release the claim
        # Claimed, linked to the old run, and never started: the old run would
        # show as taken over and the new one hold the target for good.
        db.conn.rollback()
        db.finish_run(claim.run_id, "error", error=f"{type(exc).__name__}: {exc}")
        db.merge_run_stats(old_id, {"wznowiono jako": None})
        db.conn.commit()
        return None
    return claim.run_id


def resume_by_hand(settings: Settings, old_id: int) -> int | None:
    """Continue a stopped or failed run on a person's word; the new run's id.

    `None` when there is nothing to continue: the run is not one that can be,
    was already taken over, or the act is being worked on by another run.
    """
    with Database(settings.database_url) as db:
        if not can_resume_by_hand(db.get_run(old_id)):
            return None
        try:
            return _continue(settings, db, old_id, by_hand=True)
        except Exception:  # noqa: BLE001 - the page says it did not start
            db.conn.rollback()
            return None


def resume_interrupted(settings: Settings, swept: Sequence[int]) -> list[int]:
    """Start a continuation of every swept run that can have one.

    Returns the ids of the runs it started.  Never raises: a server that
    cannot resume a job is still a server, and the interrupted run says what
    happened to it either way.
    """
    started: list[int] = []
    with Database(settings.database_url) as db:
        for old_id in swept:
            try:
                new_id = _continue(settings, db, old_id, by_hand=False)
                if new_id is not None:
                    started.append(new_id)
            except Exception:  # noqa: BLE001 - see the docstring
                db.conn.rollback()
    return started
