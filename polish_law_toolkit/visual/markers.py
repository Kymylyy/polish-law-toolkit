"""Unit markers as the page shows them, against the units the import opened.

A marker - `Art. 5.`, `2.`, `3)`, `a)` - is what tells the parser a new unit
begins, and it is where the cheapest wrong reading is made: a digit lost from
the text layer, a `5` that is really `6`, a marker that never reached the text
at all, so the line it opens is glued onto the unit before it.  Words and
numbers compared line by line (`align`) see some of this by accident; this
asks the question directly, of the first words of every line.

Pure like `align`: it reads `LineResult`s and stored units and returns
findings.
"""

from __future__ import annotations

import statistics
from typing import Mapping, Sequence

from ..parsing.markers import Marker, match_marker
from . import OCR_STRONG_CONFIDENCE
from .align import LineResult, PWord, _finding, _fold
from .stored import StoredUnit

#: What a `§` is read as: not a marker the check can judge from the image.
_SECTION_SIGN_LOOKALIKES = ("8", "S", "$", "5", "&")

#: Quotation marks and brackets an inserted provision is printed inside of.
_OPENING = "„\"”«»[<("

#: The unit types a printed marker can open.
_NUMBERED = ("article", "paragraph", "section", "point", "letter")


def ocr_marker(words: Sequence[PWord]) -> Marker | None:
    """The marker the first words of an OCR line spell, or `None`.

    Three words at most - `Art. 12a.` is two, `1)` one - with the quotation
    mark or bracket an inserted provision is printed inside of taken off, and
    `Art,` read for `Art.` put right: a comma for a full stop is the commonest
    thing Tesseract does to a marker.
    """
    if not words or words[0].text in _SECTION_SIGN_LOOKALIKES:
        return None
    head = " ".join(w.text for w in words[:3]).lstrip(_OPENING)
    if head[:4].lower() == "art,":
        head = "Art." + head[4:]
    return match_marker(head, allow_section=True, allow_letter=True)


def same_number(stored_raw: str | None, ocr_raw: str) -> bool:
    """Whether the number read from the image is the one the unit carries.

    Folded for the characters Tesseract trades (`1`/`l`, `0`/`o`), and a
    superscript index - stored `23[1]`, read `231` or `23` - is the same
    number: a few pixels high, it is the least legible thing on the page.
    """
    stored = (stored_raw or "").replace(" ", "")
    seen = ocr_raw.replace(" ", "")
    if _fold(stored) == _fold(seen):
        return True
    if {stored.lower(), seen.lower()} == {"c", "e"}:
        return True             # `c)` and `e)`: the commonest confusion of a letter marker
    base = stored.split("[")[0]
    return ("[" in stored and bool(base) and _fold(seen).startswith(_fold(base))
            and len(seen) <= len(base) + 2)


def _indent_limit(results: Sequence[LineResult]) -> float | None:
    """How far in a line may stand and still be one that could open a unit.

    Twice the median indent of the lines the import itself says opened a unit,
    measured from the page's left margin; `None` where the page has none to
    measure by.
    """
    boxes = [r.box for r in results if r.box]
    if not boxes:
        return None
    margin = min(b[0] for b in boxes)
    marks = [r.box[0] - margin for r in results if r.line.opened and r.box]
    if not marks:
        return None
    return 2 * statistics.median(marks) + 3.0


def check_markers(results: Sequence[LineResult],
                  units: Mapping[int, StoredUnit]) -> tuple[list[dict], int]:
    """`(findings, lines whose marker OCR could not see)` for one page."""
    findings: list[dict] = []
    unseen = 0
    limit = _indent_limit(results)
    margin = min((r.box[0] for r in results if r.box), default=0.0)
    for r in results:
        if not r.words or r.line.role in ("blank", "skipped", "running_head"):
            continue
        seen = ocr_marker(r.words)
        opened = units.get(r.line.opened[0]) if r.line.opened else None
        confidence = min(w.confidence for w in r.words[:3])

        if opened is not None and r.line.role == "marker":
            if seen is None:
                unseen += 1
            elif seen.unit_type == opened.unit_type:
                if not same_number(opened.number_raw, seen.raw):
                    findings.append(_finding(
                        "marker_mismatch",
                        "mocne" if confidence >= OCR_STRONG_CONFIDENCE else "wskazowka",
                        r, ocr=seen.raw, words=[seen.raw], confidence=confidence,
                        stored=f"{opened.number_raw} — {r.line.text}"))
            elif opened.unit_type in _NUMBERED and seen.unit_type in _NUMBERED:
                findings.append(_finding(
                    "marker_mismatch", "wskazowka", r, ocr=seen.raw, words=[seen.raw],
                    confidence=confidence,
                    stored=f"{opened.unit_type} {opened.number_raw} — {r.line.text}"))
            continue

        if opened is None and r.line.role in ("text", "reattached") and seen is not None:
            if match_marker(r.line.text.lstrip(_OPENING), allow_section=True,
                            allow_letter=True) is not None:
                continue            # the text layer has it too: the parser's decision
            if limit is not None and r.box and r.box[0] - margin > limit:
                continue            # too far in to be a line that opens anything
            # The marker is not among the line's own words: its first stored
            # token is something else.  (Not asked of `r.extra`, which holds
            # letter-only keys, and `2)` has no letters.)
            stored_first = _fold((r.line.text.split() or [""])[0])
            if (confidence >= OCR_STRONG_CONFIDENCE
                    and _fold(r.words[0].text) != stored_first):
                findings.append(_finding(
                    "marker_not_opened", "mocne", r,
                    ocr=" ".join(w.text for w in r.words[:3]), words=[seen.raw],
                    confidence=confidence))
    return findings, unseen
