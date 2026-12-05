"""Redoing what an older script produced - one act, or the whole library.

Both jobs go through `reprocess.reprocess_act`, which is also what
`polish_law_toolkit reprocess` and `polish_law_toolkit reparse` call: three entry points, one
piece of code, so none of them can come to read a PDF differently from the
others.  `full_import`'s docstring records why that matters - `cmd_history`
and `start_history_job` were two copies of one operation and drifted.

The library-wide sweep claims a single run under a synthetic target rather
than one per act.  A per-act claim would collide with any ordinary import the
sweep is about to overtake, and `import_lock` is held for the whole body,
which serialises it against everything else anyway.  The cost of that, stated
where somebody will read it before pressing the button: nothing else runs until
it finishes.  It *can* be stopped - the queue page kills the process doing it -
and every act already committed stays, which is what the per-act
`merge_run_stats` below is for.

Each job is split in two: a `*_body` factory that builds the closure, and the
`start_*_job` that asks for it to be run.  They are apart because the process
that runs a job is no longer the process that asked for it - `jobs.worker`
rebuilds the body from `(name, run_id, reference, options)` in a child, so that
the job can be killed.  Nothing is pickled and no signature changed.
"""

from __future__ import annotations

from ...config import Settings
from ...db import Database
from ...eli_client import EliClient
from ... import provenance
from ...provenance import stage_order
from ...reprocess import reprocess_act
from .. import runner
from ..runner import _act_id, _variant_stats

#: The target every library-wide reprocess claims, so a second click finds the
#: first rather than starting a second sweep.  Deliberately not `/sprawdz-eli`'s
#: "wszystkie akty": a metadata sweep and a reprocess are different work and
#: neither should be reported as the other, nor block it.
WHOLE_LIBRARY = "przetwarzanie wszystkich aktów"


def _stages_from(variant: str) -> tuple[str, ...]:
    """Which stages a form asked for.

    `wszystko` means every stage the operation cannot lose anything by doing -
    which is every stage but those a module marks destructive
    (`provenance.DESTRUCTIVE`).  Naming one explicitly is the only way to get
    it, here and on the command line both: a re-read can replace what a person
    settled.
    """
    if variant in ("", "wszystko"):
        return provenance.DEFAULT_STAGES
    return stage_order({variant})


def reprocess_body(
    settings: Settings, run_id: int, reference: str, *, stage: str = "",
    only_stale: bool = False, refresh: bool = False, variant: str | None = None,
):
    """Redo one act's stages, stamping each with the script that did it."""

    def body(db: Database, client: EliClient) -> None:
        act_id = _act_id(db, reference)
        if act_id is None:
            db.finish_run(run_id, "error", stats=_variant_stats(variant),
                          error=f"{reference} nie został jeszcze zaimportowany.")
            return
        # Which stages were asked for, written before any of them runs.  A
        # reprocess can be one stage or all of them, and the run's `job` says
        # only "przetworz" - so without this, `jobs.aftermath` would mark every
        # stage this job *can* touch as torn when it was killed, including ones
        # nobody asked it to do.
        db.merge_run_stats(run_id, {"etapy zlecone": list(_stages_from(stage))})
        result = _one_act(db, client, run_id, act_id, _stages_from(stage),
                          only_stale=only_stale, refresh=refresh)
        db.finish_run(
            run_id, "error" if result.error else "ok", act_id=act_id,
            error=result.error or None,
            stats={**_variant_stats(variant), **result.figures()})

    return body


def start_reprocess_job(
    settings: Settings, run_id: int, reference: str, *, stage: str = "",
    only_stale: bool = False, refresh: bool = False, variant: str | None = None,
) -> None:
    runner.start(settings, run_id, "przetworz", reference,
                 {"stage": stage, "only_stale": only_stale, "refresh": refresh,
                  "variant": variant})


