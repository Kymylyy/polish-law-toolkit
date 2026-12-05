"""The whole reading, from bytes to a `PdfDocument`.

Where the act starts, which pages carry its position, what is front matter and
what is a graphic - then the stages above, in order.  This is the only
function in the package a caller normally names.
"""

from __future__ import annotations

import io
import re
from collections import Counter
from typing import Collection, Sequence

import pdfplumber

from .artefakty import strip_field_error
from .blocks import apply_blocks
from .classify import (MATH_FONT_RE, _build_indent_ladder, _classify, _mark_annex_zone,
                       _mark_centered)
from .lines import (_cluster_chars_into_lines, _dominant_size, _render_line,
                    _return_raised_marks_of_notes, split_cells, _split_columns,
                    find_margin_column, find_page_furniture, find_text_columns)
from .model import (ACT_OPENING_WORDS, Graphic, HEADER_RULE_TOP, PAGE_EDGE_MARGIN, PAGE_MARK,
                    Notice, PdfDocument, PdfLine, RUNNING_HEADER, SMALL_TYPE_STEP)
from . import rescan
from .ruling import mark_rulings
from .notes import _assemble_footnotes, _collect_margin_notes, build_vocabulary


# --------------------------------------------------------------------------- #
# entry point
# --------------------------------------------------------------------------- #


#: What a Polish act's own title block opens with, centred and alone on its line.
#: `ROZPORZĄDZENIE` is one too: the notice that publishes a regulation's
#: consolidated text prints itself first, with the regulation as its annex, and
#: without this its `1. Na podstawie art. 16 ust. 3 …` was read as provisions
#: of the regulation (two ustępy standing outside any `§`).
ACT_OPENERS = frozenset({"USTAWA", "KONSTYTUCJA", "KODEKS", "ROZPORZĄDZENIE"})


def act_starts_at(lines: list[PdfLine]) -> int | None:
    """Where the act itself begins, past any notice that precedes it.

    A notice publishing a consolidated text is its own
    document, and the act travels as its annex.  For the Sejm's modern
    typesetting the annex is the whole file and the act starts on line one, but
    the older notices print themselves first - the 1993 consolidation of
    the Corporate Income Tax Act runs to twelve pages before the act begins,
    and those pages quote whole repealed articles verbatim, complete with their
    own `Art. 29.` numbering.  Parsed as the act, that material becomes
    provisions the act never had.

    The boundary is the act's title block: `USTAWA`, centred and alone.
    """
    for index, line in enumerate(lines):
        if line.kind != "body" or not line.centered:
            continue
        if re.sub(r"\s+", "", line.text).upper() in ACT_OPENERS:
            return index
    # The 1990s Dziennik Ustaw sets the title letter-spaced across the gutter
    # of a two-column page, so the column split tears it in two: `USTA` in one
    # column and `WA` in the other, neither of them an opener.  Both halves
    # sit on one baseline, which is what puts them back together; without it
    # nothing before the act is set aside, and the tail of the previous act on
    # the same page becomes the first articles of this one.
    for index, line in enumerate(lines):
        if line.kind != "body":
            continue
        head = re.sub(r"\s+", "", line.text).upper()
        for opener in ACT_OPENERS:
            if len(head) >= 3 and opener.startswith(head) and head != opener:
                rest = opener[len(head):]
                if any(other.kind == "body" and other.page == line.page
                       and abs(other.top - line.top) < 4
                       and re.sub(r"\s+", "", other.text).upper() == rest
                       for other in lines):
                    return index
    return None


#: The running header naming which Dziennik Ustaw positions a page carries -
#: `Dziennik Ustaw Nr 21 -368 -Poz. 85 i 86`, or `... Poz. 86` once the tail of
#: the position before it has ended.  Non-greedy between the two anchors:
#: what sits between them varies (a page number, a dash, both, or neither).
#: Case-insensitive like `JOURNAL_HEAD`: a head set `poz. 535` was furniture
#: to one and named no position to the other, so the page inherited the
#: positions of the page before it.
_JOURNAL_HEADER_RE = re.compile(r"Dziennik Ustaw\b.*?Poz\.\s*(?P<nums>[\d\s.i,]+)", re.I)

#: The masthead of an issue's first page names its position on a line of its
#: own - `Poz. 1685` under "DZIENNIK USTAW / RZECZYPOSPOLITEJ POLSKIEJ / Warszawa,
#: dnia …" - and carries no running header at all.  Read only as a header, that
#: page named no position, and every line of it was set aside as another act's:
#: the O and I renditions of the GloBE act lost art. 1 and the start of art. 2.
_MASTHEAD_POSITION_RE = re.compile(r"^\s*Poz\.\s*(?P<num>\d+)\s*$", re.I)

#: Older issues print the position as a bare number over the act it opens -
#: "930" over "USTAWA" on the first page of the Dziennik Ustaw that published
#: the KKS - with no "Poz." to it and no running header on the page.  Taken
#: for a position only straight above the name of an act, where a bare
#: number is nothing else; read as nothing, it left the page to the position
#: before, and the KKS, the Ordynacja, both income tax acts and the ryczałt
#: as published lost their opening pages, art. 1 among them.
_BARE_POSITION_RE = re.compile(r"^\s*(?P<num>\d{1,5})\s*$")


