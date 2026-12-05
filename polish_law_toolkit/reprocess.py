"""Doing again what an older script already did once.

Every stage of this application writes over what it wrote last time, so
"process it again" has always been possible - by running several commands in
the right order and knowing what that order is.  What was missing is the reason to:
until `provenance` there was no record of which script produced an artefact, so
a person looking at a wrong provision could not tell a defect in today's code
from the residue of code fixed months ago, and the only honest answer was to
rebuild everything and see.

So this is the other half of the stamps: one entry point that reads what each
stage is stamped with, redoes the stages that are not today's, and says what it
did.  `--only-stale` is the form that matters - it turns "rebuild the library,
it will take the weekend" into "rebuild the things that need it".

**Order is not a matter of taste.**  Each stage consumes what the one before it
produced: re-reading the PDFs invalidates the pairings, and checking anything
before it has been rebuilt checks what is about to be replaced.  The order is
`provenance.STAGES`' own, and `stage_order` is what callers pass their stage
names through rather than trusting a form post or a set.

**One act at a time, committed as it goes.**  Not an aesthetic choice: the
library is a gigabyte of provisions and the machine this runs on has about one
of memory to spare, so a sweep that accumulated results and wrote them at the
end would not finish.  It also means a run killed halfway leaves every act it
finished finished, rather than nothing.

**The stages are the core's and the modules'.**  Reading the PDFs again,
matching provisions across versions and asking the checks are the core's;
a module offers its own (`Module.reprocess_stages`), and a stage whose module
is absent is not run.

**Redoing a stage can destroy work.**  A stage that carries a person's verdicts
across by a literal wording loses one the new reading words differently.  Such
a stage is in `provenance.DESTRUCTIVE`, excluded from every default, and what
it costs is counted here (`FullResult.figures()['stracone rozstrzygnięcia']`)
rather than left to be noticed later.
"""

from __future__ import annotations

import json
from typing import Any, Callable, Sequence

from dataclasses import dataclass

from . import modules
from .eli_client import EliClient, cached_under
from .full_import import FullResult, StageResult
from .ids import parse_act_id
from .kinds import has_file
from . import provenance
from .provenance import STAGES, stage_order
from .words import plural

@dataclass(frozen=True)
class RedoStage:
    """One stage, done again: what it costs, and the code that does it.

    The core redoes what it owns - reading the stored PDFs again, matching the
    provisions across versions, asking the checks - and a module offers the
    rest (`Module.reprocess_stages`).  A stage whose module is absent is
    simply not run.  The order is `provenance.STAGES`' own.
    """

    name: str
    #: Roughly what redoing it costs, for a dry run and a progress line.
    #: Not the same words as the import's: a fetching stage downloads PDFs,
    #: redoing it re-reads the ones already on disk.
    work: str
    #: `run(db, client, act, act_id, *, refresh, metadata, only_text_id)`
    #: -> `StageResult`.  Raising is the caller's to handle.
    run: Callable[..., StageResult]
    #: A stage about the whole act cannot be narrowed to one stored text, and
    #: says so rather than quietly doing nothing.
    act_wide: bool = False
    #: For a destructive stage: how many of a person's verdicts it could cost,
    #: counted before and after so the loss is said on the run.
    kept: Callable[[Any, int], int] | None = None
    #: What to say when `kept` fell by `lost`.
    lost_note: Callable[[int], str] | None = None


def registered() -> dict[str, RedoStage]:
    """Every stage that can be redone here: the core's and the modules'."""
    found = {stage.name: stage for stage in _CORE}
    for offered in modules.loaded("reprocess_stages"):
        for stage in offered:
            found[stage.name] = stage
    return found


def stage_work() -> dict[str, str]:
    """What redoing each stage costs, by name."""
    return {name: stage.work for name, stage in registered().items()}


def stale_stages(db, act_id: int) -> tuple[str, ...]:
    """Which stages hold something today's scripts would not have written.

    Unknown counts: an artefact we cannot vouch for is one a re-run is right to
    replace.  The *reason* is not staleness, and `db.stage_versions` keeps the
    two apart for whoever has to read the answer - this only decides what to do.
    """
    return tuple(s.stage for s in db.stage_versions(act_id) if s.needs_rerun)


