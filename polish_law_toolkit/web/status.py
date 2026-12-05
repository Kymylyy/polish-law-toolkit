"""What is running, what is stalled, and what the modules say about it.

Rendered into every page, which is the whole constraint here: nothing in this
module may block a request or raise.  The core describes its runs; a module
adds its own part of the strip (`Module.status`) - the tekst ujednolicony its
badge, a module that waits on an external service the state of that service -
and the markup for it through the `status_chips` slot of `_status.html`.
"""

from __future__ import annotations

from polish_law_toolkit.db._row import Row

import json
from typing import Any, Mapping

from ..config import Settings
from ..db import Database
from ..jobs import labels
from .. import modules


def _variant_of(row: Mapping[str, Any]) -> str:
    """The prose label a finished run left behind, if it left one."""
    raw = row.get("stats_json")
    if not raw:
        return ""
    try:
        stored = json.loads(raw)
    except (TypeError, ValueError):       # never break a page over a bad row
        return ""
    return str(stored.get("variant") or "") if isinstance(stored, Mapping) else ""


def _stat(row: Mapping[str, Any], key: str) -> str:
    """One value a run wrote into `stats_json`, or "" if it wrote none."""
    raw = row.get("stats_json")
    if not raw:
        return ""
    try:
        stored = json.loads(raw)
    except (TypeError, ValueError):
        return ""
    return str(stored.get(key) or "") if isinstance(stored, Mapping) else ""


def progress_of(row: Mapping[str, Any]) -> dict | None:
    """How far a counting job has got, as `{"done", "total", "percent", "unit"}`.

    A job that knows its size writes `postęp` into `stats_json` (the visual
    check does: pages looked at out of pages to look at); every other job
    reports in words only, and gets `None` here rather than an invented bar.
    """
    raw = row.get("stats_json")
    if not raw:
        return None
    try:
        stored = json.loads(raw)
    except (TypeError, ValueError):
        return None
    given = stored.get("postęp") if isinstance(stored, Mapping) else None
    if not isinstance(given, Mapping) and isinstance(stored, Mapping):
        # A sweep over acts writes the list it is going through and each act as
        # it finishes (`jobs.acts.whole`), which is a count all the same.
        planned, finished = stored.get("plan"), stored.get("akty")
        if isinstance(planned, list) and planned and isinstance(finished, list):
            given = {"zrobione": len(finished), "razem": len(planned), "jednostka": "aktów"}
    if not isinstance(given, Mapping):
        return None
    try:
        done, total = int(given["zrobione"]), int(given["razem"])
    except (KeyError, TypeError, ValueError):
        return None
    if total <= 0:
        return None
    done = max(0, min(done, total))
    return {"done": done, "total": total, "percent": round(100 * done / total),
            "unit": str(given.get("jednostka") or "")}


#: Jobs that go through every act of the library, one after another, whatever
#: the number is before they have begun.
WHOLE_LIBRARY_JOBS = frozenset({"wczytaj_wszystko", "przetworz_wszystko"})


def batch_of(row: Mapping[str, Any]) -> dict | None:
    """How many acts a batch job covers and how many it has finished, or `None`.

    A sweep over several acts (a plan from the act list, "zaktualizuj
    wszystko") is one job in the queue but dozens of pieces of work, and the
    queue should say so.  The size is the plan once the job has begun, and the
    acts it was asked for until then; a job over the whole library before it
    starts knows no number, and says none.
    """
    raw = row.get("stats_json")
    try:
        stored = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        stored = {}
    if not isinstance(stored, Mapping):
        stored = {}
    planned = stored.get("plan")
    if not isinstance(planned, list) or not planned:
        options = stored.get("opcje")
        planned = options.get("elis") if isinstance(options, Mapping) else None
    finished = stored.get("akty")
    done = len(finished) if isinstance(finished, list) else 0
    if isinstance(planned, list) and len(planned) >= 2:
        return {"total": len(planned), "done": done}
    if row.get("job") in WHOLE_LIBRARY_JOBS:
        # Every act there is; the figure is known once the job has listed them.
        return {"total": None, "done": done}
    return None


