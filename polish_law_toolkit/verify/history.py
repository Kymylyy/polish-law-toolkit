"""Whether this version still carries the provisions the one before it had.

An article does not leave a Polish statute.  It is repealed, and every later
consolidated printing goes on printing its designation with `(uchylony)` where
the wording used to be - the numbering is a permanent record of what the act
once said, not a table of contents that gets tidied.  So an article the
previous version had and this one does not is never a fact about the act.  It
is a fact about our reading of it.

That makes this the cheapest check in the package and, on the evidence, the
one with the widest reach.  Every other structural check asks whether *this*
document was read consistently with itself, and a reader that goes wrong
early enough is consistent all the way down: the consolidated text of the VAT act
announced on 2023-07-07 lost 145 articles to a citation that never closed, and
`coverage` still read 99.99%, `orphan_lines` found none, `line_accounting`
balanced 14874 of 14874, and `article_recount` - the check written to be the
independent one - reported 216 of 216, because it folds quotations exactly as
the builder does and so was blind in exactly the same place.  Asking the
previous version instead needs no PDF, no geometry and no agreement with the
parser about anything.

Measured over the six acts on file it names four consolidated texts and stays
quiet on the other forty-six, which is the whole of what is known to be wrong
with them.

The comparison is against the **immediate** predecessor among the dated versions,
whatever kind it is, including a derived version.  Deriving never deletes a
provision - `apply` writes `(uchylony)` into the wording or marks the row
`removed`, and the row stays either way (see `units.status`) - so a derived
version that has lost an article has lost it to a defect, and there is no
reason to exempt either side of that comparison from being asked.
"""

from __future__ import annotations

import json
from typing import Any, Mapping, Sequence

from ..parsing.markers import covered_numbers, number_sort_key
from .identity import _text_label, verify_identity
from .labels import CHECK_LABELS
from ..words import plural
from .model import Check


def _article_numbers(rows: Sequence[Mapping[str, Any]]) -> set[str]:
    """The articles a stored version accounts for, by designation.

    `covered_numbers` is what makes the two sides comparable: one version may
    print a run of repealed articles as a single `Art. 29-36` and the next
    print them apart, and that is a difference between typesetters rather than
    between versions of the act.
    """
    numbers: set[str] = set()
    for row in rows:
        if row["unit_type"] != "article":
            continue
        numbers.update(covered_numbers(row["number_raw"] or row["number"] or ""))
    numbers.discard("")
    return numbers


#: A predecessor with fewer than this share of the articles of the version being
#: checked is not a reliable yardstick (K22.2): it is itself the shorter of the
#: two, so whatever it lacks says nothing about what this version lost.
_RELIABLE_SHARE = 0.5


def _check_articles_lost(
    previous: set[str], current: set[str],
    has_predecessor: bool, predecessor_label: str,
    header_in_pdf: set[str] | None = None,
) -> Check:
    """Which articles the version before this one had and this one does not.

    `items` carries the bare designations and nothing else - no citations, no
    row ids - because `Check.fingerprint` is computed from them, and a verdict
    somebody records here has to survive the re-import that renumbers every
    row.  The count goes into `value` for the same reason: settling four
    missing articles must not go on covering a later run that loses a hundred
    and forty-six.
    """
    if not has_predecessor:
        return Check(
            name="articles_lost", label=CHECK_LABELS["articles_lost"],
            passed=False, applicable=False,
            detail="pierwsza wersja aktu — nie ma z czym porównać",
        )
    if not previous:
        # Nothing to compare against is not the same as nothing missing, but
        # it is not a finding either: a predecessor read as having no articles
        # at all is its own problem and is reported on its own page.
        return Check(
            name="articles_lost", label=CHECK_LABELS["articles_lost"],
            passed=True, value=0.0,
            detail="poprzednia wersja nie ma żadnych artykułów — nie ma czego szukać",
        )
    where = f"wersji {predecessor_label}" if predecessor_label else "poprzedniej wersji"
    if current and len(previous) < _RELIABLE_SHARE * len(current):
        return Check(
            name="articles_lost", label=CHECK_LABELS["articles_lost"],
            passed=False, applicable=False,
            detail=(f"porównanie niewiarygodne: {where} ma tylko {len(previous)} artykułów, "
                    f"ta wersja {len(current)} — poprzednik sam jest niepełny"),
        )
    gone = previous - current
    # K22.1: an article the print itself no longer has - the Kancelaria drops a
    # long-repealed one from a later edition - is not something this reading
    # lost.  Told apart by the PDF: a header there that the tree lacks is a loss,
    # and with no PDF to ask (a derived version) every absence stays one.
    explained = set() if header_in_pdf is None else gone - header_in_pdf
    missing = sorted(gone - explained,
                     key=lambda number: number_sort_key("article", number))
    dropped = sorted(explained, key=lambda number: number_sort_key("article", number))
    note = (f"; {plural(len(dropped), 'artykuł pominięty', 'artykuły pominięte', 'artykułów pominiętych')}"
            f" w druku tej wersji, np. {', '.join(dropped[:3])}") if dropped else ""
    return Check(
        name="articles_lost", label=CHECK_LABELS["articles_lost"],
        passed=not missing, value=float(len(missing)),
        detail=(
            # The count after the noun: "wszystkie 3 artykułów" does not
            # decline, and "wszystkie N" wants a different case for each N.
            f"są wszystkie artykuły z {where} ({len(previous)}){note}"
            if not missing else
            f"{len(missing)} z {len(previous)} artykułów z {where} nie ma w tej "
            f"wersji, np. {', '.join(missing[:5])}{note}"
        ),
        items=missing,
    )


def verify_against_history(db, act_id: int, text_id: int,
                           report_checks: Sequence[Check] | None = None) -> list[Check]:
    """Every check that needs the act's *other* versions in order to answer.

    One seam rather than three calls at every site.  `verify_identity` and
    this were doklejane by hand in six places - `graph.persist`'s verify node,
    `versions.derive`, `reprocess`, both halves of the `verify`
    command, and the recomputation behind `/kontrola` - and a check added to
    that family had to be remembered in all six or it silently existed for
    some versions and not others.  Adding one here now reaches every one of
    them.
    """
    from ..identity.chain import expected_predecessor

    checks = verify_identity(db, act_id, text_id)
    predecessor = expected_predecessor(db, act_id, text_id)
    # Which headers the PDF holds that the tree lacks: the independent recount of
    # the same version, from the report being built or - when only the stored
    # version is at hand - from the stored one.
    recount = next((c for c in (report_checks if report_checks is not None else [])
                    if c.name == "article_recount" and c.applicable), None)
    if recount is None and report_checks is None:
        row = next((r for r in db.get_checks(text_id)
                    if r["name"] == "article_recount" and r["applicable"]), None)
        recount_items = json.loads(row["items"] or "[]") if row else None
    else:
        recount_items = list(recount.items) if recount is not None else None
    checks.append(_check_articles_lost(
        _article_numbers(db.get_units(predecessor)) if predecessor else set(),
        _article_numbers(db.get_units(text_id)),
        predecessor is not None,
        _text_label(db, predecessor),
        header_in_pdf=_in_pdf(recount_items),
    ))
    return checks


def _in_pdf(recount_items: list[str] | None) -> set[str] | None:
    """Headers the PDF has and the tree does not, or `None` when nobody asked it."""
    return None if recount_items is None else set(recount_items)