def position_pages(lines: Sequence[PdfLine],
                   from_masthead: dict[int, PdfLine] | None = None) -> dict[int, set[int]]:
    """Which Dziennik Ustaw positions each page's running header names.

    Read from each page's own header line where it has one; a page whose
    header cannot be read at all - a print gap, or a rule mistaken for text -
    inherits the positions of the page before it, the same assumption
    `_mark_front_matter` already makes about a page with no header of its own.

    `from_masthead`, where given, collects the pages that got a position only
    from a masthead line, with that line - a reading worth showing a person.
    """
    pages: dict[int, set[int]] = {}
    current: set[int] = set()
    has_header: set[int] = set()
    for index, line in enumerate(lines):
        match = _JOURNAL_HEADER_RE.search(line.text or "")
        if match:
            has_header.add(line.page)
            found = {int(n) for n in re.findall(r"\d+", match.group("nums"))}
            if found:
                current = found
        if line.page not in pages:
            pages[line.page] = set(current)
        # Only a page with no running header of its own can be a masthead
        # page (see `_MASTHEAD_POSITION_RE`'s docstring) - a stray line that
        # happens to read "Poz. N" on its own, or a bare number over an
        # act's name (`_bare_position`), on a page that already has a
        # running head, is not one.
        masthead = None
        if line.page not in has_header:
            masthead = (_MASTHEAD_POSITION_RE.match(line.text or "")
                       or _bare_position(lines, index))
        if masthead:
            # Added to what the page already names, not put in its place: the
            # position starts on this page, the one before it may end here.
            number = int(masthead.group("num"))
            if from_masthead is not None and number not in pages[line.page]:
                from_masthead[line.page] = line
            pages[line.page].add(number)
            current = current | {number}
    return pages


def _bare_position(lines: Sequence[PdfLine], index: int) -> re.Match | None:
    """A bare position number, if a line naming an act stands just under it.

    Under it on the page, not next in reading order: the number is set in
    the left column's margin and the act's name centred across the page, and
    once the page is read column by column the whole left column comes
    between them.
    """
    line = lines[index]
    bare = _BARE_POSITION_RE.match(line.text or "")
    if not bare:
        return None
    for other in lines:
        if (other.page == line.page and 0 < other.top - line.top <= _UNDER_THE_NUMBER
                and re.sub(r"\s+", "", other.text or "").upper() in ACT_OPENING_WORDS):
            return bare
    return None


#: How far under a bare position number, in points, the act's name may stand.
_UNDER_THE_NUMBER = 40.0


def position_range(lines: Sequence[PdfLine], position: int) -> set[int]:
    """The pages of a Dziennik Ustaw issue that carry one position.

    An `O`/`I` rendition for an act old enough to predate one-position-at-a-
    time renditions is the *whole issue* of the journal - several acts long,
    typically in two columns - and its running header says which positions
    each page carries.  Reading the whole issue as the act would invent
    provisions from whatever else the issue prints alongside it; reading only
    the first page naming the position would cut the act off wherever a later
    position's tail happens to start.
    """
    return {page for page, positions in position_pages(lines).items()
           if position in positions}


def _mark_outside_position(lines: list[PdfLine], position: int) -> tuple[int, set[int]]:
    """Set aside body text on pages that are not part of `position`.

    Mirrors `_mark_front_matter`: nothing is discarded, since a neighbouring
    position is still evidence of what surrounds the act, just not the act
    itself.  If the header cannot be read on *any* page - `position_range`
    comes back empty - nothing is marked at all: a parser that can find
    nothing to keep is safer than one that keeps nothing, and this must not
    turn "could not tell" into "wiped the document".

    Returns how many lines were set aside, and the pages kept.  Both halves
    of the decision are written on the lines for a person to check
    (`PdfLine.parser_notes`): a page taken on the strength of its masthead
    alone, and a page set aside inside the act's own run of pages or right
    next to it - which is where the GloBE act's first page, art. 1 included,
    was set aside as another act's.  Pages further off, deep in someone
    else's act, are not listed; there is no doubt about those to settle.
    """
    masthead_pages: dict[int, PdfLine] = {}
    by_page = position_pages(lines, masthead_pages)
    wanted = {page for page, positions in by_page.items() if position in positions}
    if not wanted:
        return 0, wanted
    for page, line in masthead_pages.items():
        if page in wanted:
            line.parser_notes.append((
                "masthead_page",
                f"strona {page} nie ma nagłówka bieżącego; do poz. {position} "
                f"przypisano ją według winiety „{line.text.strip()}”"))
    near = set(range(min(wanted) - 1, max(wanted) + 2))
    marked = 0
    noted: set[int] = set()
    for line in lines:
        if line.kind == "body" and line.page not in wanted:
            line.kind = "front_matter"
            line.set_aside_by = "outside_position"
            marked += 1
            if line.page in near and line.page not in noted:
                noted.add(line.page)
                named = sorted(by_page.get(line.page, ()))
                line.parser_notes.append((
                    "outside_position",
                    f"strona {line.page} nosi w nagłówku "
                    f"{'poz. ' + ', '.join(map(str, named)) if named else 'żadną pozycję'}, "
                    f"nie poz. {position}; jej tekst odłożono jako inny akt"))
    return marked, wanted


