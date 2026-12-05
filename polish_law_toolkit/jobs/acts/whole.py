"""The jobs that drive the others: a whole import, of one act or of the library.

`start_full_import_job` runs every stage of the whole import for an act nobody
holds yet, and `start_reload_all_job` does the same over every act on file.
Both report stage by stage, because each can take minutes and a progress bar
that says nothing is a progress bar nobody trusts.  What a module adds - its history, asking the API
what exists - is that module's.

Each job is split in two: a `*_body` factory that builds the closure, and the
`start_*_job` that asks for it to be run.  They are apart because the process
that runs a job is no longer the process that asked for it - `jobs.worker`
rebuilds the body from `(name, run_id, reference, options)` in a child, so that
the job can be killed.  Nothing is pickled and no signature changed.
"""

from __future__ import annotations

import time
from typing import Any, Mapping, Sequence

from ...config import Settings
from ...db import Database
from ...eli_client import EliClient
from ...full_import import FullResult, import_everything, stage_labels, stage_names
from .. import runner
from ..runner import _act_id, _variant_stats


class RunLog:
    """A run's journal: what happened, when, in the order it happened.

    Kept in the run's figures (`stats_json["dziennik"]`) and rewritten after
    every line, so a person watching a two-hour import - or reading what a
    killed one managed before it died - sees each stage begin and end with its
    time and result, not only the sentence the progress bar had last.  Capped
    at the newest `KEEP` lines: a sweep over three hundred acts writes a few
    thousand, and the run row is read on every poll.
    """

    KEEP = 800

    def __init__(self, db: Database, run_id: int) -> None:
        self.db, self.run_id = db, run_id
        self.lines: list[dict] = []

    def __call__(self, message: str, level: str = "info") -> None:
        from datetime import datetime, timezone

        stamp = datetime.now(timezone.utc).strftime("%H:%M:%S")
        self.lines.append({"t": stamp, "poziom": level, "tekst": message})
        del self.lines[:-self.KEEP]
        self.db.merge_run_stats(self.run_id, {"dziennik": self.lines})

    def stage(self, stage) -> None:
        """One stage's result, with its time and its figures."""
        shown = ", ".join(f"{k}={v}" for k, v in stage.figures.items()
                          if isinstance(v, (int, float, str)))
        text = f"{stage.label}: {stage.status} ({stage.seconds:g} s)"
        if shown:
            text += f" — {shown}"
        if stage.note:
            text += f". {stage.note}"
        self(text, "error" if stage.status == "error"
             else "warn" if stage.status == "uwagi" else "info")


#: Stage statuses after which a resumed import does not do the stage again.
#: `error` is not among them: a stage that failed is worth another try.
_FINISHED_STAGE = ("ok", "uwagi", "pominięty")


def _stored_stats(db: Database, run_id: int | None) -> dict:
    """The figures an earlier run left, or `{}` if it left none (or none that parse)."""
    import json

    row = db.get_run(run_id) if run_id else None
    try:
        stored = json.loads(row["stats_json"] or "{}") if row else {}
    except ValueError:
        return {}
    return stored if isinstance(stored, dict) else {}


