"""The checks that ask whether the shape the words came across in can be right.

Every check in `content` asks whether the text made it.  These ask the question
that let a whole provision end up under the wrong parent while all nine of
those passed and the coverage read 100%.  Their findings are `Difference`s, so
they reach the review page, link into the source PDF and can be approved
exactly like any other - and `checks_from_diffs` answers them again from those
stored findings alone, without the PDF and without re-parsing anything.
"""

from __future__ import annotations

from typing import Any, Collection, Mapping, Sequence

from ..diffing import INDEPENDENT_KINDS, PARSER_CORRECTIONS, STRUCTURAL, Difference
from .content import _check_unit_match
from ..words import plural
from .labels import CHECK_LABELS
from .model import Check

#: What a structural check counts, declined: the bare number before a comma
#: ("3, wszystkie zatwierdzone") left the reader to guess three of what.
_PLACES = ("miejsce", "miejsca", "miejsc")


def _sample(differences: Sequence[Difference], citations: Mapping[Any, str],
            limit: int = 3) -> str:
    """Name a few of the findings, with whatever evidence each one carries.

    `source_text` is the PDF line the finding was read from, and a version
    nobody printed has none - so on a derived version this used to print
    "art. 1a ust. 10: " and stop, a colon introducing nothing.  A structural
    finding's `stored_text` is a sentence *about* it ("po ust. 9 następuje
    ust. 11"), which is exactly what the reader wanted there.
    """
    named = []
    for difference in differences[:limit]:
        where = citations.get(difference.unit_id) or f"s. {difference.page}"
        what = (difference.source_text or difference.stored_text or "").strip()
        named.append(f"{where}: {what[:40]}" if what else where)
    return "; ".join(named)


def _structural(name: str, label: str, differences: Sequence[Difference],
                citations: Mapping[Any, str], clean: str,
                approved: Collection[str] = ()) -> Check:
    """A finding about the shape of the text, and whether it is still open.

    Approvals count here for the same reason they count in `_check_reattached`:
    each of these findings is a reading offered for confirmation, every one is
    listed on `/kontrola` with the button that settles it, and a check that
    goes on failing after every one of its findings has been approved is
    telling the reviewer their verdict was not recorded.  Nothing is hidden by
    it - the differences stay on the page, and the count says how many of them
    were settled rather than pretending there were none.

    While nothing has been approved the count stands alone, with no "z N", so
    a version nobody has been through does not read as partly settled.
    """
    pending = [d for d in differences if d.fingerprint not in approved]
    if not differences:
        detail = clean
    elif not pending:
        detail = f"{plural(len(differences), *_PLACES)}, wszystkie zatwierdzone"
    elif len(pending) == len(differences):
        detail = (f"{plural(len(differences), *_PLACES)} do przeglądu, "
                  f"np. {_sample(differences, citations)}")
    else:
        detail = (f"{len(pending)} z {len(differences)} do przeglądu, "
                  f"np. {_sample(pending, citations)}")
    return Check(
        name=name,
        label=label,
        passed=not pending,
        value=float(len(pending)),
        detail=detail,
    )


def _reattached(total: int, pending: Sequence[str]) -> Check:
    """The `reattached` check, from a count and a sample of what is still open.

    Split out from `_check_reattached` because this check has to be answerable
    twice: once at import, from the `Difference`s just computed, and again
    every time somebody approves one, from the rows on file.  It is the only
    check a click in the interface can settle, and while it was written only at
    import the card went on saying "3 do przeglądu" over a table that already
    read "0 do przeglądu" - the approval had landed and the report had not
    heard of it.
    """
    return Check(
        name="reattached",
        label=CHECK_LABELS["reattached"],
        passed=not pending,
        value=float(len(pending)),
        detail=(
            f"{plural(total, 'poprawka', 'poprawki', 'poprawek')}, "
            "wszystkie zatwierdzone"
            if total and not pending
            else "brak" if not total
            else f"{len(pending)} do przeglądu, np. {'; '.join(pending[:3])}"
        ),
    )