def reprocess_act(
    db,
    client: EliClient,
    act_id: int,
    *,
    stages: Sequence[str] | None = None,
    only_stale: bool = False,
    dry_run: bool = False,
    refresh: bool = False,
    only_text_id: int | None = None,
    on_stage: Callable[[str, str], None] | None = None,
    on_result: Callable[[StageResult], None] | None = None,
) -> FullResult:
    """Redo the named stages for one act, oldest artefact first.

    Reports through `full.FullResult`, the same shape a whole import reports
    through, so the import page's stage table renders a re-run without knowing
    one from the other.

    `dry_run` runs nothing and records what each stage would have done, which
    is how the destructive stage gets to state its price before anybody pays
    it.  `on_stage(name, label)` is called as each begins and `on_result` as
    each ends, for a progress line.

    `only_text_id` narrows the three per-version stages - `tekst`, `tozsamosc`
    and `kontrola` - to that one stored edition, which is what a "przeczytaj
    plik od nowa" button on one row of a list of versions asks for.  The
    others are act-wide by construction, so they cannot honestly be narrowed to
    one row.  Asked for one anyway, they are recorded as `pominięty` with the reason, because
    a stage that quietly did nothing is worse than one that says it did not.
    """
    act = db.get_act_by_id(act_id)
    result = FullResult(requested=act["eli"] if act else str(act_id))
    if act is None:
        result.error = "Nie ma takiego aktu w bazie."
        return result
    result.eli = act["eli"]
    result.act_id = act_id

    runners = registered()
    # Only the stages this installation can redo: a stage whose module is
    # absent has nothing on file to redo either, and listing it as skipped
    # on every run would be noise about a part of the program that is not here.
    if stages is None:
        stages = provenance.DEFAULT_STAGES
    asked = [name for name in stage_order(stages) if name in runners]
    # Skipped stages are recorded rather than dropped, and recorded *in place*:
    # "I looked and there was nothing to do" and "I never looked at this stage"
    # are different answers, and a report that shows only the second - or shows
    # the skips bunched at the top, out of the order the stages run in - is one
    # nobody can read against what actually happened.
    fresh = (set(asked) - set(stale_stages(db, act_id))) if only_stale else set()
    wanted = [name for name in asked if name not in fresh]

    if dry_run:
        for name in asked:
            _finish(result, on_result, StageResult(
                name, "pominięty",
                _skipped_note(name) if name in fresh
                else _would_do_note(db, act_id, runners[name])))
        return result

    # What a person decided that a destructive stage could cost, counted
    # before it runs and again after, so the loss is said on the run.
    kept_before = {name: runners[name].kept(db, act_id) for name in wanted
                   if name in provenance.DESTRUCTIVE and runners[name].kept is not None}

    # The act's stored metadata, which some stages need and none should fetch
    # for itself.
    metadata = json.loads(act["metadata_json"] or "{}")

    for name in asked:
        if name in fresh:
            _finish(result, on_result,
                    StageResult(name, "pominięty", _skipped_note(name)))
            continue
        if on_stage:
            on_stage(name, STAGES[name].label)
        runner = runners[name]
        try:
            if only_text_id is not None and runner.act_wide:
                stage = StageResult(name, "pominięty", _ACT_WIDE)
            else:
                stage = runner.run(db, client, act, act_id, refresh=refresh,
                                   metadata=metadata, only_text_id=only_text_id)
        except Exception as exc:                  # noqa: BLE001 - reported, not raised
            # One stage failing must not cost the others, exactly as in
            # `import_everything`: an act whose one stage cannot be
            # done is still an act worth re-reading the PDFs of.
            #
            # Rolled back, which SQLite did not need: it let the failed stage's
            # earlier writes be committed by the `commit` below, and PostgreSQL
            # would not accept a commit - nor the next stage's first statement -
            # on a transaction a failed statement had aborted.  What a stage
            # wrote before it failed is therefore not kept, which is the safer
            # of the two: it is a half-finished result.
            db.conn.rollback()
            stage = StageResult(name, "error", f"{type(exc).__name__}: {exc}")
        db.conn.commit()
        _finish(result, on_result, stage)

    for name, before in kept_before.items():
        lost = before - runners[name].kept(db, act_id)
        if lost > 0 and runners[name].lost_note is not None:
            # Said on the run itself, not only in a log: the verdicts are gone
            # and nothing else in the application will ever mention it.
            result.stages.append(StageResult(
                name, "uwagi", runners[name].lost_note(lost),
                {"stracone rozstrzygnięcia": lost}))
    return result


def _skipped_note(stage: str) -> str:
    """Why a stage was passed over: it already carries today's version."""
    return (f"{STAGES[stage].label}: aktualne (wersja programu "
            f"{STAGES[stage].version})")


def _would_do_note(db, act_id: int, runner: RedoStage) -> str:
    """What a stage would do, and - for the one that can - what it would cost."""
    note = f"{STAGES[runner.name].label} — {runner.work}"
    if runner.name in provenance.DESTRUCTIVE and runner.kept is not None:
        settled = runner.kept(db, act_id)
        note += (f"; może unieważnić "
                 f"{plural(settled, 'rozstrzygnięcie', 'rozstrzygnięcia', 'rozstrzygnięć')}"
                 if settled else "; nie ma rozstrzygnięć do stracenia")
    return note


