"""Keeping the identity chain in step with the dated versions.

`assign_nodes` reconciles a version against whatever its predecessor was *at
import time*.  Import them in order and that predecessor is always the right
one.  Import them out of order - an older text fetched after newer
ones already exist, or a middle version re-imported - and it is not: every
later version's node ids are still pointing at a predecessor that is no longer
its predecessor in the series.  Nothing about that raises an error.  It just
quietly misattributes history, which is exactly the class of mistake this
module exists to catch and repair.
"""

from __future__ import annotations

from typing import Any, Callable, Mapping

from .assign import Assignment, assign_nodes
from .dated import UNIFIED_TEXT_TYPE, base_intervals, dated_versions


def expected_predecessor(db, act_id: int, text_id: int) -> int | None:
    """The version immediately before this one among the dated versions, right now.

    The same rule an import applies when it first reconciles a version, but
    computed fresh against the versions as they stand today - so a check run
    after other versions have arrived, in whatever order, always compares
    against the truth rather than against what was true when this version was
    written.

    A derived version counts as a predecessor on purpose.  It carries the
    nodes of the base it was built from plus a fresh node for every provision
    a change created, and the next published text has to inherit *those*
    - reconciled against the base alone, a provision inserted in between
    would be minted again there and its history would break at every
    published text.  The price is that rebuilding the derived span (which
    deletes and recreates it) leaves the text after it reconciled against a
    version that no longer exists, so every job that rebuilds a span runs
    `reidentify` afterwards.
    """
    texts = {row["id"]: row for row in db.get_texts(act_id)}
    this = texts.get(text_id)
    placed = [row for row in dated_versions(texts.values()) if row["id"] != text_id]
    if not placed:
        return None
    if this is not None and this["valid_from"]:
        # Strictly before.  A derived version dated on this text's own day was
        # built *on* it - a change biting that day belongs to the interval the
        # text opens - so taking it for the predecessor would reconcile the
        # text against its own output.
        earlier = [row for row in placed if row["valid_from"] < this["valid_from"]]
        return earlier[-1]["id"] if earlier else None
    return placed[-1]["id"]


def stale_versions(db, act_id: int) -> list[tuple[Mapping[str, Any], int | None]]:
    """Base texts and the tekst ujednolicony, reconciled against a
    predecessor they no longer have.

    Oldest first, since a repair has to run in that order for it to propagate
    correctly - fixing a version's identity changes the node ids its own
    successor should have inherited.  The tekst ujednolicony has no date of
    its own, so `dated_versions` never returns it, and it always sorts last here
    - it stands for the act *now*, later than any dated version this holds.
    It is still reconciled against the dated versions at import time exactly
    like a base text is (see `graph._preceding_units`), so a later import that
    changes what the newest dated version is can leave it stale the same
    way: without this it was invisible both to the `chain` check, which still
    told it to "run `reidentify`", and to `reidentify` itself, which never
    looked at it.
    """
    texts = db.get_texts(act_id)
    base = base_intervals(texts)
    # A rendition not placed among the dated versions is exactly what `kind`
    # being unset means (see the comment on `act_texts.kind` in the schema).
    # And `U` only, the way `db.unified_text` reads it: a `T` with `kind`
    # unset is a candidate read and parked, and taking it for the current text
    # re-reconciled it against the newest dated version on every pass.
    unified = [row for row in texts
               if row["kind"] is None and row["text_type"] == UNIFIED_TEXT_TYPE]
    stale = []
    for row in base + unified:
        expected = expected_predecessor(db, act_id, row["id"])
        if row["identified_against"] != expected:
            stale.append((row, expected))
    return stale


def _every_version(db, act_id: int) -> list[tuple[Mapping[str, Any], Any]]:
    """Every version the identity stage is about, oldest first.

    `stale_versions` picks the same set and then keeps only those whose
    recorded predecessor disagrees with the expected one; this keeps all of
    them, paired with the predecessor each should be matched against.
    """
    texts = db.get_texts(act_id)
    rows = [row for row in base_intervals(texts)] + [
        row for row in texts
        if row["kind"] is None and row["text_type"] == UNIFIED_TEXT_TYPE]
    return [(row, expected_predecessor(db, act_id, row["id"])) for row in rows]


def reidentify_one(db, act_id: int, text_id: int) -> list[Assignment]:
    """Re-pair the provisions of one version against its predecessor.

    The body of `reidentify`'s loop, for the one caller that wants a single
    row: `reprocess_act(only_text_id=...)`, behind the "przeczytaj plik od
    nowa" button on one line of a list of versions.  Kept beside it rather than
    inlined there, so the two cannot come to disagree about what re-pairing
    one version means.

    A derived version is not re-paired here for the same reason `reidentify`
    walks past it: it carries identity forward from the official text it was
    built on rather than reconciling it, and the way to redo that is to
    rebuild the span.
    """
    row = next((t for t in db.get_texts(act_id) if t["id"] == text_id), None)
    if row is None or row["source_format"] == "derived":
        return []
    expected = expected_predecessor(db, act_id, text_id)
    previous_units = db.get_units(expected) if expected is not None else None
    with db.conn:
        return [assign_nodes(db, act_id, text_id, db.get_units(text_id),
                             previous_units, expected)]


def reidentify(
    db, act_id: int, *, every: bool = False,
    on_each: Callable[[Mapping[str, Any], Assignment], None] | None = None,
) -> list[Assignment]:
    """Re-reconcile every official version whose identity chain has gone stale.

    Walks the versions oldest first, so a repair at one version is in place
    before its successor is checked - a version whose predecessor was just
    corrected may itself now be stale, and this catches that without a second
    pass.  Derived versions are skipped: they carry identity forward from the
    official version they were built on rather than reconciling it, so a stale
    chain among the official texts is repaired here and the derived spans
    hanging off them are rebuilt separately, with `derive`.

    `every` re-pairs the sound ones too, which is a different operation asked
    for by `reprocess`: repairing a chain and redoing the matching are
    not the same thing.  A version whose predecessor pointer is the one it
    should be was matched *correctly*, under whatever rule was current when it
    was matched - and if that rule has since changed, the pairing it produced
    is exactly what wants doing again.  Without this the identity stage could
    never report itself current, so its staleness signal would be permanently
    on, which is the same as having none.
    """
    results: list[Assignment] = []
    #: Texts re-paired in this pass.  A successor identified against one of
    #: them inherited node ids that may no longer exist, so it is stale too
    #: even though its recorded predecessor is still the expected one.
    repaired: set[Any] = set()
    with db.conn:
        for row, expected in _every_version(db, act_id):
            if not every and row["identified_against"] == expected and expected not in repaired:
                continue
            previous_units = db.get_units(expected) if expected is not None else None
            assignment = assign_nodes(
                db, act_id, row["id"], db.get_units(row["id"]),
                previous_units, expected,
            )
            results.append(assignment)
            repaired.add(row["id"])
            if on_each:
                on_each(row, assignment)
    return results
