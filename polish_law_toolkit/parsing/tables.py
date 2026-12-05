"""The tables of an annex, as rows of cells.

An annex is mostly tables, and until now it was kept as the lines the PDF printed:
a row's cells joined with spaces, and a cell that wrapped onto a second line a row of
its own.  Read like that a table cannot be checked row by row, and an editor that is
given it as text cannot draw it.  The reader of the PDF keeps each line's cells
(`PdfLine.cells`: the glyphs cut at every gap as wide as a column's); this module
puts them back into a grid.

The result is written into the annex's text as rows of cells joined with a tab,
the rows with a newline.  It is the least that does not break anything that reads the
text as words (a tab is white space), and what `web.export.tables` takes apart again
to draw a `<table>`.  A line that is not part of a table stays the line it was.

The grid is a reading, not a measurement: columns are where cells begin, to within a
few points, in enough rows to be a habit; a line with fewer cells than the table has
columns is the second line of a cell of the row above it.  Where a table is too
ragged for that - cells that begin all over the page, numbers set flush right - the
reading finds no columns, and the table stays as it was.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass, field
from typing import NamedTuple

#: How far apart, in points, two cells' left edges may lie and still be one column.
COLUMN_BAND = 6.0

#: How far apart two cells' right edges may lie and still be one right-aligned column
#: (the amounts of a table: "36 zł", "242 zł", "1193 zł" do not begin at one x, they end at one).
RIGHT_BAND = 2.5

#: A table has at least this many rows with more than one cell.
MIN_ROWS = 3

#: A column is the edge of at least this many cells.
MIN_COLUMN_SUPPORT = 3

TAB = "\t"

#: Where a row without a rule under it begins: a line that opens the first column after
#: a gap of this many line heights from the line before it (`read_ruled`).
SUBROW = 1.5

#: How far into a line its text sits, as a share of its size, for the middle of the letters.
MIDDLE = 0.6

#: A list marker the text hangs from: "1)", "a)", "(2)".  It is cut off the text by the
#: gap the hanging indent leaves, and is not a cell of its own.
_MARKER = re.compile(r"^\(?[0-9a-zA-Z]{1,3}\)$")


def _cells_of(line) -> tuple:
    """A line's cells; a line made without them (read from a file written before the field was) has none."""
    return getattr(line, "cells", ())


def _joined(cells):
    """A line's cells with a list marker put back with the words it opens."""
    out = []
    for x0, x1, text in cells:
        if out and out[-1][3]:
            out[-1] = (out[-1][0], x1, f"{out[-1][2]} {text}", False)
        else:
            out.append((x0, x1, text, bool(_MARKER.match(text))))
    return [(x0, x1, text) for x0, x1, text, _ in out]


def _clusters(values: list[float], band: float) -> list[list[float]]:
    out: list[list[float]] = []
    for x in sorted(values):
        if out and x - out[-1][-1] <= band:
            out[-1].append(x)
        else:
            out.append([x])
    return out


def _columns(rows: list[list]) -> list[tuple[str, float]]:
    """The columns of a table as `("l", left edge)` or `("r", right edge)`, from left to right.

    Left edges are counted on the cells that follow another on their line, and on the
    leftmost cell of the table: the first cell of a line may stand anywhere an
    indentation puts it.  Where cells share a right edge and no left one (amounts set
    flush right) that edge is the column.
    """
    later = [c for row in rows for c in row[1:]]
    firsts = [row[0] for row in rows if len(row) > 1]
    columns: list[tuple[str, float]] = []
    left = [min(c) for c in _clusters([c[0] for c in later], COLUMN_BAND) if len(c) >= MIN_COLUMN_SUPPORT]
    columns += [("l", x) for x in left]
    if firsts:
        origin = min(c[0] for c in firsts)
        if not any(abs(origin - x) <= COLUMN_BAND for x in left):
            columns.append(("l", origin))
    for cluster in _clusters([c[1] for c in later], RIGHT_BAND):
        if len(cluster) < MIN_COLUMN_SUPPORT:
            continue
        near = [c for c in later if abs(c[1] - cluster[-1]) <= RIGHT_BAND]
        if any(abs(c[0] - x) <= COLUMN_BAND for c in near for x in left):
            continue    # they begin at one x as well: the left edge already says it
        columns.append(("r", cluster[-1]))
    return sorted(columns, key=lambda c: c[1] if c[0] == "r" else c[1])


def _column_of(cell, columns: list[tuple[str, float]]) -> int:
    """The column a cell belongs to: the one whose edge it keeps to, else the last that starts before it."""
    x0, x1, _ = cell
    best, distance = None, 1e9
    for index, (side, edge) in enumerate(columns):
        d = abs(x0 - edge) if side == "l" else abs(x1 - edge)
        limit = COLUMN_BAND if side == "l" else RIGHT_BAND
        if d <= limit and d < distance:
            best, distance = index, d
    if best is not None:
        return best
    at = 0
    for index, (side, edge) in enumerate(columns):
        if x0 >= edge - COLUMN_BAND and (side == "l" or x0 >= edge - 40):
            at = index
    return at


