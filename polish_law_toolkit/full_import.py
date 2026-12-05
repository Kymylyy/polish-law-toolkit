"""Importing an act whole: every stage, in one place, saying where it got to.

The application began as a way to fetch one text - the *tekst ujednolicony*,
the act as it reads today - and the import still worked that way long after the
job had changed: one rendition by default, with everything else behind separate
buttons a reader had to know to press.  So the ordinary outcome of importing an
act was an act that could not answer most of the questions the interface asks
of it, and nothing said so.

Here the whole thing is one operation with named stages.  Two properties matter
more than the list itself:

**The readable text comes first.**  `ujednolicony` is one PDF and about a minute; the stages a module adds can be one PDF each, which for a large act is hours.  Ordered this way the act is readable
almost immediately and fills in behind, instead of being unusable until the
longest stage finishes.

**A stage that fails does not end the import.**  Each records what it did and
the next one runs.  An act whose first text cannot be read is still worth having thirteen of the later ones; the old all-or-nothing arrangement threw those away and reported a failure.  What happened to each stage is stored on
the run (`import_runs.stats_json["etapy"]`), which is what lets the import page
say *where* it stands rather than only that it is running.

Both the CLI (`polish_law_toolkit import`) and the web job go through this, so the two
cannot drift apart the way `cmd_history` and `start_history_job` did.

**The stages are the modules'.**  This file is the running of an import, not
its contents: the order, the guard around each stage, the record of each, the
act's row before the stages that need one.  The stages themselves come from
the modules present (`Module.import_stages`) - the tekst ujednolicony from `unified`, the rest from whichever others are here - so an installation with only that imports an act as its current text and nothing else, and says so stage by stage like any other (docs/plan-modularyzacji.md, §5.1).
"""

from __future__ import annotations

import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator, Sequence

from . import modules
from .eli_client import EliClient


@dataclass(frozen=True)
class ImportStage:
    """One stage of the whole import, as a module offers it.

    `run(ctx)` does the work and reports through `ctx.finish(StageResult)`;
    raising is allowed and costs that stage only (see `guarded`).
    """

    name: str
    #: What the stage is called on screen, and roughly what it costs - kept
    #: beside the name rather than in a template, because the import page and
    #: the CLI both need them and neither should invent its own words.
    label: str
    cost: str
    #: Where it runs among every module's stages.  The readable text comes
    #: first; see the module docstring.
    order: int
    run: Callable[["ImportContext"], None]
    #: Whether this stage succeeding means the act now has a text to be read
    #: in - see `FullResult.ok`.
    text: bool = False
    #: Whether it needs the act's row to exist before it starts.  The act's own
    #: text creates that row as it is stored, so it does not; every stage that
    #: attaches something to an act does.
    needs_act: bool = True
    #: The field of the act's update form (`/aktualizuj`) that runs just this
    #: stage again, which the import report's "powtórz ten etap" button posts;
    #: the form's own name for the whole import when a stage has none.
    retry: str = "wszystko"


def registered() -> list[ImportStage]:
    """Every stage the modules present offer, in the order they run.

    A descriptor's entry names one `ImportStage` or a sequence of them.
    """
    found: list[ImportStage] = []
    for offered in modules.loaded("import_stages"):
        found.extend(offered if isinstance(offered, (list, tuple)) else [offered])
    return sorted(found, key=lambda stage: stage.order)


def stage_names() -> tuple[str, ...]:
    """The stages' names, in the order they run - the vocabulary the interface
    uses for the artefacts an act is assembled from, so a stage on the import
    page and a card on the page of what an act is made of are recognisably the same thing."""
    return tuple(stage.name for stage in registered())


def stage_retries() -> dict[str, str]:
    """The update-form field that repeats each stage, by stage name."""
    return {stage.name: stage.retry for stage in registered()}


def stage_labels() -> dict[str, tuple[str, str]]:
    """Each stage's name on screen and roughly what it costs."""
    return {stage.name: (stage.label, stage.cost) for stage in registered()}


#: A figure of a stage that ended `error` only because the source does not
#: publish what it asked for.  `FullResult.failed` leaves such a stage out.
ABSENT_AT_SOURCE = "brak u źródła"


@dataclass(slots=True)
class StageResult:
    """What one stage did, or why it did not."""

    name: str
    #: `ok` - it did what it set out to.  `uwagi` - it did, and the result
    #: carries findings a person should look at; the artefact is there and
    #: usable, so this is emphatically not a failure and does not count as
    #: one.  `error` - nothing was produced.  `pominięty` - there was nothing
    #: to do.
    status: str                     # ok | uwagi | error | pominięty
    note: str = ""
    figures: dict[str, Any] = field(default_factory=dict)
    #: How long the stage ran, set by `import_everything` from the moment it
    #: began; 0 for a result built outside it.
    seconds: float = 0.0

    @property
    def label(self) -> str:
        return stage_labels().get(self.name, (self.name, ""))[0]

    def as_dict(self) -> dict:
        return {"nazwa": self.name, "etykieta": self.label,
                "stan": self.status, "nota": self.note, "liczby": self.figures,
                "sekundy": self.seconds}