def _bounds_by_position(lines: list[PdfLine], position: int) -> tuple[int, int] | None:
    """Where `position` begins and ends in an issue that prints several acts.

    The oldest originals are the whole issue of the Dziennik Ustaw, a dozen
    acts in a row, each opened by its bare position number over a bare
    `USTAWA` - neither of them centred in a scan, which is why the usual
    boundary (`act_starts_at`) finds nothing there, or the wrong act.  The
    number is what names the act, so the span is from our number to the next
    number that stands over a title.
    """
    def opener_at(index: int) -> bool:
        for later in lines[index + 1:index + 3]:
            if later.kind == "body":
                return re.sub(r"\s+", "", later.text).upper() in ACT_OPENERS
        return False

    marks = [i for i, ln in enumerate(lines)
             if ln.kind == "body" and _BARE_POSITION_RE.match(ln.text) and opener_at(i)]
    for at, index in enumerate(marks):
        if int(lines[index].text) == position:
            end = marks[at + 1] if at + 1 < len(marks) else len(lines)
            return index, end
    return None


def _mark_front_matter(lines: list[PdfLine], position: int | None = None) -> int:
    """Set aside whatever precedes the act, and say how much there was.

    Not discarded: the notice states the date the consolidated text
    speaks from and lists the changes it incorporates, which is exactly what
    dates a version and says what it should contain.  It is simply not the act.
    """
    bounds = _bounds_by_position(lines, position) if position is not None else None
    if bounds is not None:
        start, end = bounds
        marked = 0
        title = next(ln for ln in lines[start + 1:] if ln.kind == "body")
        for index, line in enumerate(lines):
            if line.kind != "body":
                continue
            if (index < start or index >= end
                    or (line.page == title.page and index > start
                        and line.top < title.top - 2)):
                line.kind = "front_matter"
                line.set_aside_by = "before_act" if index < end else "after_act"
                marked += 1
        return marked
    start = act_starts_at(lines)
    if not start:
        return 0
    marked = 0
    for line in lines[:start]:
        if line.kind == "body":
            line.kind = "front_matter"
            line.set_aside_by = "before_act"
            marked += 1
    # On a two-column page the title may sit mid-page, with the previous act's
    # tail above it in *both* columns; reading order puts the right column's
    # tail after the title, so whatever is printed higher than the title on its
    # own page is also before the act.
    title = lines[start]
    for line in lines[start + 1:]:
        if line.page != title.page:
            break
        if line.kind == "body" and line.top < title.top - 2:
            line.kind = "front_matter"
            line.set_aside_by = "before_act"
            marked += 1
    return marked


#: A repeated thin rule under the running header is recognised by recurring at
#: (almost) the same site on most pages, not by a page-geometry constant that
#: would only hold for one typesetting.
_HEADER_RULE_SHARE = 0.5
#: How much of the page's width a rule must span to be a candidate running-
#: header rule at all - wide enough to separate it from a fraction bar, which
#: spans a formula rather than the full text column.
_HEADER_RULE_WIDTH_SHARE = 0.6


def _page_graphics(page) -> list[Graphic]:
    """One page's drawn graphics - read while the page is open, so the
    document is never held parsed in full (see `_collect_rows`)."""
    raw: list[Graphic] = []
    for kind, items in (
        ("rect", page.rects),
        ("line", page.lines),
        ("curve", page.curves),
        ("image", page.images),
    ):
        for it in items:
            raw.append(Graphic(
                kind=kind,
                page=page.page_number,
                x0=float(it["x0"]),
                x1=float(it["x1"]),
                top=float(it["top"]),
                bottom=float(it["bottom"]),
            ))
    return raw


def _collect_graphics(raw: list[Graphic], widths: dict[int, float],
                      page_count: int) -> list[Graphic]:
    """Every page's graphics, minus the rule under the running header.

    `raw` is `_page_graphics` of every page and `widths` each page's width.
    Used to take the open PDF and walk its pages itself, before the glyphs
    were read - and a pdfplumber page keeps everything it parsed until it is
    closed, so for that moment the whole document sat parsed in memory at
    once: 744 MB at the peak for 182 pages, enough for a 440-page code to
    force an 8 GB machine to restart.
    """
    site_counts: Counter[tuple[int, int]] = Counter()
    for g in raw:
        if (
            g.kind in ("rect", "line")
            and g.top < HEADER_RULE_TOP
            and (g.x1 - g.x0) > widths.get(g.page, 0.0) * _HEADER_RULE_WIDTH_SHARE
        ):
            site_counts[(round(g.x0), round(g.top))] += 1

    threshold = max(3, int(_HEADER_RULE_SHARE * page_count))
    header_sites = {site for site, n in site_counts.items() if n >= threshold}
    return [
        g
        for g in raw
        if not (
            g.kind in ("rect", "line")
            and g.top < HEADER_RULE_TOP
            and (g.x1 - g.x0) > 0
            and (round(g.x0), round(g.top)) in header_sites
        )
    ]