def read_table(lines: list) -> list[str] | None:
    """The rows of a table made of `lines` as tab-joined text, or `None` if it reads as no table."""
    cell_rows = [_joined(_cells_of(ln)) for ln in lines]
    wide = [r for r in cell_rows if len(r) > 1]
    if len(wide) < MIN_ROWS:
        return None
    columns = _columns(cell_rows)
    if len(columns) < 2:
        return None
    rows: list[list[str]] = []
    for cells in cell_rows:
        placed = [(_column_of(c, columns), c[2]) for c in cells]
        # A line of a single cell goes on with the row above, in the column it stands in:
        # the second line of a cell.
        if rows and len(placed) == 1:
            column, text = placed[0]
            rows[-1][column] = f"{rows[-1][column]} {text}".strip()
            continue
        row = [""] * len(columns)
        for column, text in placed:
            row[column] = f"{row[column]} {text}".strip()
        rows.append(row)
    # A column no row put anything in was a guess of the page's other tables (the page
    # may carry several, set differently); it is not drawn.
    used = [i for i in range(len(columns)) if any(row[i] for row in rows)]
    return [TAB.join(row[i] for i in used) for row in rows]


def table_runs(lines: list) -> list[tuple[int, int]]:
    """Where the tables are in `lines`: `(start, end)` index pairs, end exclusive.

    A run starts at a line with more than one cell and goes on through the lines that
    have, and through a line of one cell that stands where a cell of the run stood (the
    second line of a cell); it ends where neither is so.
    """
    runs: list[tuple[int, int]] = []
    i = 0
    while i < len(lines):
        if len(_cells_of(lines[i])) < 2:
            i += 1
            continue
        edges: Counter[int] = Counter()
        start = j = i
        last_wide = i
        while j < len(lines):
            cells = _cells_of(lines[j])
            if len(cells) > 1:
                last_wide = j
                for x0, _x1, _t in cells:
                    edges[round(x0 / COLUMN_BAND)] += 1
            elif not (cells and any(edges[round(cells[0][0] / COLUMN_BAND) + d] for d in (-1, 0, 1))):
                break
            j += 1
        runs.append((start, last_wide + 1))
        i = max(j, last_wide + 1)
    return runs


#: Separates the paragraphs of one cell of a ruled table, within its tab-joined row.
#: A cell that holds a list is several paragraphs: "1) …", "2) …", a dash on a line of
#: its own.  The paragraph separator is a character no PDF prints, and a text reader
#: that splits on white space keeps it inside the cell (it is not a tab or a newline).
PARAGRAPH = "\u2029"

#: A line that opens a paragraph of its own in a cell: "1)", "a)", "(2)", a dash.
_ITEM = re.compile(r"^(\(?[0-9a-zA-Z]{1,3}\)|[–-])\s")


def spaced_cells(line) -> list[tuple[float, float, str]]:
    """A line's cells with the spaces its text has in them.

    The cells are cut at the gaps between the glyphs, and a word that is not cut out of
    its neighbour has no space in the cell ("Urządzeniado") though its line has one.
    The line's `text` is the authority on the spacing, and it is the cells' glyphs in
    order with the spaces between them, so the cells are cut from it again.  A line the
    two do not agree on keeps its cells as they are.
    """
    cells = _cells_of(line)
    text = getattr(line, "text", "")
    if not cells:
        return [(line.x0, line.x1, text)] if text.strip() else []
    out: list[tuple[float, float, str]] = []
    at = 0
    for x0, x1, cell in cells:
        want = re.sub(r"\s", "", cell)
        got: list[str] = []
        k = 0
        while k < len(want):
            if at >= len(text):
                return list(cells)
            ch = text[at]
            if ch.isspace():
                got.append(ch)
            elif ch == want[k]:
                got.append(ch)
                k += 1
            else:
                return list(cells)
            at += 1
        out.append((x0, x1, "".join(got).strip()))
    if text[at:].strip():
        return list(cells)
    return out


def _band(middle: float, edges: tuple[float, ...]) -> int | None:
    """The index of the row (between two horizontal rules) a middle lies in, or None."""
    k = bisect_right(edges, middle) - 1
    return k if 0 <= k < len(edges) - 1 else None


#: A cell of a table that spans, in the text of its row: `SPAN`, `rows,columns`, `SPAN`,
#: then the cell's own text.  A cell that spans one row and one column has no prefix.
#: The character is invisible and no PDF prints it; it is not white space, so a reader that
#: splits the text into words keeps it with the cell's first word, which is what it is for.
SPAN = "\u2063"
_SPAN = re.compile(SPAN + r"(\d+),(\d+)" + SPAN)


def span_prefix(rowspan: int, colspan: int, always: bool = False) -> str:
    """What stands before the text of a cell that spans `rowspan` rows and `colspan` columns.

    A cell of one box has none, except where `always` is set: a row that is one cell only (the
    rest are covered by cells above it) has no tab to be known as a row by, so it takes the prefix.
    """
    return f"{SPAN}{rowspan},{colspan}{SPAN}" if always or rowspan > 1 or colspan > 1 else ""