def _finish(result: FullResult, on_result, stage: StageResult) -> None:
    result.stages.append(stage)
    if on_result:
        on_result(stage)


#: What a stage says when it was asked to redo one version and cannot.
_ACT_WIDE = ("Ten etap dotyczy całego aktu — a zlecono go dla jednej wersji. "
             "Nie da się go zawęzić do jednej wersji.")


def _identity(db, client, act, act_id, *, refresh, metadata,
              only_text_id: int | None = None) -> StageResult:
    """Match every provision across versions again."""
    from .identity.chain import reidentify, reidentify_one

    # `every=True`: this is "do the matching again", not "repair a broken
    # chain".  A version whose predecessor pointer is sound was matched
    # correctly under whatever rule was current then, and if the rule has
    # moved on, that pairing is precisely what wants redoing.  See
    # `chain.reidentify`.
    if only_text_id is not None:
        assignments = reidentify_one(db, act_id, only_text_id)
    else:
        assignments = reidentify(db, act_id, every=True)
    return StageResult(
        "tozsamosc", "ok" if assignments else "pominięty",
        "" if assignments else "Nie ma wersji do rozeznania.",
        {"wersji rozeznanych": len(assignments)})


def _stored_metadata(act) -> dict | None:
    """The metadata kept on the act, or None when there is none to use."""
    import json

    try:
        raw = act["metadata_json"]
    except (KeyError, IndexError):
        return None
    try:
        stored = json.loads(raw) if raw else None
    except (TypeError, ValueError):
        return None
    return stored if isinstance(stored, dict) and stored.get("ELI") else None


def _reparse_texts(db, client, act, act_id, *, refresh: bool, metadata=None,
                   only_text_id: int | None = None) -> StageResult:
    """Read every stored PDF again, oldest version first.

    The body `cmd_reparse` used to hold, moved here so the command, the web job
    and the library-wide sweep are one piece of code rather than three that
    have to be kept in step - the mistake `cmd_history` and `start_history_job`
    made, recorded in `full_import`'s own docstring.

    Oldest first because each version's provisions are reconciled against the
    one before it: a predecessor must already be rebuilt before its successor
    is.  Nothing is downloaded unless `refresh` is given or a PDF has gone
    missing from the cache.

    `only_text_id` narrows it to one stored edition.  A derived version has no
    file to read, so asking for one is refused by name rather than silently
    doing nothing - a page a minute out of date can post any id at all.
    """
    from .graph import import_act

    act_ref = parse_act_id(act["eli"])
    texts = [t for t in db.get_texts(act_id)
             if t["file_name"] and has_file(t)]
    if only_text_id is not None:
        texts = [t for t in texts if t["id"] == only_text_id]
        if not texts:
            return StageResult(
                "tekst", "pominięty",
                "Ta wersja nie ma pliku do odczytania — nie czyta się jej "
                "z PDF-a.")
    if not texts:
        return StageResult("tekst", "pominięty", "Nie ma zapisanego tekstu do odczytu.")
    texts.sort(key=lambda t: (t["valid_from"] or "", t["id"]))

    # "Nothing is downloaded unless `refresh` is given": the act's metadata is
    # the one thing this used to ask the API for every time, so with the
    # network down (or the API refusing) the whole stage failed over PDFs that
    # were all on disk.  The copy kept on the act is used unless the caller
    # asked to fetch afresh or has none.
    metadata = _stored_metadata(act) if not refresh else None
    if metadata is None:
        metadata = client.act_metadata(act_ref)
        # Also brings `act_references` up to date.
        db.refresh_metadata(act_id, metadata)
        db.conn.commit()

    failed: list[str] = []
    for text in texts:
        # A placed version (`kind` set) was fetched under the address of the
        # publication it came from but stored against the act's metadata; a
        # plain rendition was fetched under the act's own.  A text held with
        # no date belongs with the first (`kinds.UNDATED_KIND`): re-read as a
        # plain rendition its address resolved to the act it was published
        # for, so the act's *own* file of that type was read and stored in
        # its stead.
        version = modules.placement_of(text)
        placed = version is not None
        state = import_act(
            modules.source_act(text, act_ref).eli, client, db,
            text_type=text["text_type"],
            attach_to=metadata if placed else None,
            version=version, refresh=refresh,
            # Whichever text the act opened at before, it opens at after.
            # Left to the placement, every plain rendition re-read here
            # became the primary text - the last one read winning, which
            # was as often as not a candidate for the act's first text that an import had parked - and every dated version lost
            # the flag `mark_in_force` had given it.
            primary=bool(text["is_primary"]))
        if state.get("error"):
            label = text["valid_from"] or text["file_name"]
            failed.append(f"{label}: {state['error']}")

    return StageResult(
        "tekst",
        "error" if len(failed) == len(texts) else "uwagi" if failed else "ok",
        "; ".join(failed)[:500],
        {"wersji odczytanych": len(texts) - len(failed),
         "wersji łącznie": len(texts)})


