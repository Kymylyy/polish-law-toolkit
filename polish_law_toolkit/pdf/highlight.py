"""The source PDF with a box on every line the import set aside.

The list of omitted text says "600 running heads, 3 footnotes, 1 line nothing
explains"; a person judging that wants to see the page with those lines marked,
so what was cut out - and what was cut out that should not have been - shows
at a glance.  The boxes are PDF annotations rather than pixels drawn into the
page: the original content is left untouched, any viewer can hide them, and
each carries its reason as a note that shows on hover.
"""

from __future__ import annotations

import io
from typing import Iterable

from pypdf import PdfReader, PdfWriter
from pypdf.generic import (ArrayObject, DictionaryObject, FloatObject, NameObject,
                           NumberObject, TextStringObject)

#: RGB per role, 0-1.  "orphan" - the line nothing explains, the likeliest
#: mistake - is red so that it stands out against the expected furniture.
ROLE_COLOURS = {
    "orphan": (0.85, 0.1, 0.1),
    "running_head": (0.1, 0.45, 0.85),
    "footnote": (0.9, 0.55, 0.0),
    "margin": (0.55, 0.2, 0.75),
    "skipped": (0.0, 0.6, 0.35),
}
DEFAULT_COLOUR = (0.45, 0.45, 0.45)

#: Fill opacity: enough to see the box, not so much that the line under it is lost.
FILL_OPACITY = 0.18
#: Pad the box a little: the stored box is the glyphs' extent, tight to the ink.
PAD = 1.5


def colour_of(role: str) -> tuple[float, float, float]:
    return ROLE_COLOURS.get(role, DEFAULT_COLOUR)


def annotate_omitted(pdf: bytes, lines: Iterable, label_of=lambda line: "") -> tuple[bytes, int]:
    """`pdf` with a box on each of `lines`, and how many could not be drawn.

    A line needs its page and its box; acts imported before the boxes were
    recorded have neither, and a page the file does not have is no better, so
    those are counted for the page to say so instead of silently shown fewer.
    `label_of(line)` is the note on a box.
    """
    reader = PdfReader(io.BytesIO(pdf))
    writer = PdfWriter(clone_from=reader)
    skipped = 0
    for line in lines:
        page_no, x0, y0, x1, y1 = (line["page"], line["bbox_x0"], line["bbox_y0"],
                                   line["bbox_x1"], line["bbox_y1"])
        if not page_no or None in (x0, y0, x1, y1) or not 1 <= page_no <= len(writer.pages):
            skipped += 1
            continue
        colour = ArrayObject(FloatObject(c) for c in colour_of(line["role"]))
        note = (label_of(line) + "\n" + (line["text"] or "")).strip()
        writer.add_annotation(page_number=page_no - 1, annotation=DictionaryObject({
            NameObject("/Type"): NameObject("/Annot"),
            NameObject("/Subtype"): NameObject("/Square"),
            NameObject("/Rect"): ArrayObject(FloatObject(v) for v in (
                min(x0, x1) - PAD, min(y0, y1) - PAD, max(x0, x1) + PAD, max(y0, y1) + PAD)),
            NameObject("/C"): colour,
            NameObject("/IC"): colour,
            NameObject("/CA"): FloatObject(FILL_OPACITY),
            NameObject("/BS"): DictionaryObject({NameObject("/W"): NumberObject(1)}),
            NameObject("/Contents"): TextStringObject(note),
            # Print flag: a box that is on screen should be on paper as well.
            NameObject("/F"): NumberObject(4),
        }))
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue(), skipped