def _order_columns(
    raw_lines: list[tuple[PdfLine, float, float]], gutters: dict[int, float],
    shifts: dict[int, float] | None = None, margin_x: float | None = None,
) -> list[tuple[PdfLine, float, float]]:
    """Put a two-column page's lines into reading order, in one frame of x.

    Two things, and the second matters as much as the first.

    A page of two columns is read down the left one and then down the right,
    while clustering gives the lines in baseline order - left segment, right
    segment, left segment - so the two columns alternate sentence by sentence.

    And the two columns are two frames of reference.  Indentation is what
    carries the hierarchy here: a line further right is nested deeper, and the reader of a quoted passage closes a pending one on a line that is *not*.
    Measured absolutely, every line of the right column sits some three
    hundred points right of every line of the left, so each of them read as a
    continuation of whatever the left column had open, and eighteen of one act's twenty-three passages disappeared into one payload.  The right
    column is shifted into the left column's frame so that a step of
    indentation means the same thing on both halves of the page.

    The shift is a loss of information for whoever draws a line's box on the
    page afterwards - the right column's lines now claim to sit over the left -
    so it is reported in `shifts`, page by page, and ends up in
    `PdfDocument.column_shifts`.

    A line in the margin column (`margin_x`) belongs to neither column.  The gutter
    is also a guess: a page of an act with a margin column that has none of its own
    is given the median of the pages that do (the annex tables of the 2006 stamp-duty
    act have a "corridor" between their columns, and so lent one to its first eleven
    pages), and the notes, being to the right of that guess, were taken for a right-
    hand column and shifted three hundred points left - out of the margin, into the
    text, where "Opracowano na podstawie: ..." was then read as part of art. 2.  They
    stay where they stand.
    """
    by_page: dict[int, list[tuple[PdfLine, float, float]]] = {}
    for item in raw_lines:
        by_page.setdefault(item[0].page, []).append(item)

    ordered: list[tuple[PdfLine, float, float]] = []
    for page_no in sorted(by_page):
        items = by_page[page_no]
        gutter = gutters.get(page_no)
        if gutter is None:
            ordered.extend(items)
            continue
        notes = [i for i in items if margin_x is not None and i[0].x0 >= margin_x - 1.0]
        items = [i for i in items if i not in notes]
        left = [i for i in items if i[0].x0 < gutter]
        right = [i for i in items if i[0].x0 >= gutter]
        if left and right:
            shift = (min(i[0].x0 for i in right) - min(i[0].x0 for i in left))
            for line, _w, _h in right:
                line.x0 -= shift
                line.x1 -= shift
            if shifts is not None:
                shifts[page_no] = shift
        left.sort(key=lambda i: i[0].top)
        right.sort(key=lambda i: i[0].top)
        ordered.extend(left)
        ordered.extend(right)
        ordered.extend(sorted(notes, key=lambda i: i[0].top))
    return ordered


#: How little of a page may be set in the document's body size before the page
#: is read as set in a size of its own, and how much of the body size that
#: own size must be to be a body size and not a footnote's.
_FOREIGN_PAGE_SHARE = 0.05
_FOREIGN_PAGE_RATIO = 0.8
#: A page needs at least this many lines in its own size to be taken at its word.
_FOREIGN_PAGE_LINES = 8
#: ...and no more than this many lines in the document's own size.
_FOREIGN_PAGE_MAX_BODY_LINES = 3


def _page_body_sizes(
    raw_lines: Sequence[tuple[PdfLine, float, float]], body_size: float,
) -> dict[int, float]:
    """The body size of each page whose text is not set in the document's.

    The document has one body size, the size most of its glyphs are set in, and
    anything smaller is a footnote.  That is right until the act's own text and
    its annex are set differently: a regulation's annex of forms in 12 pt
    outweighs the three pages of the regulation itself in 10 pt, and every line
    of those pages was set aside as a footnote - `DU/2023/1894`
    read as having no body at all.

    A page is given a size of its own only on clear evidence: almost none of its
    text in the document's size (so a page of ordinary body text with a long
    footnote never qualifies), a dominant size that is itself close to the
    document's (so a page of nothing but a footnote carried over does not take
    the footnote for the body), and enough lines in it to mean it.
    """
    weight: dict[int, Counter[float]] = {}
    lines_at: dict[int, Counter[float]] = {}
    for line, _width, _height in raw_lines:
        size = round(line.size, 1)
        weight.setdefault(line.page, Counter())[size] += len(line.text)
        lines_at.setdefault(line.page, Counter())[size] += 1
    out: dict[int, float] = {}
    for page, sizes in weight.items():
        total = sum(sizes.values())
        if not total:
            continue
        at_body = sum(w for size, w in sizes.items() if abs(size - body_size) <= SMALL_TYPE_STEP)
        if at_body / total >= _FOREIGN_PAGE_SHARE:
            continue
        # A page that opens the act (its title, a Dział and a Rozdział heading,
        # six lines in the body size) and then carries a title footnote four
        # times as long is not a page set in a size of its own: taking the
        # footnote's 10 pt for its body made the directives list of
        # the Prawo lotnicze a run of points and swallowed art. 1 and 2 of the
        # 2006 text whole.
        body_lines = sum(n for size, n in lines_at[page].items()
                         if abs(size - body_size) <= SMALL_TYPE_STEP)
        if body_lines > _FOREIGN_PAGE_MAX_BODY_LINES:
            continue
        own = max(sizes, key=lambda size: (sizes[size], size))
        if own < body_size * _FOREIGN_PAGE_RATIO or lines_at[page][own] < _FOREIGN_PAGE_LINES:
            continue
        out[page] = own
    return out