def _check_reattached(differences: Sequence[Difference],
                      citations: Mapping[Any, str],
                      approved: Collection[str]) -> Check:
    """Repairs the parser made, which stay open until somebody confirms them.

    A repair is a reading of a typesetting slip, not a fact, so it is not allowed
    to pass silently.  Approving one settles it for good: the fingerprint is
    keyed on the texts, so re-importing the act does not raise it again.
    """
    pending = [d for d in differences if d.fingerprint not in approved]
    named = []
    for difference in pending:
        where = citations.get(difference.unit_id) or f"s. {difference.page}"
        named.append(f"{where}: {difference.source_text[:40]}")
    return _reattached(len(differences), named)


#: The structural checks, by the `kind` of difference each is a verdict on,
#: with the wording for "nothing found".  `atypical_content` is the one whose
#: check name and difference kind differ.
_STRUCTURAL_CHECKS = (
    ("reading_order", "reading_order", "zgodna z PDF"),
    ("unit_ending", "unit_ending", "brak"),
    ("split_tail", "split_tail", "brak"),
    ("swallowed_marker", "swallowed_marker", "brak"),
    ("numbering_gap", "numbering_gap", "bez przerw"),
    ("section_sequence", "section_sequence", "kolejne"),
    ("sibling_order", "sibling_order", "rosnąca"),
    ("chapter_opening", "chapter_opening", "brak"),
    ("atypical_content", "atypical", "brak"),
    ("foreign_text", "foreign_text", "brak"),
    ("edge_text", "edge_text", "brak"),
    ("blank_page", "blank_page", "brak"),
)


#: The checks `checks_from_diffs` answers: nothing but a verdict on the
#: differences of their kinds.  Settled by approving those differences, so
#: the kontrola page offers them no "oznacz jako sprawdzone" of their own - a
#: second verdict on the same findings, which could disagree with the first.
DIFF_BACKED_CHECKS = frozenset({"unit_match", "reattached", "independent_reading",
                                *(name for name, _kind, _clean in _STRUCTURAL_CHECKS)})


def checks_from_diffs(rows: Sequence[Mapping[str, Any]],
                      unit_count: int) -> list[Check]:
    """Recompute the checks that are nothing but a verdict on differences.

    `rows` are `Database.get_diffs(text_id)` - every difference of the one
    version, with its unit's citation and its approval joined in.  A
    `Difference` is rebuilt from each, which reproduces the fingerprint
    exactly: it is a hash of the kind and the two texts, all three of them on
    file.  So the checks below can be answered again after somebody approves
    something, without the PDF and without re-parsing anything.

    Only the checks that have differences to speak about are returned.  One
    with none found cannot change when an approval lands, and recomputing it
    from an empty list would mean restating a wording this function would have
    to keep in step with `verify_text` for no gain.
    """
    differences = [
        Difference(row["unit_id"], row["page"], row["kind"],
                   row["source_text"] or "", row["stored_text"] or "")
        for row in rows
    ]
    citations = {row["unit_id"]: row["citation"]
                 for row in rows if row["citation"]}
    approved = {row["fingerprint"] for row in rows
                if row["approved_at"] is not None}

    out = []
    textual = [d for d in differences
               if d.kind not in STRUCTURAL and d.kind not in INDEPENDENT_KINDS]
    if textual:
        out.append(_check_unit_match(textual, unit_count, approved))
    repairs = [d for d in differences if d.kind in PARSER_CORRECTIONS]
    if repairs:
        out.append(_check_reattached(repairs, citations, approved))
    # The second reading's findings compare the file with the text, not two
    # wordings of one provision, so they are their own check's and never
    # `unit_match`'s - counted there, an approval of one would have been read
    # as a verdict on the words of a provision.
    read_again = [d for d in differences if d.kind in INDEPENDENT_KINDS]
    if read_again:
        out.append(_structural("independent_reading", CHECK_LABELS["independent_reading"],
                               read_again, citations, "zgodny z zapisanym tekstem",
                               approved))
    for name, kind, clean in _STRUCTURAL_CHECKS:
        # One check can speak for two kinds: the swallowed markers and the provisions
        # that absorbed a whole run of them (K6.2).
        kinds = {kind, "absorbed_markers"} if name == "swallowed_marker" else {kind}
        found = [d for d in differences if d.kind in kinds]
        if found:
            out.append(_structural(name, CHECK_LABELS[name], found,
                                   citations, clean, approved))
    return out