def split_span(cell: str) -> tuple[int, int, str]:
    """A cell of a row as `(rowspan, colspan, text)`; the inverse of `span_prefix`."""
    m = _SPAN.match(cell)
    return (int(m.group(1)), int(m.group(2)), cell[m.end():]) if m else (1, 1, cell)


def is_row(line: str) -> bool:
    """Whether a line of an annex's text is a row of a table."""
    return TAB in line or line.startswith(SPAN)


#: A line that opens a paragraph of its own in a cell: a list marker ("1)", "a)", "(2)"
#: or a dash), the "*)" of a note, a "[17." or "<17." that opens a bracketed entry.
_OPENS = re.compile(r"^(\*\)|[\[<]\d)")

#: The number a row of a table begins with: "5", "9b.", "[17.", "II." - the first line of a row;
#: what does not begin so is the rest of a row the page broke.  "12 zł" is an amount, not a number.
_ORDINAL = re.compile(r"^([\[<]?\d+[a-z]{0,3}\.(\s|$)|[\[<]?\d+[a-z]{0,3}$|[IVXL]+\.(\s|$))")

#: A numbered line of a list in a cell: "9b. Przyjęcie ...".
_MAIN = re.compile(r"^[\[<]?\d+[a-z]{0,3}\.\s")

#: Lines of one cell that stand further apart than this many line heights are two paragraphs
#: ("539 zł" and "14 zł" are two rates, not one rate on two lines); a line that goes on in
#: lower case is allowed `CONTINUED_GAP`, its sentence is not over.
PARAGRAPH_GAP = 1.45
CONTINUED_GAP = 2.1

#: Two pieces of one column that the reader cut a word in half between - the columns of a
#: row stand at slightly different line pitches, so the line grouping can tear a word in two
#: ("przeznacz" and "ony") - lie this far apart (points) along the line and on lines this far
#: apart (points); they are one word again.
TORN_X = 1.6
TORN_Y = 6.0

#: A column that goes with the list of the column beside it, row by row, has paragraphs
#: that are nearly all level with a line of the list (`VALUE_PRECISION`), and the list has
#: a paragraph of the column level with at least this share of its own lines (`VALUE_COVERAGE`).
#: A list of the same length standing elsewhere (the exemptions of a whole provision) does not
#: pass: a dense list has a line level with anything.
VALUE_PRECISION = 0.8
VALUE_COVERAGE = 0.5
SHORT_VALUE = 16

#: An amount that stands this near (points) to a line of the list it belongs to is the amount of
#: that line: set in the middle of a cell of several lines it starts above the line of a short item.
NEAR = 8.0

#: The lines of a cell that stand within this many points of one another are one visual line.
SAME_LINE = 2.5

#: A line a sub-row's opening line is level with, however the pitch of its column drifts.
LEVEL = 3.0

#: The rows of a header of a table are taken as repeated on the next page when they read the
#: same; at most this many leading rows are looked at.
HEADER_ROWS = 4

#: A table with this share of ordinals in the first cell of its rows is a numbered one: a row
#: that does not begin with one is the rest of the row the page broke.
NUMBERED = 0.6


class _Frag(NamedTuple):
    """The text of one cell on one line of the PDF."""
    page: int
    top: float
    size: float
    x0: float
    x1: float
    column: int
    text: str


@dataclass
class _Band:
    """The space between two horizontal rules of one page's table, and the text in it."""
    frags: list[_Frag] = field(default_factory=list)


def _page_bands(lines: list, ruling) -> tuple[list[_Band], list[str]]:
    """The bands of a ruled table on one page, and the text beside the grid."""
    bands = [_Band() for _ in range(len(ruling.ys) - 1)]
    outside: list[str] = []
    for line in lines:
        band = _band(line.top + line.size * MIDDLE, ruling.ys)
        pieces: dict[int, list[tuple[float, float, str]]] = {}
        beside: list[str] = []
        for x0, x1, text in spaced_cells(line):
            column = _band((x0 + x1) / 2, ruling.xs)
            if band is None or column is None:
                beside.append(text)
            elif text.strip():
                pieces.setdefault(column, []).append((x0, x1, text))
        if band is not None:
            for column, found in sorted(pieces.items()):
                bands[band].frags.append(_Frag(
                    ruling.page, line.top, line.size, min(p[0] for p in found),
                    max(p[1] for p in found), column, " ".join(p[2] for p in found)))
        if beside:
            outside.append(" ".join(beside))
    return bands, outside


def _is_heading(frags: list[_Frag]) -> bool:
    """Whether a row has nothing but a title in it (a part of the table: "IV." and its name)."""
    return bool(frags) and all(f.column < 2 for f in frags) and any(f.column == 0 for f in frags)


def _signature(frags: list[_Frag], columns: int) -> tuple[str, ...]:
    """What each column of a band says, to tell a header printed again from a row."""
    return tuple(" ".join(f.text for f in frags if f.column == c) for c in range(columns))