def _footnote_floors(
    raw_lines: Sequence[tuple[PdfLine, float, float]],
    body_size: float,
    furniture: Collection[int],
    sizes: dict[int, float] | None = None,
) -> dict[int, float]:
    """The lowest line of each page's own text block, by page number.

    A footnote is set *below* the page's own text; small type above that
    boundary - a formula in an 8.5pt face where the body is 12pt - is part of
    the provision, not a note about it.  The boundary is taken from lines that
    would be body text regardless of what a footnote line above them turns out
    to be, so it cannot depend on the classification it is about to inform.

    **Page furniture is excluded, which is the whole reason this is a function
    of its own.**  The Kancelaria stamps a printing date in the bottom corner
    of some typesettings, and it is set at *body size* - `D20241685L.pdf` puts
    `2024-11-21` at `top = 785` on an 842pt page, inside the window below.
    Counted as text, it dragged that page's floor below every genuine footnote
    on it (`top` 663-774), so all ten of the act's footnotes were classified as
    body text and their wording was spliced into whatever provision happened to
    be open.  `find_page_furniture` already knows the stamp for what it is - it
    just used to be asked afterwards.
    """
    floors: dict[int, float] = {}
    for i, (line, _width, height) in enumerate(raw_lines):
        if i in furniture:
            continue
        if (line.size >= (sizes or {}).get(line.page, body_size) - SMALL_TYPE_STEP
                and PAGE_EDGE_MARGIN <= line.top <= height - PAGE_EDGE_MARGIN):
            floors[line.page] = max(floors.get(line.page, 0.0), line.top)
    return floors


#: One page's clustered glyph rows: page number, the rows, width, height.
_Collected = list[tuple[int, list[dict], float, float]]


def extract_document(pdf_bytes: bytes, max_pages: int | None = None,
                     position: int | None = None, reference=None) -> PdfDocument:
    """Extract classified lines, footnotes and margin notes from a PDF.

    `reference` is a function returning the act's current HTML (or `None`),
    which a scan read again with Tesseract is checked against - see
    `pdf.reference`; it is never called for a file with a good text layer.

    `position` narrows a whole Dziennik Ustaw issue - the shape an `O`/`I`
    rendition takes for an act too old to have been served one position at a
    time - to the pages that actually carry it; see `position_range`.

    Five stages, each its own function: the glyphs are clustered into rows,
    the body size is measured, the rows are rendered into lines (split at the
    margin column and the gutter), the lines are classified, and the document
    is assembled - blocks, zones, notes and the vocabulary.
    """
    collected, page_count, graphics, damaged = _collect_rows(pdf_bytes, max_pages, reference)
    body_size = _body_size(collected)
    raw_lines, gutters, shifts = _render_lines(collected, body_size)
    _repair_font_encoding(raw_lines)
    lines = _classify_lines(raw_lines, body_size)
    document = _assemble(lines, graphics, body_size, page_count, position, gutters)
    document.page_sizes = {page_no: (width, height)
                           for page_no, _, width, height in collected}
    document.column_shifts = shifts
    document.layer_damaged = damaged
    return document


#: The fields of a pdfplumber character the reader reads - see `_collect_rows`.
_CHAR_FIELDS = ("text", "x0", "x1", "top", "bottom", "doctop", "size", "fontname")


def _collect_rows(pdf_bytes: bytes, max_pages: int | None, reference=None
                  ) -> tuple[_Collected, int, list[Graphic], bool]:
    """Every page's glyphs clustered into rows, the page count, and the drawn
    graphics (fraction bars, minus the header rules)."""
    collected: _Collected = []
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        page_count = len(pdf.pages)
        pages = pdf.pages[:max_pages] if max_pages else pdf.pages
        raw_graphics: list[Graphic] = []
        widths: dict[int, float] = {}
        damaged = _layer_damaged(pdf, pages)
        reread = _reread_scan(pdf_bytes, pages, reference) if damaged else None
        for page in pages:
            # Glyphs and graphics both read while the page is open, and the
            # page closed straight after: a pdfplumber page keeps all it has
            # parsed until then.  Only the glyph fields the reader uses are
            # kept - pdfplumber's own dicts carry twenty-odd more.
            # `idx` is the glyph's place in the file's own drawing order, which
            # is all that tells two runs drawn over each other apart.
            chars = reread[page.page_number] if reread is not None else [
                {**{key: c[key] for key in _CHAR_FIELDS}, "idx": n}
                for n, c in enumerate(page.chars) if c.get("text")]
            for group in _cluster_chars_into_lines(chars):
                collected.append((page.page_number, group, page.width, page.height))
            raw_graphics.extend(_page_graphics(page))
            widths[page.page_number] = page.width
            page.close()
        graphics = _collect_graphics(raw_graphics, widths, len(pages))
    if not collected:
        raise ValueError("PDF contains no extractable text (is it a scan?)")
    return collected, page_count, graphics, damaged