def reprocess_text_body(
    settings: Settings, run_id: int, reference: str, *, text_id: int,
    variant: str | None = None,
):
    """Read one stored edition again and recompute what hangs off it.

    The three per-version stages and no others: read the PDF (`tekst`), pair
    its provisions against the version before it (`tozsamosc`), ask the checks
    again (`kontrola`).  Nothing is fetched - the file is the one already in
    the download cache - and nothing outside this one version is touched.

    What a module's stages build is act-wide by construction and `reprocess_act` records them as `pominięty` with
    the reason rather than doing them quietly; this asks for none of them.
    """
    stages = ("tekst", "tozsamosc", "kontrola")

    def body(db: Database, client: EliClient) -> None:
        act_id = _act_id(db, reference)
        if act_id is None:
            db.finish_run(run_id, "error", stats=_variant_stats(variant),
                          error=f"{reference} nie został jeszcze zaimportowany.")
            return
        # Written before anything runs: the run's `job` says only
        # "przetworz_tekst", so without this `jobs.aftermath` would mark every
        # stage this job *can* touch as torn when it was killed.
        db.merge_run_stats(run_id, {"etapy zlecone": list(stages),
                                    "pozycja": str(text_id)})
        result = _one_act(db, client, run_id, act_id, stages,
                          only_stale=False, refresh=False, only_text_id=text_id)
        db.finish_run(
            run_id, "error" if result.error else "ok", act_id=act_id,
            error=result.error or None,
            stats={**_variant_stats(variant), "pozycja": str(text_id),
                   **result.figures()})

    return body


def start_reprocess_text_job(
    settings: Settings, run_id: int, reference: str, *, text_id: int,
    variant: str | None = None,
) -> None:
    runner.start(settings, run_id, "przetworz_tekst", reference,
                 {"text_id": text_id, "variant": variant})


def reprocess_all_body(
    settings: Settings, run_id: int, reference: str = "", *, stage: str = "",
    only_stale: bool = True, variant: str | None = None,
):
    # `reference` is unused and present anyway: `jobs.worker` rebuilds every
    # body from one shape, `(settings, run_id, reference, **options)`, and a
    # sweep over the whole library is the one job with no act to name.
    """Redo every imported act, act by act, committing as it goes.

    `only_stale` defaults to true here and nowhere else.  On one act, "do it
    again whatever it is stamped with" is a reasonable thing to ask for; across
    the library it is hours of rebuilding artefacts that already carry today's
    version, and the one operation this feature exists to make possible is the
    other one - redo what an older script produced, and only that.
    """

    def body(db: Database, client: EliClient) -> None:
        acts = db.list_acts()
        if not acts:
            db.finish_run(run_id, "ok", stats={**_variant_stats(variant),
                                               "note": "nie ma czego przetwarzać"})
            return
        stages = _stages_from(stage)
        db.merge_run_stats(run_id, {"etapy zlecone": list(stages)})
        done: list[dict] = []
        lost = 0
        failed = 0
        for index, act in enumerate(acts, start=1):
            db.update_run_progress(
                run_id, f"{index} z {len(acts)}: {act['display_address']}",
                act_id=act["id"])
            result = _one_act(db, client, run_id, act["id"], stages,
                              only_stale=only_stale, refresh=False,
                              prefix=f"{index}/{len(acts)} {act['display_address']}")
            lost += sum(int(s.figures.get("stracone rozstrzygnięcia", 0))
                        for s in result.stages)
            if result.error or result.failed:
                failed += 1
            done.append({"akt": act["display_address"],
                         "etapy": [s.as_dict() for s in result.stages]})
            # Written after every act, not at the end: a sweep killed halfway
            # has still done half the work, and the run must say which half.
            # Written on speculation once and literal now - the queue page can
            # kill this, and `jobs.aftermath` reads these figures back rather
            # than replacing them.
            db.merge_run_stats(run_id, {"akty": done, "aktów z błędem": failed,
                                        **({"stracone rozstrzygnięcia": lost}
                                           if lost else {})})
        db.finish_run(
            run_id, "ok", stats={**_variant_stats(variant), "akty": done,
                                 "aktów": len(acts), "aktów z błędem": failed,
                                 **({"stracone rozstrzygnięcia": lost} if lost else {})})

    return body


def start_reprocess_all_job(
    settings: Settings, run_id: int, *, stage: str = "", only_stale: bool = True,
    variant: str | None = None,
) -> None:
    runner.start(settings, run_id, "przetworz_wszystko", "",
                 {"stage": stage, "only_stale": only_stale, "variant": variant})


def _one_act(db, client, run_id: int, act_id: int, stages, *, only_stale: bool,
             refresh: bool, prefix: str = "", only_text_id: int | None = None):
    """One act's re-run, reporting each stage on the run as it begins."""
    def on_stage(_name: str, label: str) -> None:
        db.update_run_progress(
            run_id, f"{prefix}: {label}" if prefix else label, act_id=act_id)

    result = reprocess_act(db, client, act_id, stages=stages,
                           only_stale=only_stale, refresh=refresh,
                           only_text_id=only_text_id, on_stage=on_stage)
    db.conn.commit()
    return result