def _opens_row(frags: list[_Frag]) -> bool:
    """Whether a band begins a row: with the number of one, or with text in the first column.

    The number may stand a line lower than the text beside it: a typesetter that centres it
    on a cell of two lines sets it on the second.

    The first column is the one that numbers the rows or, where the rows have none, names the part
    of the table a row belongs to; a row that has nothing there but a number in the second column
    ("9b. Przyjęcie ...") is a row too.
    """
    if not frags:
        return False
    first = min((f.page, f.top) for f in frags)
    return any((f.column == 0 or f.column == 1 and _ORDINAL.match(f.text))
               and (f.page, f.top) < (first[0], first[1] + 2 * f.size) for f in frags)


def _header_signatures(bands: list[_Band], columns: int, numbered: bool) -> list[tuple[str, ...]]:
    """The leading rows of the table's first page that are its header.

    The header ends at the row that numbers the columns ("1", "2", "3" ...), or where the
    first row with a number of its own begins; a table whose rows are not numbered has the
    first row for its header.
    """
    filled = [b for b in bands if b.frags][:HEADER_ROWS]
    numbering = tuple(str(c + 1) for c in range(columns))
    sigs = [_signature(b.frags, columns) for b in filled]
    if numbering in sigs:
        return sigs[:sigs.index(numbering) + 1]
    if numbered:
        head = []
        for band, sig in zip(filled, sigs):
            if _opens_row(band.frags):
                break
            head.append(sig)
        return head
    return sigs[:1]


def _repeated_head(bands: list[_Band], header: list[tuple[str, ...]], columns: int) -> int:
    """How many leading bands of a page go over the header again (they are not rows)."""
    filled = [k for k, b in enumerate(bands) if b.frags]
    if not header or not filled:
        return 0
    sigs = [_signature(bands[k].frags, columns) for k in filled]
    if sigs[:len(header)] == header:
        return filled[len(header) - 1] + 1
    numbering = tuple(str(c + 1) for c in range(columns))
    if header[-1] == numbering and sigs[0] == numbering:
        return filled[0] + 1
    return 0


@dataclass
class _Unit:
    """One row of the table as the rules draw it: its text, and how that falls into sub-rows."""
    frags: list[_Frag] = field(default_factory=list)
    starts: list[tuple[int, float]] = field(default_factory=list)
    split: set[int] = field(default_factory=set)
    #: The row an entry of a column that goes with the list belongs to, by `id` of its first piece
    #: and the pieces that follow it (`_sub_rows`); the pieces of the list itself go by place.
    assigned: dict[int, int] = field(default_factory=dict)

    @property
    def rows(self) -> int:
        return len(self.starts)

    def row_of(self, frag: _Frag) -> int:
        if id(frag) in self.assigned:
            return self.assigned[id(frag)]
        at = bisect_right(self.starts, (frag.page, frag.top + LEVEL)) - 1
        return max(at, 0)


def _join_torn(frags: list[_Frag]) -> list[_Frag]:
    """The pieces of a word that the line grouping tore apart, put back together."""
    out: list[_Frag] = []
    for f in sorted(frags, key=lambda f: (f.column, f.page, f.top, f.x0)):
        for k, m in enumerate(out):
            if m.column != f.column or m.page != f.page or abs(f.top - m.top) >= TORN_Y:
                continue
            if abs(f.x0 - m.x1) < TORN_X:
                out[k] = m._replace(x1=f.x1, text=m.text + f.text, size=max(m.size, f.size))
                break
            if abs(f.x1 - m.x0) < TORN_X:
                out[k] = m._replace(x0=f.x0, text=f.text + m.text, top=min(m.top, f.top),
                                    size=max(m.size, f.size))
                break
        else:
            out.append(f)
    return sorted(out, key=lambda f: (f.page, f.top, f.column))


#: A piece that is only a number or a code ("2,5", "101", "1 000"): where a table sets its rows one
#: to a line with no rule between them, the codes are what the lines hang from.
_CODE = re.compile(r"^\d+(?:[ ,.]\d+)*$")


def _opens_item(text: str) -> bool:
    """Whether a piece of a cell begins a line of a list: "1)", "a)", "9b.", or a code on a line of its own."""
    return bool(_ITEM.match(text) or _MAIN.match(text) or _CODE.match(text))


def _level(a: _Frag, b: _Frag) -> bool:
    """Whether two pieces stand on one line of the page."""
    return a.page == b.page and abs(a.top - b.top) < SAME_LINE


def _entries(frags: list[_Frag], list_lines: list[_Frag]) -> list[_Frag]:
    """The pieces of one column that open an entry: a paragraph (see `_flow`), or a line of
    its own beside a line of the list `list_lines`.

    Amounts that stand one under another at the pitch of the lines ("44 zł", "100 zł") are
    not paragraphs by their gap; they are entries because each stands level with a line of the
    list it belongs to.  A line that goes on in lower case, or an amount that goes on under
    its "równowartość", does not open one.
    """
    out, prev = [], None
    body = max((f.size for f in frags), default=0.0)
    for f in frags:
        if prev is None or _begins(f, prev, body) or (
                not _goes_on(f, prev) and any(_level(m, f) for m in list_lines)):
            out.append(f)
        prev = f
    return out