def _layer_damaged(pdf, pages) -> bool:
    """Whether the file's own text layer is the kind `rescan` describes.

    Judged on a spread of pages by their text, so a clean file costs eight
    `extract_text` calls and nothing else.  Kept on the document
    (`PdfDocument.layer_damaged`) whether or not Tesseract was there to
    read it again, because a caller with another source of the text - the
    service's HTML - wants to know the layer is bad either way.
    """
    sampled = [pages[i].extract_text() or "" for i in rescan.sample_pages(len(pages))]
    return rescan.layer_is_damaged(sampled)


def _reread_scan(pdf_bytes: bytes, pages, reference=None) -> dict[int, list[dict]] | None:
    """Tesseract's characters for every page of a file with a damaged layer,
    or `None` when Tesseract is not there (or turned off) and the file's own
    layer is read as it always was."""
    if not rescan.can_run():
        return None
    return rescan.rescan_pages(pdf_bytes, [page.page_number for page in pages], reference)


def _body_size(collected: _Collected) -> float:
    """The type size most of the document's glyphs are set in; ties go to
    the larger size."""
    size_weight: Counter[float] = Counter()
    for _, group, _, _ in collected:
        s = _dominant_size(group)
        if s:
            size_weight[s] += len(group)
    return max(size_weight, key=lambda s: (size_weight[s], s)) if size_weight else 12.0


def _render_lines(collected: _Collected, body_size: float
                  ) -> tuple[list[tuple[PdfLine, float, float]], dict[int, float],
                             dict[int, float]]:
    """Rows into lines: split at the margin column and the two-column gutter,
    rendered to text, and put into reading order - with the gutters, which
    `_mark_centered` needs to know what a line is centred in."""
    margin_x = find_margin_column([g for _, g, _, _ in collected], collected[0][2],
                                  [page_no for page_no, _, _, _ in collected],
                                  [height for _, _, _, height in collected])
    gutters = find_text_columns(collected, collected[0][2])
    if margin_x is not None:
        # A text with a margin column is a consolidated text of the Kancelaria, set in one
        # column; the two-column printings the gutter is for have no such column.  What it
        # finds there is a table: the annex of the 2006 stamp-duty act has a corridor between
        # its columns on thirty-seven pages, and cutting its rows in two there left the
        # left halves of all its rows first and the right halves after them.
        gutters = {}
    collected = _return_raised_marks_of_notes(collected, margin_x)

    raw_lines: list[tuple[PdfLine, float, float]] = []
    for page_no, whole_group, width, height in collected:
        gutter = gutters.get(page_no)
        judged: list[tuple[int, str]] = []
        segments = _split_columns(whole_group, margin_x, gutter, width, judged)
        cut_before = dict(judged)
        for index, group in enumerate(segments):
            # Geometry must come from glyphs that actually show ink: a stray space
            # from a neighbouring column would otherwise drag `x0` to the left and
            # make a margin annotation look like body text.
            visible = [c for c in group if c["text"].strip()]
            size = _dominant_size(group)
            if not size or not visible:
                continue
            text, refs, lead_ref = _render_line(group, size)
            if not text:
                continue
            text, field_error = strip_field_error(text)
            bold = sum(1 for c in visible if "bold" in c["fontname"].lower()) > len(visible) * 0.6
            math_hits = sum(1 for c in visible if MATH_FONT_RE.search(c.get("fontname") or ""))
            top = min(c["top"] for c in visible)
            bottom = max(c["bottom"] for c in visible)
            line = PdfLine(
                page=page_no,
                top=top,
                # Left at the message's own edge on purpose: the article that follows it
                # is where the typesetter's flush-left column puts every article, and the
                # glyph it physically starts at (mid-line, to the right) would read as
                # an indent no article has.
                x0=min(c["x0"] for c in visible),
                x1=max(c["x1"] for c in visible),
                size=size,
                bold=bold,
                text=text,
                # pdfplumber measures from the top of the page; PDF user space
                # measures from the bottom, so the two are flipped here once and
                # nothing downstream needs to know the page height.
                bbox_y0=height - bottom,
                bbox_y1=height - top,
                footnote_refs=refs,
                lead_ref=lead_ref,
                math_font=math_hits > len(visible) * 0.5,
                staggered_note=all(c.get("note_line") for c in visible),
                cells=split_cells(group, size),
                at_margin_column=margin_x is not None and abs(
                    min(c["x0"] for c in visible) - margin_x) <= 1.5,
            )
            if field_error is not None:
                line.parser_notes.append((
                    "word_field_error",
                    f"z początku wiersza odcięto komunikat błędu z Worda „{field_error}” "
                    "- pole spisu treści nie zostało w źródle zaktualizowane, "
                    "a komunikat nie jest częścią aktu"))
            if index in cut_before and index + 1 < len(segments):
                note = "".join(c["text"] for c in sorted(
                    segments[index + 1], key=lambda c: c["x0"])).strip()
                line.parser_notes.append((
                    "note_split",
                    f"od końca wiersza odcięto „{note[:60]}” jako notę marginesową "
                    f"({cut_before[index]})"))
            raw_lines.append((line, width, height))

    shifts: dict[int, float] = {}
    if gutters:
        raw_lines = _order_columns(raw_lines, gutters, shifts, margin_x)
    return raw_lines, gutters, shifts


