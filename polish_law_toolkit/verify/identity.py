"""The two checks about which version this is, rather than about its wording.

Read back from `act_texts` and `version_links` rather than trusted from
whatever was in memory when the reconciliation happened, and computed against
the dated versions as they stand now - which is what lets `chain` catch a version an
import left pointing at a predecessor it no longer has.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from ..words import plural
from .labels import CHECK_LABELS
from .model import Check

#: Where a version matched against the wrong predecessor is put right from the
#: interface: the reprocessing jobs end by re-running the matching.  The
#: detail used to name a command-line invocation, which nobody reading the
#: page in a browser could run.
_REMATCH_HINT = ("ustal dopasowania od nowa na karcie „Stan i działania” "
                 "(Przetwarzanie od nowa)")


def _sample_links(links: Sequence[Mapping[str, Any]], limit: int = 3) -> str:
    named = []
    for link in links[:limit]:
        where = link["later_citation"] or link["earlier_citation"] or "?"
        text = link["later_text"] or link["earlier_text"] or ""
        named.append(f"{where}: {text[:40]}")
    return "; ".join(named)


def _check_identity(
    kind: str | None, has_predecessor: bool, links: Sequence[Mapping[str, Any]],
) -> Check:
    """Whether every identity pairing this version rests on has been settled.

    Mirrors `_check_reattached`: a pairing the matcher was not confident of
    stays open until a person confirms, corrects or splits it, keyed on its
    fingerprint so a verdict outlives the re-import that renumbers every
    pairing.  A version with nothing to reconcile against cannot be asked this
    at all, and says so rather than reading as a pass - the same honesty
    the checks that need a PDF give the same honest answer for a text without a file.
    """
    if kind == "derived":
        return Check(
            name="identity", label=CHECK_LABELS["identity"], passed=False,
            applicable=False,
            detail="ta wersja przejmuje przepisy z wersji, z której ją zbudowano — "
                   "nie ma czego dopasowywać",
        )
    if not has_predecessor:
        return Check(
            name="identity", label=CHECK_LABELS["identity"], passed=False,
            applicable=False,
            detail="pierwsza wersja aktu — nie ma wersji poprzedniej do porównania",
        )
    pending = [l for l in links if not l["confident"] and l["verdict"] is None]
    total = len(links)
    return Check(
        name="identity", label=CHECK_LABELS["identity"],
        passed=not pending,
        value=(total - len(pending)) / total if total else 1.0,
        detail=(
            "brak dopasowań do rozstrzygnięcia" if not total
            else "1 dopasowanie, pewne albo potwierdzone" if total == 1 and not pending
            else (f"{plural(total, 'dopasowanie', 'dopasowania', 'dopasowań')}, "
                  "wszystkie pewne albo potwierdzone") if not pending
            else f"{len(pending)} do potwierdzenia, np. {_sample_links(pending)}"
        ),
    )


def _check_chain(
    kind: str | None, identified_against: int | None,
    expected_predecessor_id: int | None,
    identified_against_label: str, expected_label: str,
) -> Check:
    """Whether this version was reconciled against its true, current predecessor.

    An import that arrives out of order - an older text fetched after
    newer ones already exist, or a middle version re-imported - leaves a later
    version's node ids pointing at a version that is no longer its predecessor
    among the dated versions.  Nothing about that raises an error; it just quietly
    misattributes history.  This is what catches it.
    """
    if kind == "derived":
        return Check(
            name="chain", label=CHECK_LABELS["chain"], passed=False,
            applicable=False,
            detail="ta wersja przejmuje przepisy z wersji, z której ją zbudowano — "
                   "nie ma własnego dopasowania",
        )
    ok = identified_against == expected_predecessor_id
    return Check(
        name="chain", label=CHECK_LABELS["chain"], passed=ok,
        detail=(
            "dopasowana do wersji, która dziś ją poprzedza" if ok else
            "przepisy dopasowano do "
            + (f"wersji {identified_against_label}" if identified_against_label
               else "żadnej wersji")
            + ", a dziś tę wersję poprzedza "
            + (f"wersja {expected_label}" if expected_label else "żadna wersja")
            + f" — {_REMATCH_HINT}"
        ),
    )


def _text_label(db, text_id: int | None) -> str:
    if text_id is None:
        return ""
    row = db.get_text(text_id)
    if row is None:
        return f"#{text_id}"
    return row["valid_from"] or row["text_type_label"] or f"#{text_id}"


def verify_identity(db, act_id: int, text_id: int) -> list[Check]:
    """The two checks about a version's identity, rather than its wording.

    Reads the database back, like every other check here: what a version was
    reconciled against, and every pairing that reconciliation produced, is
    read fresh from `act_texts` and `version_links` rather than trusted from
    whatever was in memory when it happened.  `expected_predecessor` is
    computed against the dated versions as they stand *now*, which is what lets the
    `chain` check catch a version an import left pointing at a predecessor it
    no longer has.
    """
    from ..identity.chain import expected_predecessor

    text = db.get_text(text_id)
    kind = text["kind"] if text is not None else None
    identified_against = text["identified_against"] if text is not None else None
    expected = expected_predecessor(db, act_id, text_id)
    links = db.get_version_links(text_id)

    return [
        _check_identity(kind, expected is not None, links),
        _check_chain(kind, identified_against, expected,
                    _text_label(db, identified_against), _text_label(db, expected)),
    ]
