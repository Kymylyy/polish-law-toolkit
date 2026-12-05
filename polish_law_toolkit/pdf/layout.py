"""Reading a Dziennik Ustaw PDF, in the order the stages run.

`extract_document` is what a caller normally wants; the stages behind it are
`lines` (characters into lines, and the page into columns), `classify` (what
kind of line this is, by where it sits), `notes` (footnotes, sidenotes, and
rejoining a word broken across two lines) and `model` (what they all produce).

This module is the name they were all under until the file reached twelve
hundred lines.  It keeps that name, because "the layout stage" is still a real
thing to refer to and eight other modules refer to it - but a reader after one
of the stages should open the stage.
"""

from __future__ import annotations

from .extract import act_starts_at, extract_document, position_pages, position_range
from .model import Footnote, Graphic, Notice, PdfDocument, PdfLine
from .notes import build_vocabulary, join_wrapped

__all__ = [
    "Footnote", "Graphic", "Notice", "PdfDocument", "PdfLine",
    "act_starts_at", "build_vocabulary", "extract_document", "join_wrapped",
    "position_pages", "position_range",
]
