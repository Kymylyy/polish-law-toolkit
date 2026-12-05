"""Every correction the program made on its own, as something a person confirms.

The reader and the parser take decisions the page does not spell out: a line
repeated at the top of three pages is text, not a running head; the words at
the end of this line are a margin note; this "Część ogólna" is a title, not a
heading of its own.  Each rule behind them has been wrong before - the audit of
2026-09-26 found every one of these shapes decided the other way somewhere in
the library - so none of them may be applied in silence.  Each decision is
turned here into a finding of the "Poprawki parsera" check (`reattached`), with
the PDF line it was taken on, what was done with it, and the provision it
affects.  It stays open until somebody looks: approving it says the reading is
right, and a reading that is wrong is undone in the correction editor - a
skipped line, a line read as text or as a heading - which the next reading
honours.

Two sources, because the decisions are taken in two places:

* the reader writes its own on the line (`PdfLine.parser_notes`), and a
  verification re-extracts the file, so they are there every time it runs;
* the parser's show in the role it gave the line (`signature`, a `heading`
  printed behind "<", a `heading_title` shaped like a heading), which is
  stored with the source lines and so survives without parsing again.
"""

from __future__ import annotations

import bisect
import re
from typing import Any, Sequence

from ..diffing.model import Difference, SourceLine
from ..parsing.markers import match_heading
from ..pdf.layout import PdfDocument

#: A line that opens with a printed range of markers - `4h)–4j) (uchylone)`,
#: `a)–c)` - which the parser opens as one unit per number in it.
_RANGE = re.compile(r"^[\[<]?\s*\w+\)\s*[–—-]\s*\w+\)")


_PART_TITLE = re.compile(r"^Część\s+(?:ogólna|szczególna)\.?$", re.I)


def parser_corrections(doc: PdfDocument,
                       source_lines: Sequence[SourceLine]) -> list[Difference]:
    """The program's own corrections in this text, one finding each."""
    by_ordinal = {line.ordinal: line for line in source_lines}
    placed = sorted((ln.ordinal, ln.unit_id) for ln in source_lines if ln.unit_id is not None)
    ordinals = [o for o, _ in placed]

    def owner(ordinal: int) -> Any:
        """The provision this line belongs to, or the one it sits next to."""
        own = by_ordinal.get(ordinal)
        if own is not None and own.unit_id is not None:
            return own.unit_id
        at = bisect.bisect_right(ordinals, ordinal)
        if at:
            return placed[at - 1][1]
        return placed[0][1] if placed else None

    out: list[Difference] = []
    for line in doc.lines:
        for kind, sentence in line.parser_notes:
            out.append(Difference(
                unit_id=owner(line.ordinal), page=line.page, kind=kind,
                source_text=line.text, stored_text=sentence,
                line_x0=line.x0, line_y0=line.bbox_y0,
                line_x1=line.x1, line_y1=line.bbox_y1,
            ))
    for line in source_lines:
        found = _parser_decision(line)
        if found is None:
            continue
        kind, sentence = found
        out.append(Difference(
            unit_id=owner(line.ordinal), page=line.page, kind=kind,
            source_text=line.text, stored_text=sentence,
            line_x0=line.x0, line_y0=line.y0, line_x1=line.x1, line_y1=line.y1,
        ))
    return out


def _parser_decision(line: SourceLine) -> tuple[str, str] | None:
    """A decision of the parser this line's role records, if it records one."""
    text = (line.text or "").strip()
    if line.role == "signature":
        return ("signature",
                "wiersz uznany za podpis pod ustawą i pominięty w treści "
                "ostatniego przepisu")
    if line.role == "heading" and text[:1] in ("<", "["):
        return ("heading_bracket",
                f"nagłówek poprzedzony „{text[0]}” (redakcja "
                f"{'jeszcze nieobowiązująca' if text[0] == '<' else 'tracąca moc'}) "
                "otwarty jako jednostka systematyzacyjna")
    if line.role == "marker" and len(line.opened_ids or ()) >= 2 and _RANGE.match(text):
        return ("range_expanded",
                f"jeden wiersz z zakresem oznaczeń rozpisany na "
                f"{len(line.opened_ids)} osobne jednostki, których PDF nie drukuje "
                f"pojedynczo")
    if line.role == "heading_title" and _PART_TITLE.match(text):
        # "Część ogólna" / "Część szczególna" under a division heading is the
        # division's own title, a certain reading (K20.1) - not a numberless heading.
        return ("heading_part_title",
                "„Część ogólna” albo „Część szczególna” pod nagłówkiem działu to tytuł tego działu, "
                "a nie osobny nagłówek")
    if line.role == "heading_title" and match_heading(text) is not None:
        return ("heading_as_title",
                "wiersz w kształcie nagłówka, ale bez numeru, przeczytany jako "
                "tytuł nagłówka stojącego nad nim, a nie jako osobny nagłówek")
    return None

