"""Looking for a missing number in the file itself (K11.1).

`numbering_gap` and `section_sequence` say that a number is missing between two
neighbours and cannot say whether the act ever printed it.  Kancelaria Sejmu
leaves out a long-repealed point or paragraph altogether - KAS art. 82 ust. 5
runs from pkt 1 to pkt 2a, KKS art. 137 § 2 from pkt 2 to pkt 4 - and a number
that is simply not in the printed text is no loss.  So the one question that
settles a gap is whether the file has the marker: searched in the PDFium
reading, which knows nothing of the importer's rules, on the pages the two
neighbours stand on and between them.

* no candidate marker anywhere in that stretch: *gap_in_print*, explained, with
  the sentence that says so;
* a candidate marker printed there: still a loss, now with the page it was found on.
"""

from __future__ import annotations

import re
from typing import Any, Mapping, Sequence

from ..diffing.model import Difference, field
from ..parsing.markers import ALPHABET

#: How many candidate numbers a gap is searched for; a jump from 3 to 20 is a
#: misread numeral, not a run of seventeen provisions to look for.
_MAX_CANDIDATES = 12

_ARABIC = re.compile(r"^(?P<base>\d+)(?P<suffix>[a-z]{0,3})$")


def _candidates(unit_type: str, before: str, after: str) -> list[str]:
    """The numbers that would have to stand between two neighbours."""
    if unit_type == "letter":
        a, b = before[:1], after[:1]
        if a in ALPHABET and b in ALPHABET and len(before) == len(after) == 1:
            return list(ALPHABET[ALPHABET.index(a) + 1:ALPHABET.index(b)])
        return []
    first, second = _ARABIC.match(before or ""), _ARABIC.match(after or "")
    if not first or not second:
        return []
    low, high = int(first["base"]), int(second["base"])
    found = [str(n) for n in range(low + 1, high)]
    if second["suffix"] and high == low + 1:
        found.append(str(high))        # "1, 2a": the 2 the suffix hangs on
    return found[:_MAX_CANDIDATES]


def _marker_pattern(unit_type: str, number: str) -> re.Pattern[str]:
    """The marker of that number as a line of the file opens with it."""
    escaped = re.escape(number)
    if unit_type == "section":
        return re.compile(rf"^\s*[\[<]?\s*{escaped}\s*\.(?=\s|[A-ZĄĆĘŁŃÓŚŹŻ])")
    return re.compile(rf"^\s*[\[<]?\s*{escaped}\s*\)")


def _again(finding: Difference, kind: str, sentence: str) -> Difference:
    return Difference(
        unit_id=finding.unit_id, page=finding.page, kind=kind,
        source_text=finding.source_text, stored_text=sentence,
        line_x0=finding.line_x0, line_y0=finding.line_y0,
        line_x1=finding.line_x1, line_y1=finding.line_y1,
        related_unit_id=finding.related_unit_id)


def read_gaps_in_the_file(
    findings: Sequence[Difference],
    rows: Sequence[Mapping[str, Any]],
    pdf_lines: Sequence[tuple[int, str]],
) -> list[Difference]:
    """The same findings, each gap sorted into *printed* or *not printed*."""
    by_id = {row["id"]: row for row in rows}
    out: list[Difference] = []
    for finding in findings:
        previous = by_id.get(finding.related_unit_id)
        following = by_id.get(finding.unit_id)
        if (finding.kind not in ("numbering_gap", "section_sequence")
                or previous is None or following is None
                or previous["unit_type"] != following["unit_type"]
                or previous["unit_type"] not in ("point", "letter", "section")):
            out.append(finding)
            continue
        unit_type = following["unit_type"]
        names = _candidates(unit_type, previous["number"] or "", following["number"] or "")
        if not names:
            out.append(finding)
            continue
        low = field(previous, "page_from") or 0
        high = field(following, "page_from") or low
        stretch = [(page, text) for page, text in pdf_lines if low <= page <= high]
        printed = next(((page, name) for name in names for page, text in stretch
                        if _marker_pattern(unit_type, name).match(text)), None)
        if printed is None:
            wording = ", ".join(names[:4]) + ("…" if len(names) > 4 else "")
            out.append(_again(
                finding, "gap_in_print",
                f"{finding.stored_text}; oznaczenia {wording} nie ma w samym PDF-ie — "
                "Kancelaria pominęła ten przepis w druku"))
        else:
            page, name = printed
            out.append(_again(
                finding, finding.kind,
                f"{finding.stored_text}; w PDF-ie oznaczenie {name} stoi na s. {page}, "
                "a przepisu w programie nie ma"))
    return out