def group_runs(runs: list[dict], *, at_least: int = 3) -> list[dict]:
    """The waiting runs as the queue shows them: single ones, and a group for
    every kind of job that waits `at_least` times or more.

    A group takes the place of its first member and keeps the members in queue
    order, with their numbers, so nothing is hidden - only folded.  Dozens of
    one-act jobs used to push every other waiting job off the screen.
    """
    by_job: dict[Any, list[int]] = {}
    for position, run in enumerate(runs):
        by_job.setdefault(run.get("job") or run.get("kind"), []).append(position)
    items: list[dict] = []
    shown: set[Any] = set()
    for position, run in enumerate(runs):
        key = run.get("job") or run.get("kind")
        members = by_job[key]
        if len(members) < at_least:
            items.append({"run": run, "number": position + 1})
        elif key not in shown:
            shown.add(key)
            items.append({"group": [{"run": runs[i], "number": i + 1} for i in members],
                          "title": run["title"], "key": str(key), "number": position + 1})
    return items


def worker_label(worker: Any) -> str:
    """Which place of the queue a run took, in words; "" when it never took one.

    `import_runs.worker` is the number `jobs.runner.JobSlots` handed the job
    when it got in: from 1, or 0 for a job that took every place at once.  Rows
    from before the column, and runs that do not go through the queue, have
    nothing there, and a page that invented "worker 1" for them would lie.
    """
    if worker is None:
        return ""
    if worker == 0:
        return "cała kolejka"
    return f"worker {worker}"


def _holes_of(out: Mapping[str, Any]) -> str:
    """What a run that finished `ok` left undone, in words; "" when nothing.

    `ok` means the job ran to its end, not that every stage and act in it
    worked: a single import with a failed stage and a sweep with failed acts
    are both stored `ok`, and the queue showed both as a plain green
    "zakończone".  The figures are already in `stats_json`; this only says them.
    """
    if out.get("status") != "ok":
        return ""
    try:
        stored = json.loads(out.get("stats_json") or "{}")
    except (TypeError, ValueError):
        return ""
    if not isinstance(stored, Mapping):
        return ""
    parts = []
    stages = stored.get("etapy nieudane")
    if isinstance(stages, list) and stages:
        parts.append("etapy nieudane: " + ", ".join(str(x) for x in stages))
    acts = stored.get("aktów z błędem")
    if isinstance(acts, (int, float)) and acts > 0:
        parts.append(f"akty z błędem: {int(acts)}")
    return "; ".join(parts)


def _subject_of(requested: str) -> str:
    """The requested text if it is an address (it has a number in it), else nothing."""
    return requested if any(ch.isdigit() for ch in requested) else ""


def fold_series(items: list[dict], *, at_least: int = 3) -> list[dict]:
    """Neighbouring lines of `collapse_repeats` that are the same work on different acts, as one.

    `[{"run", "count", "all", "series"}]`: `series` lists the folded lines, newest first, and is
    empty for a line that stands alone.  Twenty "Pobieranie jednego pliku PDF: Dz.U. …" ended in
    two minutes filled the queue's list of finished work and pushed out everything else; folded,
    it is one line "20 × Pobieranie jednego pliku PDF" with the acts one click away.  Only
    runs that ended well are folded - a failure keeps its own line, so it is not hidden.
    """
    out: list[dict] = []
    for item in items:
        run = item["run"]
        last = out[-1] if out else None
        if (last is not None and run.get("status") == "ok" and not run.get("holes")
                and last["run"].get("status") == "ok" and not last["run"].get("holes")
                and last["run"].get("title") == run.get("title")
                and last["run"].get("origin") == run.get("origin")):
            last.setdefault("_members", [last]).append(item)
            continue
        out.append(dict(item))
    folded: list[dict] = []
    for item in out:
        members = item.pop("_members", None)
        if members and len(members) >= at_least:
            folded.append({**members[0], "series": members})
        else:
            for member in (members or [item]):
                member.pop("_members", None)
                folded.append({**member, "series": []})
    return folded


