"""What kind of line this is, by where it sits on the page.

Kancelaria Sejmu sets an act on a fixed indentation ladder - article, ustęp,
punkt, litera each at their own column - so the ladder is measured from the
document and a line is classified by which rung it starts on.  Centred lines
and the annex zone are marked here too, for the same reason: both are decided
by geometry rather than by wording.
"""

from __future__ import annotations

import re
from collections import Counter

from .model import ANNEX_HEADING_X0, PAGE_EDGE_MARGIN, PdfLine, SMALL_TYPE_STEP


# --------------------------------------------------------------------------- #
# classification
# --------------------------------------------------------------------------- #


#: A face used to set mathematics rather than the document's own text - a line
#: dominated by one of these is never a footnote, however small its type is.
MATH_FONT_RE = re.compile(r"(math|symbol)", re.I)


#: The whole of a line that only says its provision is gone: "(uchylony)",
#: "(uchylona)", "(skreślony)", set in 10 pt under a heading printed at 12.
_REPEALED_NOTE = re.compile(r"^\(\s*(?:uchylon|skreślon)\w*\s*\)\.?$", re.I)


#: A line that is nothing but a page number: "12", "– 3 –", "3/50".
_BARE_PAGE_MARK = re.compile(r"^[–—-]?\s*\d{1,4}\s*(?:/\s*\d{1,4})?\s*[–—-]?$")


#: A whole line that is one of the Kancelaria's notes of a change to come: "Zmiana w pkt 17
#: wejdzie w życie z dn. 11.01.2027 r. (Dz. U. z 2026 r. poz. 1206)."  In the running text the
#: notes stand in the margin column, but an annex set as a table has no room for one beside
#: its rows and prints it across the foot of the page, at the size of the table - so neither
#: the column nor the size says what it is, and it was read into the cell above it.  No
#: provision is worded like this, down to the abbreviated "z dn." and the citation that
#: closes it, so the wording alone is enough.
_NOTE_LINE = re.compile(
    r"^(?:nowe\s+brzmienie|dodan\w*|zmian\w*|przepis\w*\s+uchylaj\w*)\b[^.]{0,200}?"
    r"\bw(?:ejd(?:zie|ą)|chod(?:zi|zą))\s+w\s+życie\s+z\s+dn\.\s*\d{1,2}\.\d{1,2}\.\d{4}\s*r\."
    r"\s*\(Dz\.\s*U\.?\s*z\s*\d{4}\s*r\.[^)]{0,40}poz\.\s*\d+\)\.?$", re.I)


def _classify(
    line: PdfLine,
    body_size: float,
    page_width: float,
    page_height: float,
    *,
    footnote_floor: float = 0.0,
    furniture: bool = False,
    page_size: float | None = None,
) -> str:
    if furniture:
        # Evidence of repetition already settled this - ahead of the size
        # test, since furniture set at body size (a date stamp, say) is
        # exactly the case that test alone cannot catch.
        return "header" if line.top < page_height / 2 else "footer"
    if _NOTE_LINE.match(line.text.strip()):
        return "margin"
    in_the_margin_column = line.x0 > page_width * 0.70
    small = line.size < body_size - SMALL_TYPE_STEP
    # `body_size` is the document's, and a document can be set in two sizes: the 2006
    # stamp-duty act is 12 pt for its articles and 10 pt for thirty-seven pages of
    # annex tables, which made 10 pt "the" body size and left its notes, also 10 pt,
    # no smaller than it - they were read into art. 2.  In the margin column what
    # matters is whether the line is smaller than the text of its own page, which
    # `page_size` says.
    if (not small and in_the_margin_column and page_size is not None
            and line.size < page_size - SMALL_TYPE_STEP):
        small = True
    if not small:
        return "body"
    # A note beside the text runs on to the very edge of the page when the
    # change it announces is long - "dn. 1.07.2024 r." at the foot of the
    # margin column - and position alone read it as a footer, so the words
    # never reached the note (110 of the 335 findings of `edge_text`, K16.2).
    # What stays furniture there is a bare page number, which has no words.
    if in_the_margin_column and not _BARE_PAGE_MARK.match(line.text.strip()):
        return "margin"
    if line.top < PAGE_EDGE_MARGIN:
        return "header"
    if line.top > page_height - PAGE_EDGE_MARGIN:
        return "footer"
    if in_the_margin_column:
        return "margin"
    if line.math_font:
        return "body"
    # "(uchylony)" under a repealed Dział is set a size smaller than the heading
    # above it.  When it is the last line of a page it lies below every line at
    # body size, so the floor below took it for a footnote - and, having no note
    # number, it was dropped: the Dział IIA of the Ordynacja of 2026-09-09 (s. 48)
    # read as an empty one, while Dział VIIA, the same note mid-page, kept it.  No
    # footnote consists of nothing but this word, whatever the page it ends.
    if _REPEALED_NOTE.match(line.text.strip()):
        return "body"
    # A footnote is set *below* the page's own text block.  Small type above
    # that line - a formula set in an 8.5pt face at body_size == 12 - is part
    # of the provision, not a note about it.
    if footnote_floor and line.top < footnote_floor:
        return "body"
    return "footnote"