def full_import_body(
    settings: Settings, run_id: int, reference: str, *, refresh: bool = False,
    variant: str | None = None, resume_from: int | None = None,
):
    """Import an act and everything the API says belongs to it.

    What `POST /import` now does by default.  The old default was one
    rendition, which left an act that could not answer most of the questions
    the interface asks of it - and said nothing about that, so the reader found out by clicking into an empty page.

    Ordered so the readable text lands first and the long stages fill in
    behind; a stage that fails is recorded and the next one runs.  See
    `full_import.import_everything`.

    `resume_from` names a run of this import that a restart of the server cut
    short (`jobs.resume`): the stages it had finished are carried over to this
    run's table and not done again, and the rest are.
    """

    def body(db: Database, client: EliClient) -> None:
        done: list = []
        # What the run was asked for, written down first so that a restart can
        # ask again for the same thing (`jobs.resume`).
        db.merge_run_stats(run_id, {"opcje": {"refresh": refresh, "variant": variant}})
        carried = [e for e in (_stored_stats(db, resume_from).get("etapy") or [])
                   if isinstance(e, dict) and e.get("stan") in _FINISHED_STAGE]
        if carried:
            db.merge_run_stats(run_id, {"etapy": carried})
        # The act's own address, once `import_everything` has resolved it.
        # An import asked for by an address that stands for another act
        # stores the act under that one's, so looking the request up as written found
        # nothing and every progress line went out with no act on it.
        resolved = {"eli": reference}
        log = RunLog(db, run_id)
        log(f"Początek: {reference}" + (" (pliki pobierane od nowa)" if refresh else ""))
        if resume_from:
            log(f"Wznowienie po restarcie serwera (zadanie {resume_from}): "
                f"gotowe etapy, których nie powtarzam: "
                f"{', '.join(e.get('etykieta', '?') for e in carried) or 'brak'}", "warn")
        remaining = [n for n in stage_names()
                     if n not in {e.get("nazwa") for e in carried}]

        def on_stage(name: str, label: str) -> None:
            position = len(carried) + len(done) + 1
            log(f"Etap: {label} ({position}/{len(stage_names())})")
            db.update_run_progress(
                run_id, f"{label} ({position}/{len(stage_names())})",
                act_id=_act_id(db, resolved["eli"]))

        def on_result(stage) -> None:
            done.append(stage)
            log.stage(stage)
            # Written as each stage ends, not at the finish: a person watching
            # a two-hour import needs to see what is already on file.
            db.update_run_progress(
                run_id, f"{stage.label}: {stage.status}",
                act_id=_act_id(db, resolved["eli"]))
            db.merge_run_stats(run_id, {"etapy": carried + [s.as_dict() for s in done]})

        # `import_lock` is already held for the whole of this body - by the
        # thread waiting on this job's process - so taking it again deadlocks.
        result = import_everything(
            reference, client, db, on_stage=on_stage, on_result=on_result,
            on_resolved=lambda eli: resolved.update(eli=eli), refresh=refresh,
            **({"stages": remaining} if carried else {}))
        failed = result.failed
        if carried and not result.error:
            # The text the earlier stages stored counts: this run's own stages
            # may all have been the long ones that follow it.
            from ...full_import import registered
            text_stages = {st.name for st in registered() if st.text}
            if any(e.get("nazwa") in text_stages and e.get("stan") in ("ok", "uwagi")
                   for e in carried):
                result.carried_text = True
        log(result.error or ("Koniec: " + ("ok" if result.ok else "bez zapisanego tekstu")
                             + (f"; etapy nieudane: {', '.join(x.label for x in failed)}"
                                if failed else "")),
            "error" if result.error or failed else "info")
        # The status is `result.ok`, the same verdict the CLI exits on.  It
        # used to be the absence of `result.error` alone, which is set only
        # when the act could not be resolved or recorded at all - so a run
        # in which the API answered and not one text landed finished `ok`.
        db.finish_run(
            run_id, "ok" if result.ok else "error",
            act_id=result.act_id, eli=result.eli or None,
            error=result.error or (None if result.ok else _nothing_stored(result)),
            stats={
                **_variant_stats(variant),
                **result.figures(),
                # Named at the top level too, so the front page's run list can
                # say an import finished with holes in it.
                **({"etapy nieudane": [s.label for s in failed]} if failed else {}),
                "etapy": carried + [s.as_dict() for s in result.stages],
                "opcje": {"refresh": refresh, "variant": variant},
                "dziennik": log.lines,
            },
        )

    return body


def _nothing_stored(result) -> str:
    """Why a whole import that raised no error still finished as one.

    Said in words on the run, because the stage table beside it is all
    `pominięty` and red, and a reader has to be told that the sum of those
    is an act with nothing new to open - not left to add it up.
    """
    failed = ", ".join(s.label for s in result.failed)
    return ("Żaden etap nie zapisał tekstu aktu"
            + (f" — nieudane: {failed}." if failed else "."))


#: The target a from-scratch reload of the whole library claims.  Distinct
#: from `acts.reprocess.WHOLE_LIBRARY` (redo what an older script produced,
#: nothing fetched) and from `/sprawdz-eli`'s own "wszystkie akty" (reconcile
#: metadata, fetch nothing either): three different questions about the whole
#: collection, three different targets, so no two of them block or are
#: reported as one another.
RELOAD_LIBRARY = "wczytanie całej biblioteki od nowa"