@dataclass(slots=True)
class FullResult:
    """One whole import, stage by stage."""

    requested: str
    eli: str = ""
    act_id: int | None = None
    stages: list[StageResult] = field(default_factory=list)
    error: str = ""
    #: Set by a resumed import (`jobs.acts.whole`) that inherited a stored text
    #: from the stages the interrupted run had already finished.
    carried_text: bool = False

    @property
    def ok(self) -> bool:
        """Whether the import left the act with a text it can be read in.

        Deliberately not "every stage succeeded": an act with thirteen of its
        fourteen published texts is a useful act, and calling that a failed
        import is how the old arrangement talked people out of importing.

        Nor "any stage succeeded", which is what this used to be.  `eli` succeeds whenever the API answers, and a stage that built nothing used to report `ok` all the same, so an act publishing no rendition came away with nothing to open and a green run.  The rule is that a stage marked `text`
        (`ImportStage.text`) stored
        a text - cleanly (`ok`) or with findings (`uwagi`, which holds the text
        all the same).  Metadata, or anything nothing was built from, is worth keeping but is not an act anybody can read.

        Only a whole import is judged this way.  `reprocess` reports
        through the same shape, and its callers go by `failed` instead: redoing
        the checks alone stores no text and is no failure for that.
        """
        text_stages = {stage.name for stage in registered() if stage.text}
        if self.carried_text and not self.error:
            return True
        return not self.error and any(
            s.name in text_stages and s.status in ("ok", "uwagi")
            for s in self.stages)

    @property
    def failed(self) -> list[StageResult]:
        return [s for s in self.stages
                if s.status == "error" and not s.figures.get(ABSENT_AT_SOURCE)]

    def figures(self) -> dict:
        return {"etapy": [s.as_dict() for s in self.stages]}


@dataclass
class ImportContext:
    """What a stage is handed: the act, already resolved, and the run so far."""

    act: Any                   # `ids.ActId` of the act being imported
    metadata: dict
    client: EliClient
    db: Any
    refresh: bool
    result: FullResult
    finish: Callable[[StageResult], None]

    def act_id(self) -> int | None:
        """The act's row, as it stands now."""
        row = self.db.get_act(self.act.eli)
        return int(row["id"]) if row else None


def import_everything(
    reference: str,
    client: EliClient,
    db,
    *,
    stages: Sequence[str] | None = None,
    on_stage: Callable[[str, str], None] | None = None,
    on_result: Callable[[StageResult], None] | None = None,
    on_resolved: Callable[[str], None] | None = None,
    refresh: bool = False,
) -> FullResult:
    """Import one act and everything the modules present can fetch of it.

    `stages` narrows the run to the named stages; by default every registered
    stage runs.  `on_stage(name, label)` is called as each begins, for a
    progress line; `on_result` as each ends; `on_resolved(eli)` once, as soon
    as the act's own address is known - which is not the address asked for when a module redirected it.  `refresh` bypasses the download cache
    for every PDF a stage fetches - see `EliClient.download`.
    """
    result = FullResult(requested=reference)
    try:
        act, metadata, _announced_from = modules.resolve_act(reference, client)
    except Exception as exc:                      # noqa: BLE001 - reported, not raised
        result.error = f"Nie udało się odczytać metadanych aktu: {exc}"
        return result
    result.eli = act.eli
    if on_resolved:
        on_resolved(act.eli)
    labels = stage_labels()

    began: dict[str, float] = {}

    def begin(name: str) -> None:
        began[name] = time.monotonic()
        if on_stage:
            on_stage(name, labels.get(name, (name, ""))[0])

    def finish(stage: StageResult) -> None:
        if stage.name in began:
            stage.seconds = round(time.monotonic() - began[stage.name], 1)
        result.stages.append(stage)
        if on_result:
            on_result(stage)

    ctx = ImportContext(act=act, metadata=metadata, client=client, db=db,
                        refresh=refresh, result=result, finish=finish)

    @contextmanager
    def guarded(name: str) -> Iterator[None]:
        """Run one stage so that raising costs that stage and nothing more.

        Every stage already *returns* its failures, and the promise in the
        module docstring - a stage that fails does not end the import - was
        kept only for those.  One that raised instead (pdfminer on a malformed
        file, a database locked past its timeout) took the import down with
        it: no later stage, no epilogue, and a traceback where the stage
        table should have been.  Now the exception is that stage's `error`.

        What the stage wrote before it fell over is rolled back rather than
        left for the next stage's commit to make permanent: it is a state
        nobody chose.  A stage that already reported itself is not reported
        twice - the exception then came from its bookkeeping, not its work.
        """
        begin(name)
        recorded = len(result.stages)
        try:
            yield
        except Exception as exc:                  # noqa: BLE001 - reported, not raised
            db.conn.rollback()
            if len(result.stages) == recorded:
                finish(StageResult(name, "error", f"{type(exc).__name__}: {exc}"))

    def ensure_act() -> bool:
        """The act's row, made from the metadata already in hand if no stage
        made it.  Without it, every stage that attaches something to the act
        has nothing to attach to - which is how an act publishing no `U`
        (DU/2026/191 offers only T/O/I) came away with nothing at all."""
        result.act_id = result.act_id or ctx.act_id()
        if result.act_id is None:
            with db.conn:
                result.act_id = db.upsert_act(metadata)
        return result.act_id is not None

    wanted = None if stages is None else set(stages)
    ensured = False
    for stage in registered():
        if stage.needs_act and not ensured:
            ensured = True
            if not ensure_act():
                result.error = ("Nie udało się zapisać aktu — żaden tekst nie został "
                                "wczytany, więc nie ma do czego dopisać reszty.")
                return result
        if wanted is not None and stage.name not in wanted:
            continue
        with guarded(stage.name):
            stage.run(ctx)
        if result.act_id is None:
            result.act_id = ctx.act_id()
    if not ensured and not ensure_act():
        result.error = ("Nie udało się zapisać aktu — żaden tekst nie został "
                        "wczytany, więc nie ma do czego dopisać reszty.")
        return result

    # What the modules do once every stage has run - repairing what several stages could each have disturbed, once rather than after each (`Module.import_epilogue`).
    for epilogue in modules.loaded("import_epilogue"):
        epilogue(ctx)
    db.conn.commit()
    return result