def _build_indent_ladder(body_lines: list[PdfLine]) -> list[float]:
    """Cluster the observed left edges into the document's indentation steps.

    Centred headings sit far to the right and would otherwise show up as a
    spurious - and very deep - level of nesting.
    """
    flush = [ln for ln in body_lines if not ln.centered]
    counts = Counter(round(ln.x0) for ln in flush)
    # The deepest level of an act may be used on only a few dozen lines out of
    # tens of thousands, so the cut-off has to stay low; jitter around a real
    # column is removed by clustering rather than by frequency.
    threshold = max(5, int(0.0004 * max(1, len(flush))))
    candidates = sorted((float(x), n) for x, n in counts.items() if n >= threshold)
    ladder: list[float] = []
    cluster: list[tuple[float, int]] = []
    for x, n in candidates:
        if cluster and x - cluster[0][0] > 12:
            ladder.append(max(cluster, key=lambda c: c[1])[0])
            cluster = []
        cluster.append((x, n))
    if cluster:
        ladder.append(max(cluster, key=lambda c: c[1])[0])
    # Editorial nesting never runs deeper than a handful of steps; anything much
    # further right is a table column or a heading, not an indentation level.
    if ladder:
        ladder = [x for x in ladder if x - ladder[0] <= 150]
    return ladder


def _mark_centered(lines: list[PdfLine], gutters: dict[int, float] | None = None) -> None:
    """Which body lines are centred - the one thing a heading is known by.

    Against the text's own margins: the whole document's for a page set in
    one column, and the column's, measured on that page, where `gutters`
    says a page is set in two.  Measured against the document's margins, a
    heading centred in the left column of an old Dziennik Ustaw printing sits
    far left of the page's centre, one in the right column far right, and
    neither balanced: the KKS as published in 1999 opened none of fourteen of
    its chapters, "Rozdział 22" and its title read as the last words of the
    article before.
    """
    body = [ln for ln in lines if ln.kind == "body"]
    if not body:
        return
    left, right = _margins(body, floor=max(3, int(0.01 * len(body))))
    columns: dict[tuple[int, bool], list[PdfLine]] = {}
    for ln in body:
        gutter = (gutters or {}).get(ln.page)
        if gutter is not None:
            columns.setdefault((ln.page, ln.x0 >= gutter), []).append(ln)
    own = {key: _margins(col, floor=2) for key, col in columns.items()
           if len(col) >= _COLUMN_EVIDENCE}
    # The margins must balance *and* the line must start well past the deepest
    # indentation level - a short last line of a paragraph balances by accident.
    for ln in body:
        gutter = (gutters or {}).get(ln.page)
        lo, hi = own.get((ln.page, ln.x0 >= gutter), (left, right)) if gutter is not None else (left, right)
        ln.centered = ln.x0 > lo + 50 and abs((ln.x0 - lo) - (hi - ln.x1)) < 30


#: How many body lines a column of one page needs before its own margins are
#: trusted over the document's.
_COLUMN_EVIDENCE = 8