def reload_all_body(settings: Settings, run_id: int, reference: str = "", *,
                    variant: str | None = None, refresh: bool = True,
                    resume_from: int | None = None,
                    elis: Sequence[str] | None = None,
                    stages: Sequence[str] | None = None,
                    reprocess: Sequence[str] | None = None,
                    force: bool = False):
    """Refetch every imported act's whole history from the API, act by act.

    What `import --refresh` does for one act, done here for the whole
    collection: every stage of `import_everything`, with `refresh=True` so a
    rendition republished at its own address is actually fetched again rather
    than served back out of the download cache.  That includes whatever a module
    reads from files of its own, which is what the button promises -
    "każdy plik pobrany od nowa" - and what this job did not do while
    `import_everything` read them from the cache whatever it was asked.

    `reference` is unused and present anyway - see `reprocess_all_body`'s
    docstring, which explains the same shape for the same reason: `jobs.worker`
    rebuilds every body from `(settings, run_id, reference, **options)`, and a
    sweep over the whole library names no single act.

    One act's failure does not stop the rest - `import_everything` already
    makes that promise stage by stage, and this makes it act by act too - and
    each act's own `reidentify` + `mark_in_force` happens inside
    `import_everything` itself, so nothing further is owed here once the loop
    ends.

    `refresh=False` is the update rather than the reload: the same sweep with
    the download cache honoured and the stages incremental, so an act with
    nothing new costs a few requests and the versions of an interval nothing
    touched are not built again.

    `resume_from` is a sweep that a restart of the server cut short
    (`jobs.resume`): the acts it had finished are carried over and not done
    again; the one it was in the middle of starts again from its first stage.

    `elis` narrows the sweep to the acts a person picked, and `stages` to the
    stages of `import_everything` they asked to go as far as - the plan made
    on the act list, which brings a few acts to one step rather than the whole
    library through every one.  `reprocess` names stages of
    `provenance.STAGES` to redo, after each act's import, wherever an older or
    unknown version of the program made them - what the plan promises for a
    step it shows as done by an older program.  All three are written into
    the run's options with the rest, so a resumed plan is the same plan.

    `force` redoes the `reprocess` stages for every act, not only where an older
    version of the program made them: the explicit "read again" a person asks
    for on the list, after the reader itself has changed in a way the stamps do
    not show (a new model, a dictionary).
    """

    def body(db: Database, client: EliClient) -> None:
        log = RunLog(db, run_id)
        options = {"refresh": refresh, "variant": variant,
                   **({"force": True} if force else {}),
                   **({"elis": list(elis)} if elis is not None else {}),
                   **({"stages": list(stages)} if stages is not None else {}),
                   **({"reprocess": list(reprocess)} if reprocess else {})}
        db.merge_run_stats(run_id, {"opcje": options})
        acts = db.list_acts()
        if elis is not None:
            # In the order they were picked, not the library's: the plan the
            # person saw listed them that way, and the run should follow it.
            by_eli = {a["eli"]: a for a in acts}
            acts = [by_eli[eli] for eli in dict.fromkeys(elis) if eli in by_eli]
        labels = dict(stage_labels())
        log(f"Początek: {len(acts)} aktów, "
            + ("pliki pobierane od nowa" if refresh else "tylko to, co nowe")
            + (f"; etapy: {', '.join(labels.get(n, (n, ''))[0] for n in stages)}"
               if stages is not None else ""))
        if not acts:
            db.finish_run(run_id, "ok", stats={**_variant_stats(variant),
                                               "note": "nie ma czego wczytywać"})
            return
        # The whole list up front, so the report can show the acts still to do
        # beside the ones done: a list that grows act by act says nothing
        # about how much is left, and a run cut short by a restart has to
        # carry the same plan into its continuation.
        db.merge_run_stats(run_id, {"plan": [
            {"akt": a["display_address"], "eli": a["eli"]} for a in acts]})
        done: list[dict] = [a for a in (_stored_stats(db, resume_from).get("akty") or [])
                            if isinstance(a, dict) and a.get("eli")]
        finished = {a["eli"] for a in done}
        failed = sum(1 for a in done if a.get("error")
                     or any(e.get("stan") == "error" for e in a.get("etapy") or []))
        if resume_from:
            log(f"Wznowienie po restarcie serwera (zadanie {resume_from}): "
                f"{len(finished)} aktów jest już gotowych i ich nie powtarzam", "warn")
            db.merge_run_stats(run_id, {"akty": done})
        for index, act in enumerate(acts, start=1):
            if act["eli"] in finished:
                continue
            prefix = f"{index}/{len(acts)} {act['display_address']}"
            db.update_run_progress(run_id, prefix, act_id=act["id"])

            def on_stage(_name: str, label: str, *, _prefix=prefix, _act_id=act["id"]) -> None:
                db.update_run_progress(run_id, f"{_prefix}: {label}", act_id=_act_id)

            log(f"[{prefix}] początek")
            began = time.monotonic()
            redone = []
            try:
                result = import_everything(
                    act["eli"], client, db, on_stage=on_stage,
                    on_result=lambda stage, _p=prefix: (
                        log.stage(stage) if stage.status != "ok" else
                        log(f"[{_p}] {stage.label}: ok ({stage.seconds:g} s)")),
                    refresh=refresh,
                    **({"stages": list(stages)} if stages is not None else {}))
                db.conn.commit()
                if reprocess and not result.error:
                    # What an older version of the program made, made again by
                    # today's - locally, from the files already held, and only the
                    # artefacts stamped otherwise.  After the import rather than
                    # before: the import may have just replaced some of them.
                    from ...reprocess import reprocess_act

                    redone = reprocess_act(
                        db, client, act["id"], stages=list(reprocess), only_stale=not force,
                        on_stage=on_stage,
                        on_result=lambda stage, _p=prefix: log(
                            f"[{_p}] przetworzenie ponowne — {stage.name}: {stage.status}",
                            "error" if stage.status == "error" else "info")).stages
                    db.conn.commit()
            except Exception as exc:  # noqa: BLE001 - one act must not end the sweep
                # An exception outside the stages' own guard (resolving the
                # act, a module's epilogue, the database) used to end the whole
                # sweep, and a resume began at the same act and died again.  It
                # is this act's failure now, and the next act is tried.  The
                # connection is unusable until rolled back (PostgreSQL refuses
                # every later statement of an aborted transaction).
                db.conn.rollback()
                result = FullResult(act["eli"], error=f"{type(exc).__name__}: {exc}")
            log(f"[{prefix}] koniec po {time.monotonic() - began:.0f} s"
                + (f"; błąd: {result.error}" if result.error else ""),
                "error" if result.error else "info")
            # Counted by the same verdict a single import finishes its run
            # with, plus any stage that failed on an act that is otherwise
            # fine - a sweep is read for which acts to look at again.  With
            # the stages narrowed the verdict "a text was stored" does not
            # apply (a plan without the text stage stores none by design), so
            # only an error or a failed stage counts there.
            if (result.error or result.failed
                    or (stages is None and not result.ok)
                    or any(s.status == "error" for s in redone)):
                failed += 1
            done.append({"akt": act["display_address"], "eli": act["eli"],
                         "sekundy": round(time.monotonic() - began, 1),
                         "etapy": [s.as_dict() for s in result.stages + list(redone)],
                         **({"error": result.error} if result.error else {})})
            # Written after every act, not at the end: a sweep killed halfway
            # has still done half the work, and the run must say which half.
            db.merge_run_stats(run_id, {"akty": done, "aktów z błędem": failed})
        log(f"Koniec: {len(acts)} aktów, z błędem: {failed}",
            "error" if failed else "info")
        db.finish_run(
            run_id, "ok", stats={**_variant_stats(variant), "akty": done,
                                 "plan": [{"akt": a["display_address"], "eli": a["eli"]}
                                          for a in acts],
                                 "aktów": len(acts), "aktów z błędem": failed,
                                 "opcje": options, "dziennik": log.lines})

    return body


