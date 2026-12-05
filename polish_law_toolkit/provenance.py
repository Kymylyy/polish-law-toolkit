"""Which script produced which artefact, and when that stops being today's.

For a long time this application versioned exactly one of the things it does
to an act.  `PARSER_VERSION` (`polish_law_toolkit/__init__.py`) says which reader turned
a PDF into provisions, it is recorded on every stored text, and the
`parser_freshness` check tells a person when the reader has moved on since.
The other stages - pairing provisions across versions, the checks themselves,
and whatever a module adds - left no trace of the code that produced their
results.  So a mispaired provision could not be told apart from a defect in
today's code: there was no way to ask whether the row was simply written by a
script that has since been fixed.

One constant per stage, each moving on its own.  Deliberately not one global
version: the reader changes often and the identity matcher rarely, and a single
number would mark the whole library stale every time either moved - which is
the same as marking nothing stale, because nobody can act on a signal that is
always on.

**Not knowing is recorded as not knowing.**  Every artefact written before its
stage had a constant carries no stamp, and a missing stamp means *unknown*, not
*current* and not *old*.  Nothing here, and nothing reading `STAGES`, may
quietly treat NULL as either - see `db.provenance.StageState.status`, where
`nieznana` takes precedence over `nieaktualna`, and the `wersja` filter in
`web.rendering`, which prints unknown as a phrase rather than as a number.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass

from . import PARSER_VERSION

#: How a provision is recognised as the same provision in the next version -
#: `identity.assign`.  Bumped when the same pair of versions would now be
#: paired differently: a changed scoring rule, a changed tie-break, a changed
#: notion of what counts as confident.  Recorded per version, because that is
#: where the pairing is stored.
IDENTITY_VERSION = "1.1.0"

#: What is asked of a stored text - the `verify` package.  The one constant
#: that works the other way round: bumped when a check would reach a *different
#: verdict* on unchanged data, which is precisely the change the others
#: exclude.  A new check, a changed threshold, a fixed false positive.
CHECKS_VERSION = "1.7.0"

#: Deliberately started at 1.0.0 rather than at `PARSER_VERSION`'s value.  These
#: are separate histories; a shared number would suggest they move together, and
#: the whole point of separate constants is that they do not.


@dataclass(frozen=True, slots=True)
class Stage:
    """One thing this application does to an act, and where it signs its work.

    `name` is the vocabulary the rest of the interface already uses for these
    artefacts (`full_import.stage_names()`, `jobs.labels.ALL`), so a stage here, a
    card on `/stan` and the job that redoes it are recognisably one thing
    rather than three tables to keep in step.

    `scope` says what one stamp covers - one stored text, or whatever a module
    stamps instead - which is what tells a reader whether "3 nieaktualne" means
    three versions or three of something else; `scope_forms` is its noun in the
    three Polish plural forms `words.plural` takes.
    """

    name: str
    label: str
    version: str
    #: Where the stamp is recorded.  `db.provenance` reads these rather than
    #: naming tables itself, so adding a stage does not add a query.
    table: str
    column: str
    #: The column joining `table` back to an act, so one act's stamps can be
    #: gathered without this module knowing each table's shape.
    act_column: str
    scope: str
    #: What it costs if this stage's artefacts were not made by today's code -
    #: the consequence alone, with no claim about *what* made them.  Whoever
    #: renders it supplies that half, because the two cases are different
    #: statements: `nieaktualna` knows the script was older, `nieznana` knows
    #: only that it cannot say.  Written first as "odczytano starszą
    #: gramatyką", which asserted the first over rows that were the second -
    #: the very confusion the stamps exist to end.
    #:
    #: Phrased about the stage rather than one artefact, because it is read
    #: once over all of them at once: forty versions, forty-one of something.
    note: str
    #: Which rows of `table` the stage is about, as a condition to append to a
    #: `WHERE` (`"AND ..."`).  The subset is the point: counting every row would
    #: report a stage as permanently unknown on account of rows it was never
    #: going to stamp - a signal that cannot go out, which is the same as no
    #: signal.
    where: str = ""
    scope_forms: tuple[str, str, str] = ()
    #: A question the interface asks before a re-run of this stage, where it is
    #: `destructive`: what would be lost, said before it is.
    confirm: str = ""
    #: Where it runs among everybody's stages - the core's and every module's
    #: (`Module.provenance_stages`).
    order: int = 0
    #: Whether a re-run can destroy something a person typed - see
    #: `DESTRUCTIVE`.
    destructive: bool = False


#: The core's stages: reading a PDF, pairing provisions across versions, and
#: the checks.  A module adds its own (`Module.provenance_stages`), and
#: `STAGES` puts the lot in the order `reprocess` runs them.
#:
#: A text some module built out of others has no file, so nothing parses it and
#: it carries its provisions' identity forward from the version it was built on
#: rather than reconciling it (`identity.chain.reidentify` skips them for that
#: reason).  A superseded tekst ujednolicony is kept read-only, under whichever
#: parser read it; counting it would hold every stage at "stale" for as long as
#: the archive exists, over rows nothing will ever re-stamp.
_LIVE = "AND kind IS DISTINCT FROM 'unified_archive'"

CORE_STAGES: tuple[Stage, ...] = (
    Stage(
        name="tekst",
        label="Odczyt PDF",
        version=PARSER_VERSION,
        table="act_texts",
        column="parser_version",
        act_column="act_id",
        scope="wersja", scope_forms=("wersja", "wersje", "wersji"),
        where=_LIVE + " AND source_format IS DISTINCT FROM 'derived'",
        note="różnice w kontrolach mogą być śladem tego odczytu, a nie tych "
             "plików",
        order=10,
    ),
    Stage(
        name="tozsamosc",
        label="Tożsamość jednostek",
        version=IDENTITY_VERSION,
        table="act_texts",
        column="identity_version",
        act_column="act_id",
        scope="wersja", scope_forms=("wersja", "wersje", "wersji"),
        where=_LIVE + " AND source_format IS DISTINCT FROM 'derived'",
        note="historia przepisu może się urywać tam, gdzie dziś by nie urwała",
        order=40,
    ),
    Stage(
        name="kontrola",
        label="Kontrole",
        version=CHECKS_VERSION,
        table="act_texts",
        column="checks_version",
        act_column="act_id",
        scope="wersja", scope_forms=("wersja", "wersje", "wersji"),
        where=_LIVE,
        note="zestaw kontroli, który je wydał, mógł nie pytać o to, o co "
             "dzisiejszy pyta",
        order=60,
    ),
)


def _stages() -> dict[str, Stage]:
    from . import modules

    found = list(CORE_STAGES)
    for offered in modules.loaded("provenance_stages"):
        found.extend(offered)
    return {stage.name: stage for stage in sorted(found, key=lambda s: s.order)}


class _Stages(Mapping):
    """`STAGES`: every stage present, in order, asked of the registry on every
    use rather than once, because which modules are here is decided after
    this module is imported - and, under the test suite, more than once."""

    def __getitem__(self, name: str) -> Stage:
        return _stages()[name]

    def __iter__(self) -> Iterator[str]:
        return iter(_stages())

    def __len__(self) -> int:
        return len(_stages())


#: The stages, in the order `reprocess` runs them - each consumes what
#: the one before it produced, so the order is not a matter of taste.  Anything
#: that needs to enumerate stages reads this; nothing lists them by hand.
STAGES: Mapping[str, Stage] = _Stages()


def __getattr__(name: str):
    # `DESTRUCTIVE` and `DEFAULT_STAGES` depend on which modules are here,
    # like `STAGES`, so they are answered when asked (PEP 562).
    #
    # `DESTRUCTIVE`: the stages whose re-run can destroy something a person
    # typed - a module's re-read of what people have settled, say.  Excluded
    # from every default, and opted into explicitly - see `reprocess` and the
    # `confirm` on the card that starts it.
    if name == "DESTRUCTIVE":
        return frozenset(n for n, stage in _stages().items() if stage.destructive)
    # `DEFAULT_STAGES`: what is run when nobody says which stages - everything
    # the re-run cannot lose anything by doing.
    if name == "DEFAULT_STAGES":
        return tuple(n for n, stage in _stages().items() if not stage.destructive)
    raise AttributeError(name)


#: How a missing stamp is said, everywhere it is said.  One phrase, because
#: "—", "?" and "brak" were three different ways of not answering the question
#: and a reader could tell none of them from "nothing to report".
UNKNOWN_VERSION = "nieznana wersja programu"


def stage_order(names: object) -> tuple[str, ...]:
    """Those stage names, in the order the stages must run.

    Callers collect stages from a form post, a repeated `--stage` flag or a
    set operation, none of which preserve an order, and running `kontrola`
    before `tekst` would check what is about to be replaced.
    """
    wanted = set(names) if not isinstance(names, str) else {names}
    return tuple(name for name in STAGES if name in wanted)


def current(stage: str) -> str:
    """Today's version of that stage."""
    return STAGES[stage].version


def is_stale(stage: str, recorded: str | None) -> bool:
    """Whether an artefact stamped `recorded` was made by something else.

    NULL counts as stale - an unstamped artefact is one we cannot vouch for,
    so a re-run is right to include it - but the *reason* is not staleness and
    must not be reported as such.  `db.provenance` keeps the two apart; this
    answers only the question "does it need doing again".
    """
    return recorded is None or recorded != STAGES[stage].version


#: How a stage's `note` is introduced, by what is known about its artefacts.
#: Two sentences and not one, because they are two different statements: the
#: first says the script was older, the second says only that we cannot tell -
#: and a page that made the first claim over rows that were the second would
#: be asserting exactly the knowledge these stamps exist to stop us faking.
STATUS_LEAD: dict[str, str] = {
    "nieaktualna": "Zapisano starszą wersją programu",
    "nieznana": "Nie wiadomo, która wersja programu to zapisała",
}


def consequence(status: str, note: str) -> str:
    """One sentence: what is known about the provenance, and what it costs."""
    lead = STATUS_LEAD.get(status)
    return f"{lead} — {note}." if lead else ""