def _goes_on(f: _Frag, prev: _Frag) -> bool:
    """Whether `f` goes on with the sentence of `prev`: it begins in lower case ("równowartość",
    which opens an amount, apart) or `prev` is that word, waiting for its number."""
    return ((f.text[:1].islower() and not f.text.startswith("równowartość"))
            or prev.text.endswith("równowartość"))


def _begins(f: _Frag, prev: _Frag, body: float) -> bool:
    """Whether `f` opens a paragraph after `prev`: by what it says, or by the gap before it.

    Text set smaller than the table's body text (the notes under the amounts) is one paragraph
    however far apart its lines stand: its leading is the body's, a size and a half of a
    smaller type.
    """
    if _ITEM.match(f.text) or _OPENS.match(f.text):
        return True
    if f.page != prev.page or f.size < body - 0.5:
        return False
    limit = CONTINUED_GAP if _goes_on(f, prev) else PARAGRAPH_GAP
    return f.top - prev.top > limit * f.size


def _flow(frags: list[_Frag]) -> str:
    """The text of a cell: its lines as paragraphs.

    A line that opens an item starts one, and so does one that stands a gap away from the
    line before it; the rest go on with the paragraph.  A word split over a line's end with
    a hyphen is joined to the next line's start.
    """
    out: list[str] = []
    prev = None
    body = max((f.size for f in frags), default=0.0)
    for f in frags:
        if prev is None or _begins(f, prev, body):
            out.append(f.text)
        elif out[-1].endswith("-") and len(out[-1]) > 1 and out[-1][-2].isalpha():
            out[-1] = out[-1][:-1] + f.text
        else:
            out[-1] = f"{out[-1]} {f.text}"
        prev = f
    return PARAGRAPH.join(out)


_LEVELS = ((re.compile(r"^[\[<]?\d+[a-z]{0,3}\.\s"), 0), (re.compile(r"^\(?\d+[a-z]?\)"), 1),
           (re.compile(r"^\(?[a-z]{1,3}\)"), 2), (re.compile(r"^[–-]\s"), 3))


def _depth(text: str) -> int:
    """How deep a line of a list stands: "9b." is 0, "1)" 1, "a)" 2, a dash 3 (an unnumbered paragraph is 1)."""
    return next((level for pattern, level in _LEVELS if pattern.match(text)), 1)


def _row_heads(listed: list[_Frag], marked: set[int]) -> list[_Frag]:
    """The lines of a list that open a row of their own beside the amounts (`marked` are the lines that have one).

    A line with an amount of its own is a row.  So is one without it that stands as high as the
    row it follows or higher ("3) pozostałe" after "2) ..."), and one that heads the lines under
    it that have amounts ("2) podmiotu wykonującego działalność w zakresie:" over "a) ...", "b) ...").
    A line without an amount that stands deeper than the row it follows goes on with that row:
    "1) ..." under "48c." is its second paragraph, and "– od którego ... nie wniósł sprzeciwu" is
    the end of the item above it.
    """
    heads: list[_Frag] = []
    depths = [_depth(f.text) for f in listed]
    for i, f in enumerate(listed):
        if i == 0:
            heads.append(f)
            continue
        if not _opens_item(f.text) and id(f) not in marked:
            continue   # a paragraph that stands apart but is nobody's row: it goes on with the row above
        over = False
        for j in range(i + 1, len(listed)):
            if depths[j] <= depths[i]:
                break
            if id(listed[j]) in marked:
                over = True
                break
        if id(f) in marked or depths[i] <= _depth(heads[-1].text) or over:
            heads.append(f)
    return heads