def _remember_options(settings: Settings, run_id: int, options: dict) -> None:
    """Put the options a job was asked for on its row, ahead of the queue.

    Best effort: the body writes them again when it starts, so a database that
    cannot be reached here costs only the restart-while-queued case.
    """
    try:
        with Database(settings.database_url) as db:
            db.merge_run_stats(run_id, {"opcje": options})
            db.conn.commit()
    except Exception:  # noqa: BLE001
        pass


def start_reload_all_job(settings: Settings, run_id: int, *,
                         variant: str | None = None, refresh: bool = True,
                         resume_from: int | None = None,
                         elis: Sequence[str] | None = None,
                         stages: Sequence[str] | None = None,
                         reprocess: Sequence[str] | None = None,
                         force: bool = False) -> None:
    _remember_options(settings, run_id, {
        "refresh": refresh, "variant": variant,
        **({"force": True} if force else {}),
        **({"elis": list(elis)} if elis is not None else {}),
        **({"stages": list(stages)} if stages is not None else {}),
        **({"reprocess": list(reprocess)} if reprocess else {})})
    runner.start(settings, run_id, "wczytaj_wszystko", "",
                 {"variant": variant, "refresh": refresh,
                  **({"force": True} if force else {}),
                  **({"resume_from": resume_from} if resume_from else {}),
                  **({"elis": list(elis)} if elis is not None else {}),
                  **({"stages": list(stages)} if stages is not None else {}),
                  **({"reprocess": list(reprocess)} if reprocess else {})})


def start_full_import_job(
    settings: Settings, run_id: int, reference: str, *, refresh: bool = False,
    variant: str | None = None, options: Mapping[str, Any] | None = None,
    resume_from: int | None = None,
) -> None:
    """Start the whole import, and - if asked - what the modules queue after it.

    `options` are not options of the import: they are what the modules read
    from the form (`Module.import_options`), passed to `runner.follow_ups` and
    run as a follow-up in *this* process, on the lock of the module that owns
    it, as a run of its own - the module says why both of those matter.
    """
    # What the run was asked for is written now, not when the body begins: a
    # run that stood in the queue when the server restarted never reached its
    # body, had no options to be taken up with, and was dropped as "przerwano".
    _remember_options(settings, run_id, {"refresh": refresh, "variant": variant})
    runner.start(settings, run_id, "import", reference,
                 {"refresh": refresh, "variant": variant,
                  **({"resume_from": resume_from} if resume_from else {})},
                 after=runner.follow_ups(settings, reference, options))