def _repair_font_encoding(raw_lines: list[tuple[PdfLine, float, float]]) -> None:
    """Put right the letters of a file set in a Mac-encoded Polish font (K15.2, D-10).

    Done on every line of such a file and said once per page, on the first line it
    changed there, so the card in "Poprawki parsera" lists the pages and not the
    fifty thousand letters - and says *why* the text was altered.
    """
    from . import fontmap

    if not fontmap.looks_mis_encoded(line.text for line, _, _ in raw_lines):
        return
    noted: dict[int, int] = {}
    for line, _, _ in raw_lines:
        fixed = fontmap.repair(line.text)
        if fixed == line.text:
            continue
        stray = fontmap.changed(line.text, fixed)
        noted[line.page] = noted.get(line.page, 0) + 1
        if noted[line.page] == 1:
            line.parser_notes.append((
                "font_remapped",
                f"{fontmap.REASON}. Podmienione znaki: "
                + ", ".join(f"„{c}” → „{fontmap.MAC_POLISH[c]}”" for c in stray)))
        line.text = fixed


def _listed_notices(lines: list[PdfLine]) -> list[Notice]:
    """Every formula and every annex table of the text, for the list a person can read (K21.4).

    Not findings: each is something the importer *did* write down - a formula
    collapsed to one linear line, an annex table kept verbatim - and the reader
    should be able to see all of them in one place with the page they stand on,
    rather than learn of them only when one happens to be wrong.
    """
    out: list[Notice] = []
    annex_pages: set[int] = set()
    for line in lines:
        box = (line.x0, line.bbox_y0, line.x1, line.bbox_y1)
        if line.block:
            kind = "formula_block"
            what = {"fraction": "ułamek (kreska ułamkowa)",
                    "equation_fraction": "ułamek w równaniu (kreska ułamkowa)",
                    "stacked": "wzór wielowierszowy"}.get(line.block, "wzór")
            out.append(Notice(kind, line.page, line.ordinal, box,
                              f"{what}, zwinięty do jednego wiersza: {line.text.strip()[:80]}"))
        elif line.kind == "annex" and line.page not in annex_pages:
            annex_pages.add(line.page)
            out.append(Notice("annex_table", line.page, line.ordinal, box,
                              "załącznik zapisany dosłownie, wiersz po wierszu (tabela, wzór albo formularz)"))
    return out


#: An image smaller than this (in points) is a bullet, a rule or a logo's speck.
_IMAGE_MIN_WIDTH = 40.0
_IMAGE_MIN_HEIGHT = 20.0


def _image_notices(lines: list[PdfLine], graphics: list[Graphic]) -> list[Notice]:
    """A picture standing in the body with no text over it (K21.4).

    A formula or a map set as an image has no words for any reader to compare, so
    nothing in the checks would ever notice it was lost.  Images over the page's own
    head and foot are furniture; an image with text lines level with it (across it, as in a scan, or beside it, as a
    crest beside a title) is not unrepresentable.
    """
    by_page: dict[int, list[PdfLine]] = {}
    for line in lines:
        if line.kind in ("body", "annex"):
            by_page.setdefault(line.page, []).append(line)
    out: list[Notice] = []
    for graphic in graphics:
        if graphic.kind != "image":
            continue
        if (graphic.x1 - graphic.x0) < _IMAGE_MIN_WIDTH or (graphic.bottom - graphic.top) < _IMAGE_MIN_HEIGHT:
            continue
        # Above the first line of the page's text it is a masthead or a crest, which
        # belongs to the page and not to any provision (the Dziennik Ustaw's own).
        first = min((ln.top for ln in by_page.get(graphic.page, ())), default=None)
        if first is not None and graphic.bottom <= first + 2:
            continue
        covered = [ln for ln in by_page.get(graphic.page, ())
                   if graphic.top - 2 <= ln.top <= graphic.bottom + 2]
        if covered:
            continue
        near = min(by_page.get(graphic.page, ()), key=lambda ln: abs(ln.top - graphic.top), default=None)
        out.append(Notice("graphic_without_text", graphic.page, near.ordinal if near else None,
                          (graphic.x0, graphic.top, graphic.x1, graphic.bottom),
                          "obraz w treści strony, na którym nie ma żadnego tekstu do porównania"))
    return out