def _recheck(db, client, act, act_id: int, *, refresh: bool = False, metadata=None,
             only_text_id: int | None = None) -> StageResult:
    """Ask every check of every version again, from the files already on disk.

    Both kinds of version, and that is not a detail.  One without a file is
    checked structurally, by the module that built it, having no file to be set
    beside; the others are checked against their own PDF, read out of the
    download cache.

    The first draft of this did only the versions without a file, on the
    reasoning that re-reading a PDF is the `tekst` stage's job.  That left the
    stage unable ever to finish: an act's official texts would keep no check stamp,
    `--only-stale` would keep selecting `kontrola`, and the staleness signal
    would be permanently on - which is exactly the uselessness that having six
    constants instead of one was meant to avoid.  A signal that cannot go out
    is not a signal.

    Nothing is downloaded.  A version whose PDF has gone from the cache is
    counted and named rather than fetched: the stage is "ask the questions
    again", and fetching is a different decision with a different cost.
    """
    from .pdf import extract_document
    from .graph import read_source_lines
    from .verify import verify_against_history, verify_corrections, verify_text
    from .eli_client import TextRendition
    from .visual.run import record as record_visual

    approved = db.approved_fingerprints(act_id)
    act_ref = parse_act_id(act["eli"])
    checked = 0
    unreadable: list[str] = []

    for text in db.get_texts(act_id):
        if only_text_id is not None and text["id"] != only_text_id:
            continue
        if not has_file(text):
            # Built by a module, which knows what can still be asked of it.
            report = modules.fileless_report(db, text, approved)
            if report is None:
                continue
        elif not text["file_name"]:
            continue
        else:
            # `cached`, not `download(refresh=False)`: the latter fetches
            # whatever the cache no longer holds, which is exactly the file
            # this stage promises to name rather than go and get.
            try:
                held = client.cached(
                    cached_under(text, act_ref),
                    TextRendition(text["text_type"], text["file_name"],
                                  text["source_url"]))
                if held is None:
                    unreadable.append(f"{text['file_name']}: brak pliku w cache")
                    continue
                # Narrowed as the import narrowed it - see `graph.extract`.
                document = extract_document(held[0], position=(
                    act["position"] if text["text_type"] in ("O", "I") else None))
            except Exception as exc:          # noqa: BLE001 - named, not raised
                unreadable.append(f"{text['file_name']}: {exc}")
                continue
            report = verify_text(
                document, db.get_units(text["id"]),
                stats=json.loads(text["stats_json"] or "{}"),
                source_lines=read_source_lines(db, text["id"]),
                footnote_numbers=[f["number"] for f in db.get_footnotes(text["id"])],
                footnotes=db.get_footnotes(text["id"]),
                margin_notes=[m["text"] for m in db.get_margin_notes(text["id"])],
                page_count=text["page_count"],
                approved=approved,
                rejected=db.rejected_fingerprints(act_id),
                parser_version=text["parser_version"],
                basis_note=text["basis_note"],
                own_eli=act["eli"],
                as_original=text["kind"] == "original",
                pdf_bytes=held[0],
                title=act["title"])
            db.replace_diffs(act_id, text["id"], report.differences)
        report.checks.extend(verify_against_history(db, act_id, text["id"], report.checks))
        report.checks.extend(verify_corrections(db, act_id, text))
        db.replace_checks(act_id, text["id"], report)
        if has_file(text):
            # Soft and BETA; a failure costs this text its visual check only.
            # Committed first: `record_visual` commits as it reads each page
            # (what Tesseract read is kept at once), which would otherwise end
            # the transaction this stage has been writing in, half done.
            db.conn.commit()
            record_visual(db, text["id"], held[0], document)
        checked += 1

    if not checked and not unreadable:
        return StageResult("kontrola", "pominięty", "Nie ma czego sprawdzić.")
    return StageResult(
        "kontrola", "uwagi" if unreadable else "ok",
        "; ".join(unreadable)[:500],
        {"wersji sprawdzonych": checked,
         **({"wersji bez pliku w cache": len(unreadable)} if unreadable else {})})


#: What the core itself redoes; a module adds its own through `registered`.
_CORE: tuple[RedoStage, ...] = (
    RedoStage("tekst", "czyta PDF-y z dysku jeszcze raz, jeden na wersję", _reparse_texts),
    RedoStage("tozsamosc", "paruje przepisy między wersjami od nowa", _identity),
    RedoStage("kontrola", "zadaje wszystkie kontrole jeszcze raz", _recheck),
)