def _beside_list(by_column: dict[int, list[_Frag]], anchor: int) -> tuple[list[_Frag], dict[int, dict[int, _Frag]]]:
    """The lines of the list that column `anchor` makes, and the columns that go with it row by row.

    A column goes with the list when its entries (`_entries`) stand level with the list's lines,
    nearly all of them (`VALUE_PRECISION`), and the list has an entry of the column beside at least
    `VALUE_COVERAGE` of its lines - or, where the column is a few short values (rates), every entry
    does.  A list of the same length standing elsewhere (the exemptions of a whole provision) does
    not pass: a dense list has a line level with anything.  Returns the list's lines and, for each
    column that goes with it, the line each of its entries stands beside.
    """
    column = by_column[anchor]
    if sum(1 for f in column if _opens_item(f.text)) < 2:
        return [], {}
    # The lines of the list an amount can stand beside: its numbered lines, and a paragraph
    # that has no number but stands apart ("Opłata skarbowa od wydania ... " under "3) pozostałe").
    body = max(f.size for f in column)
    listed = [f for i, f in enumerate(column) if _opens_item(f.text)
              or (i and _begins(f, column[i - 1], body))]
    matched: dict[int, dict[int, _Frag]] = {}   # column -> entry (by id) -> the line it stands beside
    for c, fs in by_column.items():
        if c == anchor:
            continue
        # A note under the amounts ("*) ...") is no entry of the column.
        entries = [f for f in _entries(fs, listed) if not f.text.startswith("*)")]
        beside: dict[int, _Frag] = {}
        for e in entries:
            near = [m for m in listed if m.page == e.page and abs(m.top - e.top) < NEAR]
            if near:
                beside[id(e)] = min(near, key=lambda m: abs(m.top - e.top))
        # A dash line that stands beside no line of the list goes on with the entry above it
        # ("Kioski towarowe ..." and, under it, "– trwale związane z gruntem").
        entries = [e for e in entries if id(e) in beside or e.text[:1] not in "–-"]
        marked = {id(m) for m in beside.values()}
        lone = len(beside) == 1 and any(m is not listed[0] for m in beside.values())
        short = len(beside) == len(entries) and all(len(e.text) <= SHORT_VALUE for e in entries)
        if ((len(beside) >= 2 or lone) and len(beside) >= VALUE_PRECISION * len(entries)
                and len(beside) <= len(listed)
                and (lone or short or len(marked) >= VALUE_COVERAGE * len(listed))):
            matched[c] = beside
    return listed, matched


def _sub_rows(unit: _Unit, columns: int) -> None:
    """Fill `unit.starts` and `unit.split`: the rows inside a band that has no rule between them.

    Some tables rule only their columns, not the rows between them: several rows lie in one
    space between two rules.  A piece that opens the first column, after a gap of more than
    `SUBROW` line heights from the line before it, opens a row of its own.

    Others rule a row for a provision and set its parts in sub-rows that the rules do not
    separate: the second column lists "1) ...", "2) ...", and the third gives each its rate
    on the same line.  Where at least two lines of the leftmost column that lists carry a
    paragraph of another column, those columns go with the list, row by row; the rest of the
    columns (an exemption that applies to the whole provision) stand beside all its rows.
    """
    frags = unit.frags
    if not frags:
        return
    starts = {(frags[0].page, frags[0].top)}
    for f in frags:
        if f.column != 0:
            continue
        above = [g.top for g in frags if g.page == f.page and g.top < f.top - SAME_LINE]
        if above and f.top - max(above) > SUBROW * f.size:
            starts.add((f.page, f.top))
    by_column = {c: [f for f in frags if f.column == c] for c in range(columns)}
    split = set(range(columns))
    mains = 0
    best = None
    # The leftmost column that lists lines and has others going with it is the one they hang from.
    # A column that lists lines but has nothing standing level with them ("2,5", "4,5" and "10"
    # over a table of codes that run to dozens) is passed over for the next one.
    # The exception is a column of codes further right that gives more rows: its lines are the
    # finest grain the rows have ("101", "102" ... under two rates that stand beside only some).
    for anchor in range(columns):
        listed, matched = _beside_list(by_column, anchor)
        if not matched:
            continue
        marked = {id(m) for beside in matched.values() for m in beside.values()}
        heads = _row_heads(listed, marked)
        if best is None:
            best = (anchor, matched, heads)
        elif all(_CODE.match(m.text) for m in listed) and len(heads) > len(best[2]):
            best = (anchor, matched, heads)
            break
    matched = {}
    if best is not None:
        anchor, matched, heads = best
        starts |= {(m.page, m.top) for m in heads}
        mains = sum(1 for m in heads if _depth(m.text) == 0)
        split = {anchor} | set(matched)
    merged: list[tuple[int, float]] = []
    for s_ in sorted(starts):
        if not merged or s_[0] != merged[-1][0] or s_[1] - merged[-1][1] >= LEVEL:
            merged.append(s_)
    # Columns that stand beside all the rows span them, unless none of them has anything in it
    # and the rows have numbers of their own: then there is no row they are the key of, and the
    # rows are independent ("52c." and "52d." standing in one band).
    if mains >= 2 and all(not by_column[c] for c in range(columns) if c not in split):
        split = set(range(columns))
    unit.starts, unit.split = merged, split
    for c, beside in matched.items():
        row = 0
        for f in by_column[c]:
            if id(f) in beside:
                m = beside[id(f)]
                row = max(bisect_right(merged, (m.page, m.top + LEVEL)) - 1, 0)
            unit.assigned[id(f)] = row


def _find(parent: dict, node):
    while parent.setdefault(node, node) != node:
        parent[node] = parent[parent[node]]
        node = parent[node]
    return node


