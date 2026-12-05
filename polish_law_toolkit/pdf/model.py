"""What a page turns out to hold.

`extract_document` returns a `PdfDocument`; everything else in this package
either builds one of these or reads one.  They live apart from the code that
builds them so that `blocks` can name a `PdfLine` without importing the
extractor that produces it - which it could not do, and worked around with an
import written inside a function.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import NamedTuple


#: How far inside the page's top or bottom edge a small-type line still counts
#: as a running header or footer, in points.  `lines.FURNITURE_ZONE` is the
#: wider band repetition is looked for in; this is the narrow one the size
#: test alone draws.
PAGE_EDGE_MARGIN = 55.0

#: A rule drawn this close to the top of a page, at most pages, is the header's
#: underline rather than a fraction bar - see `extract._collect_graphics`.
HEADER_RULE_TOP = 60.0

#: How much smaller than the body size a glyph has to be set to count as small
#: type - a footnote, a margin note, the numerator of a fraction.  Absolute,
#: not a ratio: at 12 pt it is half a step, and the footnotes are at 10.
SMALL_TYPE_STEP = 0.6

#: A `Załącznik` heading set this far to the right is set in the right-hand
#: half of the page, where the annex's own heading goes; one at the text's
#: left edge is a sentence about an annex.
ANNEX_HEADING_X0 = 300.0

# A superscript run that is a footnote reference: "3)" or, when several are set
# side by side, "2)3)".
FOOTNOTE_REF_RUN = re.compile(r"^(?:\d+\))+$")
FOOTNOTE_REF_ONE = re.compile(r"\d+(?=\))")
# Start of a footnote in the footnote block: "12)" followed by its text.
FOOTNOTE_START = re.compile(r"^(\d{1,3})\)\s*(.*)$", re.S)

RUNNING_HEADER = re.compile(r"^©?\s*Kancelaria\s+Sejmu\b", re.I)
PAGE_MARK = re.compile(r"\bs\.\s*\d+\s*/\s*\d+\b")

#: A whole line that is the journal's running head rather than the act.  Both
#: house styles: the Kancelaria's own typesetting counts pages (`Kancelaria
#: Sejmu s. 3/50`), the Dziennik Ustaw's numbers them between dashes
#: (`Dziennik Ustaw - 3 - Poz. 191`).
#:
#: Named by its shape, because repetition cannot name it.  A head carrying
#: the page number is a different string on every page, so the
#: evidence-by-repeat rule in `lines.find_page_furniture` never gathers a
#: case against it - and a head set at body size is invisible to the size
#: test in `classify` too.  Anchored at both ends, so a citation of the
#: journal *inside* a sentence is not mistaken for one.
#:
#: An older issue prints several acts, and a page shared by two of them is
#: headed `Dziennik Ustaw Nr 21 -368 -Poz. 85 i 86` - the shape
#: `extract._JOURNAL_HEADER_RE` reads the positions from.  Anchored on one
#: number, this never matched those pages, and since every such head names
#: a different pair the repetition rule never caught them either: they were
#: body text, spliced into whichever provision was open.
JOURNAL_HEAD = re.compile(
    r"^(?:©?\s*Kancelaria\s+Sejmu|Dziennik\s+Ustaw|Monitor\s+Polski)\b.*?"
    r"(?:s\.\s*\d+\s*/\s*\d+|Poz\.\s*\d+(?:\s*(?:i|,)\s*\d+)*)\s*$", re.I)

#: The printing-run date and the stamp's second half, whole lines near a page's
#: edge.  Named by shape for the reason `JOURNAL_HEAD` is: the date stands on
#: only some pages of a late typesetting (43 of 152 in the 2017 ryczałt), so
#: repetition never gathered a case against it, and it was spliced into the
#: provision that happened to be open.  `edge_text` reads the same list, so the
#: classifier and the check agree on what furniture looks like (K20.2).
PRINT_DATE_SHAPES = (
    re.compile(r"^\d{4}-\d{2}-\d{2}$"),
    re.compile(r"^\d{1,2}[.-]\d{1,2}[.-]\d{2,4}$"),
    re.compile(r"^s\.\s*\d{1,4}\s*/\s*\d{1,4}$", re.I),
)

NBSP = " "


#: A whole line naming what kind of act follows - nothing else on it, spaces
#: removed, upper-cased.  Two readings share this list: `extract._bare_position`
#: (a bare position number is only a position when one of these stands under
#: it) and `verify.independent` (where an act's own text begins, so what precedes it - a notice, a masthead - is read as that, not the act).
#: One list, not two independently maintained ones: `_ACT_OPENERS` used to
#: know only `USTAWA`/`KONSTYTUCJA`/`KODEKS`, missing every other act type
#: `_ACT_NAME_RE` already knew, so `independent_reading` could not place the
#: start of a rozporządzenie or a notice the way `_bare_position`
#: already could.
ACT_OPENING_WORDS = frozenset({
    "USTAWA", "ROZPORZĄDZENIE", "OBWIESZCZENIE", "UCHWAŁA", "DEKRET",
    "KONSTYTUCJA", "ORZECZENIE", "POSTANOWIENIE", "ZARZĄDZENIE", "UMOWA",
    "KODEKS", "WYROK",
})


class Ruling(NamedTuple):
    """A table the page draws with rules: its page, its extent and where its rules run.

    `xs` are the vertical rules' x positions (the column edges, left to right) and
    `ys` the horizontal rules' positions (the row edges, top to bottom), in the same
    top-down page space as `PdfLine.top`.  Read from the drawing, not from the words,
    so a cell that wraps or a line of a list in a cell does not make a column or a row.
    """

    page: int
    top: float
    bottom: float
    xs: tuple[float, ...]
    ys: tuple[float, ...]
    #: The inner row edges that are not drawn over a column: `(k, c)` says there is no
    #: horizontal rule at `ys[k]` over column `c`, so the cells above and below it are
    #: one cell.  This is how the PDF draws a cell that spans rows.
    open_h: tuple[tuple[int, int], ...] = ()
    #: The inner column edges that are not drawn along a row: `(k, r)` says there is no
    #: vertical rule at `xs[k]` along row `r`, so the cells beside it are one cell (a
    #: heading that stands over two columns).
    open_v: tuple[tuple[int, int], ...] = ()


@dataclass(slots=True)
class PdfLine:
    """One typeset line, already normalised."""

    page: int
    top: float
    x0: float
    x1: float
    size: float
    bold: bool
    text: str
    # Where the line sits on the page, in PDF user space - origin bottom-left,
    # which is the convention a PDF viewer's "#zoom=scale,left,top" link uses.
    # Kept so the review page can open the source PDF at the exact passage.
    bbox_y0: float = 0.0
    bbox_y1: float = 0.0
    kind: str = "body"  # body | annex | footnote | header | footer | margin
    #: The rule that took this line out of the body, by name (K1.3b): the
    #: line was read, and one of these decided it is not the act's text.  Empty
    #: for a line that stayed in the body.  Stored with the line, so "why was this
    #: not imported?" has an answer a person can read and a group they can judge.
    set_aside_by: str = ""
    centered: bool = False
    #: Cut out of a table row as a margin note by the height of its glyphs
    #: (`lines._staggered_note`): a note in an annex has no smaller type to be known by,
    #: and the annex zone would read it into the table.
    staggered_note: bool = False
    #: Starts at the document's margin column.  In running text that says nothing the
    #: size does not; in an annex, set all in one size, it is what says a line is a note.
    at_margin_column: bool = False
    #: The line cut at every horizontal gap wide enough to be a column of a table, as
    #: `(x0, x1, text)`; one cell for a line of running words.  What `text` joins with
    #: spaces, the table reader of the annexes (`parsing.tables`) needs apart.
    cells: tuple[tuple[float, float, str], ...] = ()
    footnote_refs: tuple[int, ...] = ()
    # A superscript run opening the line.  In the footnote block it is the note's
    # own number; in body text it is a reference to a note.
    lead_ref: int | None = None
    #: Whether most of this line's glyphs are set in a math/symbol face
    #: (`CambriaMath`, `Symbol`, ...) rather than the document's text face.
    math_font: bool = False
    #: The ruled table (`Ruling`) this line of an annex stands in, if the page rules
    #: one around it (`ruling.mark_rulings`).  Lines that share a ruling are one table.
    ruled: Ruling | None = None
    #: Set when this line replaces several PDF lines that together typeset one
    #: piece of non-prose content: "fraction" (a bar with a numerator and a
    #: denominator), "equation_fraction" (a bar inside an equation line, all in
    #: the size of the text: parts are what stands before the bar, numerator,
    #: denominator, what stands after) or "stacked" (a multi-line formula with no bar).  ``text``
    #: still carries a single linear rendering so every consumer that does not
    #: know about blocks keeps working; ``block_parts`` carries the pieces a
    #: block-aware view can lay out the way the PDF does.
    block: str | None = None
    block_parts: tuple[str, ...] = ()
    #: Where this line sits in the file, counting every line of it from zero.
    #: The index into `PdfDocument.lines` - the same notion of position
    #: `footnote_line_numbers` and `margin_line_numbers` are keyed by - carried
    #: on the line itself so a slice of the document still knows where it came
    #: from.  Zero on a line built by hand rather than read from a PDF.
    ordinal: int = 0
    #: What the reader decided about this line on its own - kept it though
    #: it repeats at the page's edge, cut a margin note off it, … - as
    #: `(kind, sentence)` pairs.  Not applied silently: `verify` turns each
    #: into a finding of the "Poprawki parsera" check, with this line as the
    #: evidence, for a person to confirm or undo.  Kinds are
    #: `diffing.PARSER_CORRECTIONS`.
    parser_notes: list[tuple[str, str]] = field(default_factory=list)

    @property
    def is_body(self) -> bool:
        return self.kind == "body"


@dataclass(slots=True)
class Footnote:
    number: int
    text: str
    page: int


@dataclass(slots=True)
class Graphic:
    """A drawn shape or image on the page - not text, but still ink.

    Collected so a rect can be recognised as a fraction bar and anything left
    over can be reported rather than silently dropped.  Coordinates are in
    pdfplumber's top-down page space, matching ``PdfLine.top``.
    """

    kind: str  # rect | line | curve | image
    page: int
    x0: float
    x1: float
    top: float
    bottom: float


@dataclass(slots=True)
class Notice:
    """Something the PDF prints that the text pipeline could not turn into prose.

    Surfaced to the reviewer on /kontrola instead of being dropped: a footnote
    line with nowhere to go, or - once the web view grows the ability to say so
    - a graphic or table sitting in the body of a provision.
    """

    kind: str
    page: int
    line_index: int | None
    #: In PDF user space (origin bottom-left), like ``PdfLine.bbox_y0/y1`` -
    #: what a "#zoom=...,left,top" link into the source PDF needs.
    bbox: tuple[float, float, float, float]
    detail: str


@dataclass(slots=True)
class PdfDocument:
    page_count: int
    body_size: float
    #: How many lines of a notice precede the act.  Zero for a file that
    #: is the act alone, which is the usual case.
    front_matter: int = 0
    lines: list[PdfLine] = field(default_factory=list)
    footnotes: list[Footnote] = field(default_factory=list)
    margin_notes: list[str] = field(default_factory=list)
    indent_ladder: list[float] = field(default_factory=list)
    vocabulary: Counter[str] = field(default_factory=Counter)
    graphics: list[Graphic] = field(default_factory=list)
    notices: list[Notice] = field(default_factory=list)
    #: Index into ``lines`` -> the number of the footnote/margin note that line
    #: belongs to, so every line can be traced to a home even outside the tree.
    footnote_line_numbers: dict[int, int] = field(default_factory=dict)
    margin_line_numbers: dict[int, int] = field(default_factory=dict)
    #: The pages of a whole Dziennik Ustaw issue that carry this act's
    #: position (`extract.position_range`), or `None` where the file is the
    #: act alone.  Kept so a check reading the file again reads the same pages.
    act_pages: set[int] | None = None
    #: Each page's `(width, height)` in points, for the pages that held any
    #: text.  Kept because pdfplumber's page goes out of scope once its glyphs
    #: are collected, and the visual check (`polish_law_toolkit.visual`) has to put a
    #: line's box onto a rendered bitmap.  Empty on a document built by hand,
    #: where the renderer reads the size from the PDF itself.
    page_sizes: dict[int, tuple[float, float]] = field(default_factory=dict)
    #: For a page set in two columns, how far its right column's lines were
    #: moved left into the left column's frame (`extract._order_columns`), so
    #: that a line's `x0`/`x1` - and the box stored from them - is only true on
    #: the page for the left column.  Absent for a one-column page.
    column_shifts: dict[int, float] = field(default_factory=dict)
    #: Whether the file's own text layer was judged damaged (`pdf.rescan`), whether
    #: or not it was read again from the page images.
    layer_damaged: bool = False

    @property
    def body_lines(self) -> list[PdfLine]:
        return [ln for ln in self.lines if ln.kind == "body"]

    @property
    def annex_lines(self) -> list[PdfLine]:
        return [ln for ln in self.lines if ln.kind == "annex"]

    @property
    def front_matter_lines(self) -> list[PdfLine]:
        """The notice that precedes the act, if there was one."""
        return [ln for ln in self.lines if ln.kind == "front_matter"]
