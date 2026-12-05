"""The tekst ujednolicony, offered to whoever fetches the library in bulk.

A thin layer over what this module does for one act anyway - `jobs.fetch_one`
to take a text nobody has yet, `jobs.sweep` to look at the source again for one
we hold - with the two decisions a bulk fetch needs from it: which entries of
the source's listing are acts of this kind (`wants`), and whether an act is
held.  It adds no logic of its own to fetching and checking; the caller
(`Module.fetch_providers`) sees only the contract of `polish_law_toolkit.fetching`.
"""

from __future__ import annotations

from typing import Any, Mapping

from polish_law_toolkit.fetching import (ABSENT, CHANGED, FAILED, FETCHED, UNCHANGED, FetchContext,
                               FetchResult, Provider)
from polish_law_toolkit.modules import hooks
from polish_law_toolkit.modules.unified import find, jobs
from polish_law_toolkit.modules.unified.hooks import AFTER_FETCH

#: How the source's listing begins the status of an act that has a tekst
#: ujednolicony of its own ("posiada").  An act that merely *is covered by*
#: somebody else's text has another status ("objęty") and no `U` to fetch.
STATUS_HAS_TEXT = "akt posiada tekst"

#: An act of a kind the source lists but this module cannot read as an act in
#: its own right (a notice standing for another act, an international
#: agreement) is never wanted.
_OTHER_ACT_KINDS = tuple(kind for kind in find.ACT_KINDS if kind != "Ustawa")

#: Statutes first - the library people read - then the rest of the acts the
#: source keeps a current text for.
WAVE_STATUTES, WAVE_OTHER_ACTS = 1, 2
def wants(entry: Mapping[str, Any]) -> int | None:
    kind = entry.get("act_type")
    if not str(entry.get("status") or "").startswith(STATUS_HAS_TEXT):
        return None
    if kind == "Ustawa":
        return WAVE_STATUTES
    if kind in _OTHER_ACT_KINDS:
        return WAVE_OTHER_ACTS
    return None


#: A text an act holds that this module keeps: its tekst ujednolicony.
_HELD_TEXT = "t.act_id = a.id AND t.kind IS NULL AND t.text_type = 'U'"


def have(db, eli: str) -> bool:
    return db.conn.execute(
        f"SELECT 1 FROM acts a JOIN act_texts t ON {_HELD_TEXT} WHERE a.eli = %s LIMIT 1",
        (eli,)).fetchone() is not None


def fetch(ctx: FetchContext, eli: str) -> FetchResult:
    problem, stage = jobs.fetch_one(ctx.db, ctx.client, eli)
    if problem is not None:
        # The listing promised a text and the source has none: say so rather
        # than retry it for ever.
        if stage == "select_rendition":
            return FetchResult(ABSENT, problem)
        return FetchResult(FAILED, error=problem)
    # A module that fetches more of an act (its other texts) takes its turn here;
    # this one does not know which, and a failure of theirs is theirs to log.
    hooks.notify(AFTER_FETCH, db=ctx.db, client=ctx.client, settings=ctx.settings, eli=eli)
    return FetchResult(FETCHED)


def check_act(ctx: FetchContext, eli: str) -> FetchResult:
    """Look at the source again for an act we hold, and read what is new."""
    report = jobs.sweep(ctx.db, ctx.client, ctx.settings, [eli], run_id=ctx.run_id, pause=0)
    if report.failed:
        return FetchResult(FAILED, error=report.failed[0])
    if report.no_unified:
        return FetchResult(ABSENT)
    if report.read_failed:
        return FetchResult(FAILED, error=f"odczyt: {report.read_failed[0]}")
    if report.deferred:
        return FetchResult(CHANGED, "odczyt odłożony (brak pamięci)")
    if report.new or report.returned:
        return FetchResult(CHANGED)
    return FetchResult(UNCHANGED)


def held_elis(db) -> set[str]:
    return {row["eli"] for row in db.conn.execute(
        f"SELECT DISTINCT a.eli FROM acts a JOIN act_texts t ON {_HELD_TEXT}").fetchall()}


def favorite_set(db) -> set[str]:
    """`Module.favorites`: the acts marked for closer watching."""
    return db.unified_favorite_set()


PROVIDER = Provider(
    kind="unified-text",
    label="Tekst ujednolicony",
    wants=wants,
    have=have,
    fetch=fetch,
    check=check_act,
    favorites=lambda db: db.unified_favorite_set(),
    held_count=lambda db: len(held_elis(db)),
    mark_held_as_favorites=lambda db, source: db.favorite_all_held_unified(source),
    held=held_elis,
    # Metadata and the PDF; a first fetch may read the metadata a second time.
    requests_per_check=2,
    requests_per_fetch=3,
)