def _reads_on(units: list[_Unit], members: set[tuple[int, int]]) -> bool:
    """Whether the text of a block of boxes is one text: each box's first line stands under the
    last line of the box above it at the pitch of a line of the same column.

    A name that wraps over two lines of a row the rules cut into two bands is one cell's text
    ("usługi w zakresie wyrobu" over "i naprawy naczyń blaszanych"), where the rows of a table set
    without borders are a paragraph apart, stand in columns of their own, or are numbers and
    items (a dash is no item here: names wrap before one), which are rows however close they stand.
    """
    frags = sorted(((f, u) for u, c in members for f in units[u].frags if f.column == c),
                   key=lambda fu: (fu[0].page, fu[0].top, fu[0].x0))
    for (prev, pu), (f, u) in zip(frags, frags[1:]):
        if f.column != prev.column:
            return False   # two columns side by side are two cells, whatever rules are missing
        if u != pu and (f.page != prev.page
                        or f.top - prev.top > (CONTINUED_GAP if _goes_on(f, prev) else PARAGRAPH_GAP) * f.size
                        or _CODE.match(f.text) or _OPENS.match(f.text)
                        or (_ITEM.match(f.text) and f.text[0] not in "–-")):
            return False
    return True


def read_grid(parts: list[tuple[list, object]]) -> tuple[list[str], list[str]]:
    """The rows of one ruled table made of `parts`, and the text that lies outside its grid.

    `parts` are the lines inside the rules of each page the table stands on, with the
    page's rulings, in the order of the pages.  A table that goes on over a page break is
    one table: the header the next page prints again is left out, and a row the break cut
    goes on in the next page's first band.

    Each cell of the grid is the text inside its box (`_flow`).  A box is the space between
    two horizontal rules and two vertical ones, but where a rule is not drawn (`Ruling.open_h`,
    `Ruling.open_v`) the boxes on its two sides are one cell, which spans them: its text is
    prefixed with `span_prefix` and the cells it covers are not in the row.  A band that holds
    several rows the rules do not separate is several rows (`_sub_rows`).  A row with no text
    in it is no row.  Text outside the grid - a margin note printed beside the table - is not
    a cell: it comes back as a line of its own, after the rows.
    """
    columns = len(parts[0][1].xs) - 1
    pages: list[list[_Band]] = []
    outside: list[str] = []
    for lines, ruling in parts:
        bands, beside = _page_bands(lines, ruling)
        pages.append(bands)
        outside.extend(beside)
    opening = [_opens_row(b.frags) for bands in pages for b in bands if b.frags]
    numbered = sum(opening) >= 3 and sum(opening) >= NUMBERED * len(opening)
    header = _header_signatures(pages[0], columns, numbered)

    units: list[_Unit] = []
    unit_of: dict[tuple[int, int], int] = {}
    last_filled: int | None = None
    seen_row = False
    for p, bands in enumerate(pages):
        skip = _repeated_head(bands, header, columns) if p else 0
        ruling = parts[p][1]
        for k, band in enumerate(bands):
            # A band whose cells the rules join all the way across is a title of its own ("Dwie osie").
            across = {e for e, r in ruling.open_v if r == k} >= set(range(1, columns))
            opens = _opens_row(band.frags) or (across and columns > 1)
            if k < skip:
                units.append(_Unit())
            elif (numbered and seen_row and band.frags and not opens
                  and not _is_heading(units[last_filled].frags)):
                # A band that does not begin with a number is the rest of the row before it: the
                # one the page break cut, or one a rule is drawn through ("4)" under "3)").
                units[last_filled].frags.extend(band.frags)
                unit_of[(p, k)] = last_filled
                continue
            else:
                units.append(_Unit(list(band.frags)))
                seen_row = seen_row or opens
            unit_of[(p, k)] = len(units) - 1
            if units[-1].frags:
                last_filled = len(units) - 1
    for unit in units:
        unit.frags = _join_torn(unit.frags)
        _sub_rows(unit, columns)

    parent: dict[tuple[int, int], tuple[int, int]] = {}
    for p, (_, ruling) in enumerate(parts):
        for k, c in ruling.open_h:
            a, b = _find(parent, (unit_of[(p, k - 1)], c)), _find(parent, (unit_of[(p, k)], c))
            parent[a] = b
        for k, r in ruling.open_v:
            a, b = _find(parent, (unit_of[(p, r)], k - 1)), _find(parent, (unit_of[(p, r)], k))
            parent[a] = b
    groups: dict[tuple[int, int], set[tuple[int, int]]] = {}
    for u in range(len(units)):
        for c in range(columns):
            groups.setdefault(_find(parent, (u, c)), set()).add((u, c))
    # Only a block of boxes is one cell; a group of any other shape is read as the boxes it is.  So
    # is a block with text in more than one of its boxes, unless the text reads on from one box
    # into the next (`_reads_on`): a rule that is not drawn there means a cell that spans only
    # when it is one cell's worth of text; where each box has its own, the table is set without
    # borders and the boxes are what they were.
    filled = {(u, f.column) for u, unit in enumerate(units) for f in unit.frags}
    nodes: list[set[tuple[int, int]]] = []
    for members in groups.values():
        us, cs = [u for u, _ in members], [c for _, c in members]
        block = {(u, c) for u in range(min(us), max(us) + 1) for c in range(min(cs), max(cs) + 1)}
        one_cell = members == block and (len(members & filled) <= 1 or _reads_on(units, members))
        nodes.extend([members] if one_cell else [{m} for m in members])

    base = [0]
    for unit in units:
        base.append(base[-1] + unit.rows)
    cells: list[list] = []   # [row, column, rowspan, colspan, text]
    for members in nodes:
        us, cs = [u for u, _ in members], [c for _, c in members]
        u0, u1, c0, c1 = min(us), max(us), min(cs), max(cs)
        if u0 == u1 and c0 == c1 and units[u0].rows > 1 and c0 in units[u0].split:
            for s in range(units[u0].rows):
                text = _flow([f for f in units[u0].frags if f.column == c0 and units[u0].row_of(f) == s])
                cells.append([base[u0] + s, c0, 1, 1, text])
            continue
        frags = [f for u in range(u0, u1 + 1) for f in units[u].frags if c0 <= f.column <= c1]
        rowspan = base[u1 + 1] - base[u0]
        if rowspan == 0:
            continue
        cells.append([base[u0], c0, rowspan, c1 - c0 + 1, _flow(sorted(
            frags, key=lambda f: (f.page, f.top, f.x0)))])

    total = base[-1]
    has_text = [False] * total
    for row, _, rs, _, text in cells:
        if text:
            has_text[row:row + rs] = [True] * rs
    kept = [r for r in range(total) if has_text[r]]
    at = {r: i for i, r in enumerate(kept)}
    anchored: dict[tuple[int, int], tuple[int, int, str]] = {}
    covered: set[tuple[int, int]] = set()
    for row, column, rs, cs, text in cells:
        inside = [at[r] for r in range(row, row + rs) if r in at]
        if not inside:
            continue
        anchored[(inside[0], column)] = (len(inside), cs, text)
        covered |= {(r, c) for r in inside for c in range(column, column + cs)}
    rows: list[str] = []
    for r in range(len(kept)):
        row = []   # (rowspan, colspan, text) of the cells of the row that are not covered
        for c in range(columns):
            if (r, c) in anchored:
                row.append(anchored[(r, c)])
            elif (r, c) not in covered:
                row.append((1, 1, ""))
        # A row that is one cell only has no tab to be known as a row by: it takes the prefix.
        rows.append(TAB.join(span_prefix(rs, cs, always=len(row) == 1) + text for rs, cs, text in row))
    return rows, outside