def _classify_lines(raw_lines: list[tuple[PdfLine, float, float]], body_size: float) -> list[PdfLine]:
    """Each line's `kind`: body, footnote, margin, header or footer."""
    # Lines that repeat, verbatim but for their digits, at the same spot near
    # the top or bottom of many pages - a running date stamp set at body size,
    # say - which `_classify`'s size-based test alone cannot see.  Found before
    # the footnote boundary because the boundary has to ignore them; see
    # `_footnote_floors`.
    furniture = find_page_furniture(raw_lines)
    sizes = _page_body_sizes(raw_lines, body_size)
    footnote_floor = _footnote_floors(raw_lines, body_size, furniture, sizes)
    # What each page's own text is set in, to tell a margin note from it where the
    # document's size is another (see `_classify`).
    weight: dict[int, Counter[float]] = {}
    for line, _width, _height in raw_lines:
        weight.setdefault(line.page, Counter())[round(line.size, 1)] += len(line.text)
    page_sizes = {page: max(by_size, key=lambda size: (by_size[size], size))
                  for page, by_size in weight.items() if by_size}

    lines: list[PdfLine] = []
    for i, (line, width, height) in enumerate(raw_lines):
        is_furniture = i in furniture
        line.kind = _classify(
            line, sizes.get(line.page, body_size), width, height,
            footnote_floor=footnote_floor.get(line.page, 0.0), furniture=is_furniture,
            page_size=page_sizes.get(line.page),
        )
        if line.staggered_note and line.kind not in ("header", "footer"):
            line.kind = "margin"
        if line.kind != "body":
            line.set_aside_by = (
                "furniture_repeat" if is_furniture else
                {"header": "running_head", "footer": "running_foot", "footnote": "footnote_zone",
                 "margin": "margin_column"}.get(line.kind, ""))
        if (
            not is_furniture and line.kind == "header"
            and not (RUNNING_HEADER.search(line.text) or PAGE_MARK.search(line.text))
        ):
            # Small type at the top of a page that is not the running header is
            # a footnote carried over from the previous page.  Furniture is
            # already settled by repetition and skips this second-guess.
            line.kind = "footnote"
            line.set_aside_by = "small_at_edge"
        lines.append(line)
    return lines


def _assemble(lines: list[PdfLine], graphics: list[Graphic], body_size: float,
              page_count: int, position: int | None,
              gutters: dict[int, float] | None = None) -> PdfDocument:
    """The document: formula blocks collapsed, zones marked, notes assembled."""
    # A first measurement of the ladder, over every body line, for the one
    # thing `apply_blocks` needs from it: where the text's left edge is.  The
    # ladder the document carries is measured again below, once the front
    # matter and the annexes have been set aside.
    ladder = _build_indent_ladder([ln for ln in lines if ln.kind == "body"])
    base_x0 = ladder[0] if ladder else 71.0
    lines = apply_blocks(lines, graphics, body_size, base_x0)

    _mark_centered(lines, gutters)
    front_matter = _mark_front_matter(lines, position)
    act_pages: set[int] | None = None
    if position is not None:
        outside, wanted = _mark_outside_position(lines, position)
        front_matter += outside
        act_pages = wanted or None
    _mark_annex_zone(lines, page_count)
    # The tables the annexes rule, read from the drawing: a line of one is read as a
    # cell of its grid, not by guessing columns from the gaps between its words.
    mark_rulings(lines, graphics)
    # The act's own words, for resolving a hyphen at a line end - built before
    # the notes are assembled, so a footnote wrapping `uzasadnie-` / `nie`
    # is joined the way the body is, rather than kept hyphenated for want of
    # a vocabulary that was only counted afterwards.
    vocabulary = build_vocabulary([ln for ln in lines if ln.kind in ("body", "annex")])
    footnotes, footnote_line_numbers, stray_notices = _assemble_footnotes(lines, vocabulary)
    margin_notes, margin_line_numbers = _collect_margin_notes(lines, vocabulary)
    # Numbered last, after `apply_blocks` has collapsed whatever it collapses,
    # so an ordinal is an index into the list that is actually returned.
    for ordinal, line in enumerate(lines):
        line.ordinal = ordinal
    listed = _listed_notices(lines) + _image_notices(lines, graphics)
    return PdfDocument(
        page_count=page_count,
        body_size=body_size,
        front_matter=front_matter,
        lines=lines,
        footnotes=footnotes,
        margin_notes=margin_notes,
        indent_ladder=_build_indent_ladder([ln for ln in lines if ln.kind == "body"]),
        vocabulary=vocabulary,
        graphics=graphics,
        notices=[*stray_notices, *listed],
        footnote_line_numbers=footnote_line_numbers,
        margin_line_numbers=margin_line_numbers,
        act_pages=act_pages,
    )