def _margins(body: list[PdfLine], floor: int) -> tuple[float, float]:
    # The left margin is the *shallowest* column that recurs, not the busiest
    # one - which column is busiest depends on how deeply a given act nests.
    # The right margin is where justified lines end, and that is very stable.
    starts = Counter(round(ln.x0) for ln in body)
    left = min((x for x, n in starts.items() if n >= floor), default=min(starts))
    right = Counter(round(ln.x1) for ln in body).most_common(1)[0][0]
    return left, right


#: The annex block opens with a right-aligned "Załącznik nr 1" / "Załączniki do
#: ustawy z dnia ...".  Everything from there to the end of the file is annex
#: material - usually tables, which must not be fed to the editorial-unit parser.
#: Kancelaria Sejmu sets a bracket in front of an annex whose wording is losing
#: force or not yet in force - `[Załącznik do ustawy`, `<Załącznik Nr 1 do
#: ustawy` in the CIT of 1993 - and without it the zone never opened: 388 lines
#: of a table of depreciation rates were read as footnotes.
ANNEX_OPENER = re.compile(r"^[\[<]?\s*Załącznik(?:i)?\b")


#: The heading of an annex early in the file.  A regulation's annex follows
#: three or four pages of the regulation itself and then runs on, so it opens
#: well before the 40% of the file below which a `Załącznik` is taken for a
#: reference in the text; what tells the heading from a reference is that it is
#: right-aligned and is the standard `Załącznik [nr N] do <act>`.
ANNEX_HEADING = re.compile(
    r"^[\[<]?\s*Załącznik(?:i)?(?:\s+nr\s+\S+)?\s+do\s+\S+", re.I)


#: The caption a regulation prints over all its annexes at once -
#: `Załączniki do rozporządzenia Ministra Zdrowia` and, on the next line, `z
#: dnia 24 kwietnia 2017 r. (poz. 979)`.  Set flush to the margin it never
#: passes the right-alignment test above, and on page three of nine it is too
#: early for the share-of-the-file one, so the zone opened only at the second
#: annex and the first - the one a `załącznik nr 1 do rozporządzenia otrzymuje
#: brzmienie określone w załączniku nr 1 do niniejszego` points at - was read
#: as body text and never found.  The date line under it is what tells the
#: caption from a sentence of the act that happens to open on the word.
ANNEXES_CAPTION = re.compile(r"^\s*Załączniki\s+do\s+\S+", re.I)


def _is_annexes_caption(lines: list[PdfLine], i: int) -> bool:
    if not ANNEXES_CAPTION.match(lines[i].text):
        return False
    following = lines[i + 1].text.lstrip() if i + 1 < len(lines) else ""
    return following.lower().startswith("z dnia ")


def _mark_annex_zone(lines: list[PdfLine], page_count: int) -> None:
    start: int | None = None
    for i, ln in enumerate(lines):
        # Not front matter either: the pages of other acts around this one may
        # print "Załącznik" too.  Not restricted to body lines - a right-aligned
        # heading of a real annex is classified as margin or footnote text.
        if ln.kind in ("header", "footer", "front_matter"):
            continue
        if not ANNEX_OPENER.match(ln.text):
            continue
        if ln.page < page_count * 0.4 and not (
                ln.x0 > ANNEX_HEADING_X0 and ANNEX_HEADING.match(ln.text)
                or _is_annexes_caption(lines, i)):
            continue
        if (ln.bold or ln.centered or ln.x0 > ANNEX_HEADING_X0
                or ln.text.lower().startswith("załączniki do")):
            start = i
            break
    if start is None:
        return
    for ln in lines[start:]:
        if ln.kind in ("header", "footer", "front_matter"):
            continue
        # The Kancelaria's notes of a change stand in an annex too, in the margin
        # column, in the size of the table - which is all that marks them there, and
        # the table's own cells do not start in that column.
        if ln.staggered_note or ln.at_margin_column or (
                ln.kind == "margin" and _NOTE_LINE.match(ln.text.strip())):
            ln.kind = "margin"
            ln.set_aside_by = "margin_column"
        else:
            ln.kind = "annex"