def collapse_repeats(runs: list[dict]) -> list[dict]:
    """Runs that came out the same, one after another, as one line with a count.

    `[{"run": newest, "count": n, "all": [...]}]`.  An hourly sweep that ends the same
    way every time, or four tries at one address, was a screen of identical rows
    that hid the one different thing in the list.  Only neighbours are joined, so the
    order of events stays what it was, and the earlier runs stay one click away.
    """
    out: list[dict] = []
    for run in runs:
        key = (run.get("title"), run.get("origin"), run.get("status"), run.get("error_text"),
               run.get("subject"))
        if out and out[-1]["key"] == key:
            out[-1]["count"] += 1
            out[-1]["all"].append(run)
        else:
            out.append({"key": key, "run": run, "count": 1, "all": [run]})
    return out


def describe_run(row: Mapping[str, Any]) -> dict:
    """One run as the queue shows it: what it is, and whether it has started.

    The strip used to print `requested` and a "w toku" badge, which told the
    reader the one thing they already knew - which act they had asked about -
    and nothing about which of eleven jobs was running on it.  The name comes
    from `jobs.labels`, keyed on the `job` column; an older row that predates
    that column falls back to its `kind`.
    """
    # `dict(row)` first: a `Row` indexes but does not `.get`, and every
    # caller here hands one straight from a query.
    out = dict(row)
    # An older row has no `job`, but a *finished* one usually recorded the
    # button that fired it as prose in `stats_json`.  Reading that back is what
    # keeps the run log from being a shelf of identical "Aktualizacja aktu".
    variant = _variant_of(out)
    name = out.get("job") or labels.from_variant(variant)
    job = labels.describe(name, out.get("kind"))
    out.update({
        "title": job.title,
        # A run nobody asked for says so.  The scheduled sweep of the tekst
        # ujednolicony waits in the queue behind a long job like any other,
        # and a reader who sees an unfamiliar line under their own job takes
        # it for something the job spawned.
        # How it started, for the badge beside the title: the schedule's own,
        # or a person's click or command (`plans.spec.mark_scheduled`).
        "origin": "auto" if _stat(out, "harmonogram") else "manual",
        "detail": job.detail + (" Zlecone automatycznie przez harmonogram, "
                                "nie przez człowieka." if _stat(out, "harmonogram") else ""),
        # Which single row of the act this run is about, or "" for one about
        # the whole of it.  A job that knows says so in `stats_json`; for
        # every row written before that, the variant carries the address and
        # `labels.item_of` reads it back.  Without this, one queued fetch
        # blanks the button on every sibling row of the act, because the
        # suppression would be about the *question* rather than the item.
        "item": _stat(out, "pozycja") or labels.item_of(variant),
        # Claimed, but still behind another job on `jobs.import_lock`.  Every
        # such run is stored as 'running', which is why this cannot be read
        # off `status`.  `progress` counts as having begun: a run that is
        # reporting what it is doing is doing it, and rows written before
        # `working_since` existed have nothing else to go on.
        "queued": not (out.get("working_since") or out.get("progress")),
        "act": out.get("display_address") or out.get("requested") or "",
        # What a page may print beside the title: an address, never the job's own
        # name echoed back ("Pobieranie masowe · pobieranie masowe").
        "subject": _subject_of(out.get("display_address") or out.get("requested") or ""),
        # The failure in Polish where it is a known one; `error` itself stays
        # on the row for the tooltip.  See `labels.run_error`.
        "error_text": labels.run_error(out.get("error")),
        "postep": progress_of(out),
        "batch": batch_of(out),
        "worker_label": worker_label(out.get("worker")),
        "holes": _holes_of(out),
    })
    return out


#: How long a working run may go without a session of its process on the
#: database before a page says so: a child opens it in its first second, a
#: terminal command when it marks the run working, and a minute and a half is
#: more than the slowest start.
NO_PROCESS_AFTER = 90