def read_ruled(lines: list, ruling) -> tuple[list[str], list[str]]:
    """The rows of a ruled table that stands on one page (`read_grid`)."""
    return read_grid([(lines, ruling)])


def ruled_runs(lines: list) -> list[tuple[int, int, object]]:
    """Where the lines stand in a ruled table: `(start, end, ruling)`, end exclusive.

    A run is consecutive lines that share one `ruling` (the `ruled` attribute of each
    line, `pdf.ruling.mark_rulings`).  A line without one is in no run.
    """
    runs: list[tuple[int, int, object]] = []
    i = 0
    while i < len(lines):
        ruling = getattr(lines[i], "ruled", None)
        if ruling is None:
            i += 1
            continue
        j = i + 1
        while j < len(lines) and getattr(lines[j], "ruled", None) == ruling:
            j += 1
        runs.append((i, j, ruling))
        i = j
    return runs


class RuledTable(NamedTuple):
    """A ruled table of an annex: where it stands in the lines and what it is made of."""
    start: int
    end: int
    #: The lines inside the rules of each page the table stands on, with that page's ruling.
    parts: list
    #: The lines between the pages of a table (a note set under its first page).
    between: list


#: A table that goes on from the page before begins this near the top of its page (points).
PAGE_TOP = 120.0


def ruled_tables(lines: list) -> list[RuledTable]:
    """The ruled tables of an annex, a table that goes on over a page break as one.

    A table that is longer than a page is drawn again on the next, with the same columns, from
    the top of the page.  Read page by page it is as many tables as pages, each with its
    own half rows; here the runs of the pages are put together when the next page's run
    begins at the top of its page with the columns of the one before it and nothing but the
    page before's own lines (notes under the table) stands between them.  How far down its
    page the earlier run reaches says nothing: a row too tall for what is left of a page
    moves to the next, and leaves the rest of the page empty.
    """
    runs = ruled_runs(lines)
    out: list[RuledTable] = []
    for start, end, ruling in runs:
        if out:
            last = out[-1]
            before = last.parts[-1][1]
            between = lines[last.end:start]
            if (ruling.page == before.page + 1 and ruling.top < PAGE_TOP
                    and len(ruling.xs) == len(before.xs)
                    and all(abs(a - b) < 2 * COLUMN_BAND for a, b in zip(ruling.xs, before.xs))
                    and all(getattr(ln, "page", before.page) == before.page for ln in between)):
                out[-1] = RuledTable(last.start, end, last.parts + [(lines[start:end], ruling)],
                                     last.between + between)
                continue
        out.append(RuledTable(start, end, [(lines[start:end], ruling)], []))
    return out