def _from_a_terminal(run: Mapping[str, Any]) -> bool:
    return _stat(run, Database.TERMINAL_KEY) == Database.TERMINAL_VALUE


def flag_runs_without_a_process(db: Database, working: list[dict]) -> None:
    """Mark the working runs whose process has no session on the database.

    A job's child process names its connection after the run and holds it for
    the whole of the work, and so does a command run in a terminal
    (`mark_run_working_in_this_process`); one that is missing from the server
    means the process is gone and the row is a leftover (`jobs.liveness`
    explains why a dead server's rows stay 'running').  Said on the page, not
    acted on: the person decides whether to stop it.  Runs done inside the
    server itself have no session of their own to look for and are left alone.

    Never raises: this runs inside the strip of every page.
    """
    from datetime import datetime, timezone

    from ..jobs import runner

    try:
        now = datetime.now(timezone.utc)
        old = []
        for run in working:
            named = _from_a_terminal(run) or (run.get("worker") is not None and not runner.IN_PROCESS)
            if not named:
                continue
            try:
                started = datetime.fromisoformat(run.get("working_since") or "")
            except ValueError:
                continue
            if started.tzinfo is None:
                started = started.replace(tzinfo=timezone.utc)
            if (now - started).total_seconds() > NO_PROCESS_AFTER:
                old.append(run)
        alive = db.run_sessions([r["id"] for r in old]) if old else set()
        for run in old:
            run["no_process"] = run["id"] not in alive
    except Exception:                       # noqa: BLE001 - never break a page over this
        db.conn.rollback()


def page_status(db: Database, settings: Settings, *, probe: bool = True) -> dict:
    """Everything the strip on every page needs, and nothing that can raise.

    `probe=False` renders the strip from what is already known and never waits
    on an external service: a module that asks one (`Module.status`) gets the
    flag and must answer from what it already holds.  Three endpoints at three
    seconds apiece sat inside every page render - inside an `async`
    middleware, so a slow service held up not just its own page but the event
    loop - to fill a strip that refreshes itself every thirty seconds anyway.

    What a module returns is merged in, with two keys read here rather than
    copied over: `queue_runs`, runs of its own that are working and so belong
    in the one queue below, and `attention`, which keeps the strip on screen
    for something only that module knows how to say.
    """
    imports = [describe_run(r) for r in db.running_runs() if r["kind"] != "propose"]
    contributed: dict[str, Any] = {}
    others: list[dict] = []
    attention = False
    for contribute in modules.loaded("status"):
        got = dict(contribute(db, settings, probe=probe))
        others += got.pop("queue_runs", [])
        # Popped before the `or`, not inside it: short-circuited, the pop was
        # skipped once an earlier module had said yes, and this module's own
        # `False` then came back in through `contributed` and overwrote it.
        said = bool(got.pop("attention", False))
        attention = attention or said
        contributed.update(got)

    # One queue, whichever lock a job is standing on.  A run that waits at an
    # external service rather than on a PDF and an import run deliberately
    # beside each other (on the module's own lock), but to somebody watching
    # they are both "work I asked for that has not happened yet", and one list
    # is what was asked for.
    live = imports + others
    working = [r for r in live if not r["queued"]]
    queued = [r for r in live if r["queued"]]
    # A run whose process is gone is not "w toku": said as what it is, and kept
    # out of the headline, which once named a killed terminal command on every
    # page for as long as nobody went to stop it.
    flag_runs_without_a_process(db, imports)
    alive = [r for r in working if not r.get("no_process")]
    stale = [r for r in working if r.get("no_process")]

    return {
        "imports": imports,
        "working": working,
        "queued": queued,
        "queued_count": len(queued),
        # The one line the strip shows.  Whatever is actually working, by
        # preference the one that is reporting progress.
        "headline": next((r for r in alive if r.get("progress")),
                         alive[0] if alive else None),
        "alive": alive,
        "stale": stale,
        "attention": attention,
        # What the modules add - the header's badge on "Teksty ujednolicone",
        # for one, which is not part of the strip but is read on every page
        # as well.
        **contributed,
    }
