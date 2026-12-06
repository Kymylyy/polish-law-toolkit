"""Characters into lines, and the page into columns.

The first stage, and the one that knows nothing about acts: it groups
characters into lines by their position, finds the margin the sidenotes sit
in, works out where a two-column page splits, and renders each line's text.
Whether a line is a heading or a footnote is somebody else's question.
"""

from __future__ import annotations

import re
import statistics
from collections import Counter
from typing import TYPE_CHECKING

from .model import (FOOTNOTE_REF_ONE, FOOTNOTE_REF_RUN, JOURNAL_HEAD, NBSP, PRINT_DATE_SHAPES,
                    RUNNING_HEADER)

if TYPE_CHECKING:
    from .model import PdfLine


# --------------------------------------------------------------------------- #
# line assembly
# --------------------------------------------------------------------------- #


def _cluster_chars_into_lines(chars: list[dict]) -> list[list[dict]]:
    """Group characters that sit on the same typeset line.

    Superscripts are raised by a couple of points, so a plain ``top`` equality
    test splits them off into phantom lines.  We cluster on the vertical centre
    instead, with a tolerance derived from the tallest glyph seen so far.
    """
    usable = [c for c in chars if c.get("text")]
    if not usable:
        return []
    usable.sort(key=lambda c: (c["doctop"], c["x0"]))

    lines: list[list[dict]] = []
    current: list[dict] = []
    ref_mid = 0.0
    ref_height = 0.0

    for ch in usable:
        height = max(ch["bottom"] - ch["top"], 1.0)
        mid = ch["doctop"] + height / 2.0
        if not current:
            current, ref_mid, ref_height = [ch], mid, height
            continue
        # The taller of the two glyphs sets the tolerance.  A line that opens with
        # a raised footnote mark - `34)` over a centred heading - sorts the
        # mark first, and measured against its 6.5 pt body the heading's own
        # letters, whose centres lie 3.8 pt lower, fell outside the tolerance: the
        # mark became a line of its own, read as the label of point 34, and the
        # articles after it were swallowed into the point before.
        tol = max(0.55 * max(ref_height, height), 2.0)
        if (abs(mid - ref_mid) <= tol and not _stands_under(ch, mid, current)
                and not _is_formula_tail(ch, current)):
            current.append(ch)
            if height > ref_height:  # a full-size glyph defines the line
                ref_mid, ref_height = mid, height
        else:
            lines.append(current)
            current, ref_mid, ref_height = [ch], mid, height
    if current:
        lines.append(current)
    out: list[list[dict]] = []
    for row in _rejoin_rows(lines):
        out.extend(_split_overprinted(row))
    return out


def _is_math_glyph(ch: dict) -> bool:
    return "math" in (ch.get("fontname") or "").lower()


def _is_formula_tail(ch: dict, current: list[dict]) -> bool:
    """Whether `ch` is a body-size figure set beside a fraction's bar, not the
    numerator's line it overlaps.

    Art. 15 ust. 2 of the global minimum tax act prints the numerator in 8.5 pt
    CambriaMath and, level with the bar to the right of it, "∙ 100 %." in 12 pt
    Times.  That figure overlaps the numerator's last line by more than half its
    height, so the vertical-centre test above took it in, and the formula read
    `(… jednostka dominująca ∙ 100 %.) / (…)` - the percentage inside the
    numerator.  It is a different line when the glyph is larger and not math
    where the line so far is small math type, stands to the right of it, and
    does not share its baseline.  A footnote mark raised over body text is
    the other way round (small after large) and is not this.
    """
    if _is_math_glyph(ch) or not ch["text"].strip():
        return False
    ink = [c for c in current if c["text"].strip()]
    if not ink or sum(map(_is_math_glyph, ink)) <= len(ink) / 2:
        return False
    size = statistics.median(c["size"] for c in ink)
    if ch["size"] < size + 1.0 or ch["x0"] < max(c["x1"] for c in ink):
        return False
    base = statistics.median(c["doctop"] + c["bottom"] - c["top"] for c in ink)
    return abs(ch["doctop"] + max(ch["bottom"] - ch["top"], 1.0) - base) > 0.25 * size


def _split_overprinted(row: list[dict]) -> list[list[dict]]:
    """Separate runs the file draws one over another on the same line.

    The Ordynacja prints the last words of one margin note and the first of the
    next on one baseline in one column, so sorted by x their letters weave -
    `Z10m9i8a)n. a` for `1098).` and `Zmiana`.  The file draws them one after the
    other, and a pen that jumps back to the left starts something new.  Only
    when two such runs also *overlap* is the row split: a pen that leaps back
    between the cells of a table, onto ground nothing else covers, is no clash.
    """
    ordered = [c for c in row if "idx" in c]
    if len(ordered) != len(row) or len(row) < 4:
        return [row]
    ordered.sort(key=lambda c: c["idx"])
    runs: list[list[dict]] = [[ordered[0]]]
    for c in ordered[1:]:
        previous = next((p for p in reversed(runs[-1]) if p["text"].strip()), None)
        if previous is not None and c["text"].strip() and c["x0"] < previous["x0"] - 1.0:
            runs.append([c])
        else:
            runs[-1].append(c)
    if len(runs) < 2:
        return [row]

    def extent(run: list[dict]) -> tuple[float, float]:
        inked = [c for c in run if c["text"].strip()]
        return (min(c["x0"] for c in inked), max(c["x1"] for c in inked)) if inked else (0.0, 0.0)

    # A raised index is often drawn after the line it belongs to, the pen jumping back to
    # stand it beside its number: "art. 406" + " wejdzie ..." and then a small "1".  That jump
    # looks like a second text drawn over the first, and cut the index off as a line of its
    # own - the note named "art. 406" and the bracketed provision, art. 406¹, was left
    # without one.  A short run of much smaller glyphs is a mark of the line, not a text.
    def size_of(run: list[dict]) -> float:
        return max((c["size"] for c in run if c["text"].strip()), default=0.0)

    def is_mark(run: list[dict]) -> bool:
        inked = [c for c in run if c["text"].strip()]
        return 0 < len(inked) <= 4 and size_of(run) <= _MARK_RATIO * max(size_of(r) for r in runs)

    if any(map(is_mark, runs)) and not all(map(is_mark, runs)):
        texts = [run for run in runs if not is_mark(run)]
        for mark in (run for run in runs if is_mark(run)):
            low, high = extent(mark)
            nearest = min(texts, key=lambda run: max(0.0, max(extent(run)[0], low) - min(extent(run)[1], high)))
            nearest.extend(mark)
        runs = texts
        if len(runs) < 2:
            return [row]

    spans = [extent(run) for run in runs]
    clash = any(min(a[1], b[1]) - max(a[0], b[0]) > 0.3 * min(a[1] - a[0], b[1] - b[0])
                for i, a in enumerate(spans) for b in spans[i + 1:] if a[1] > a[0] and b[1] > b[0])
    return runs if clash else [row]


def _rejoin_rows(lines: list[list[dict]]) -> list[list[dict]]:
    """Put back together a row the pass above cut in two.

    Splitting at the first glyph that stands under another (`_stands_under`)
    can cut a row whose glyphs sit at two heights for another reason - the
    two text layers of an OCR'd scan, one in Helvetica and one in a hidden
    font two points lower, alternating word by word, as in the 1991 PIT:
    "osobom … równo" and "uważa się wartość czynszową, stanowiącą" came out
    as two lines, the words of one sentence out of order.  Neighbouring lines
    that share most of their height and have no glyph over another are one
    row, and are joined; two lines that do stand over each other never are.
    """
    out: list[list[dict]] = []
    for line in lines:
        if out and _one_row(out[-1], line):
            out[-1] = out[-1] + line
        else:
            out.append(line)
    return out


def _one_row(a: list[dict], b: list[dict]) -> bool:
    # On one baseline, not merely overlapping: the "∙ 100 %" set beside a
    # fraction's bar overlaps the numerator's last line by more than half its
    # height, and joined to it became part of the numerator.  The two layers
    # of a scan share their baseline to a tenth of a point.
    # Measured on `a`'s glyphs near `b` only: a row still spans both columns
    # here, and the other column's baseline says nothing about this one.
    lo = min(c["x0"] for c in b) - _ROW_REACH
    hi = max(c["x1"] for c in b) + _ROW_REACH
    near = [c for c in a if c["x1"] >= lo and c["x0"] <= hi]
    if not near:
        return False
    base_a = statistics.median(c["doctop"] + c["bottom"] - c["top"] for c in near)
    base_b = statistics.median(c["doctop"] + c["bottom"] - c["top"] for c in b)
    height = min(statistics.median(c["bottom"] - c["top"] for c in near),
                 statistics.median(c["bottom"] - c["top"] for c in b))
    if abs(base_a - base_b) > 0.25 * height:
        return False
    for ch in b:
        height = max(ch["bottom"] - ch["top"], 1.0)
        if _stands_under(ch, ch["doctop"] + height / 2.0, a):
            return False
    return True


#: How far to either side of a row's glyphs `_one_row` looks for the glyphs
#: of the row it might continue.
_ROW_REACH = 60.0


#: How far apart, as a share of the glyph's height, two glyphs covering the
#: same x must sit vertically to be on two lines rather than one.  An accent
#: drawn as a glyph of its own shares its letter's baseline and so its box;
#: a line of the next row does not come within a third of a line of it.
_STACKED = 0.3


def _stands_under(ch: dict, mid: float, line: list[dict]) -> bool:
    """Whether `ch` covers, across, a glyph already on `line` at another height.

    The page is clustered in one pass down all its columns at once, and the
    line's reference height hops to whichever glyph is tallest.  A body line
    of the next column, or a single glyph an OCR layer blew up to twice the
    type size, then carries the reference far enough down for the *next*
    line of a column to join the one before it - and sorted by x, the two
    lines' letters interleave: "1.07.2021 r. (Dz." over "U. z 2020 r. poz."
    came out as "1U..0 7z. 22002210 rr.. p(Dozz..", and art. 19 of the PIT as
    published in 1991 read "ustaliu swtaarltoonśać", losing its sentence.
    Two glyphs of one line never stand one above the other, so the first
    that would is the start of the next line.
    """
    if not ch["text"].strip():
        return False
    height = max(ch["bottom"] - ch["top"], 1.0)
    for other in reversed(line):
        if not other["text"].strip():
            continue
        overlap = min(ch["x1"], other["x1"]) - max(ch["x0"], other["x0"])
        if overlap <= 0.5 * min(ch["x1"] - ch["x0"], other["x1"] - other["x0"]):
            continue
        other_height = max(other["bottom"] - other["top"], 1.0)
        if abs(mid - (other["doctop"] + other_height / 2.0)) > _STACKED * min(height, other_height):
            return True
    return False


#: How many lines must start at the same x for it to be a margin column rather
#: than a coincidence.
MARGIN_COLUMN_EVIDENCE = 5

#: How far apart, in points, two note starts may lie and still be one column.
#: The glyph positions of one typeset column wobble by a point or so.
MARGIN_COLUMN_BAND = 2.0

#: A gap this wide, before a glyph set smaller than the one ahead of it and
#: far out to the right of the page, is a note beside the text even where the
#: margin column was never found.  Narrower than the 25pt that holds
#: elsewhere, because a note's first glyph sits some 20pt from the end of a
#: full-measure body line - measured from its last *inked* glyph, since the
#: space after that glyph used to eat three of those points.
NOTE_GAP = 12.0

#: How far across the page, as a share of its width, that narrower gap is
#: trusted.  A margin note sits in the outer quarter of the page - the
#: excise act's notes start at x=492.5 of 595 (a share of 0.828), which the
#: outer sixth (0.833) would have excluded; a table cell set in smaller
#: type can sit anywhere, and must not be cut off its row.
NOTE_REGION = 0.75


#: How much of a page's height, at its top and at its bottom, is page furniture
#: (running head, date stamp, page number) and never a note: a lone small line there
#: starts at the same x on every page and would be counted as a column.
FURNITURE_BAND = 0.07


def find_margin_column(groups: list[list[dict]], width: float, pages: list[int] | None = None,
                       heights: list[float] | None = None) -> float | None:
    """Where the page's margin column begins, if it has one.

    The Sejm sets notes about changes in a narrow column down the right-hand
    side, at the same x on every page it appears.  Finding that x once is worth
    far more than judging each line on its own: a body line that happens to run
    the full measure ends flush against the note beside it, leaving no gap to
    detect, and the note's words are then spliced into the middle of a sentence.
    That is exactly how `dochodów osób praw-` came to be followed by
    `1384, Nr 199, poz. 1672,` in the middle of art. 1 of the 2000 consolidated
    text.

    A note is not always on the same row as a line of the text.  In an act with few
    changes ahead (the 2006 stamp-duty act has two or three of them, all on its
    first page) most notes stand in the column on rows of their own, where there is
    no larger type ahead of them to drop from, and the rows that do share a line with
    the text are fewer than the evidence asks for.  The column was then never found,
    and its notes were read as part of the text - "Opracowano na podstawie: ..." in the
    middle of art. 2.  So where the page of each group is known (`pages`), a row that
    begins out in the margin and is set smaller than the rest of its own page counts
    as well - a row of its own is as good a witness to the column as one that shares
    a line.  The comparison is with the page's own size and not the document's: that
    act's annex runs to thirty-seven pages of tables in 10 pt, which made 10 pt the
    body size of the whole file, and its notes, also in 10 pt, no smaller than it.
    The strips at the top and the bottom of the page (`heights`, the page's height
    for each group) do not count, where the date stamp and the running head stand in
    one place on every page.
    """
    page_sizes: dict[int, float] = {}
    if pages is not None:
        weight: dict[int, Counter[float]] = {}
        for page_no, group in zip(pages, groups):
            sizes = weight.setdefault(page_no, Counter())
            for c in group:
                if c["text"].strip():
                    sizes[round(c["size"], 1)] += 1
        page_sizes = {page_no: max(sizes, key=lambda z: (sizes[z], z))
                      for page_no, sizes in weight.items() if sizes}
        pages = [p if p in page_sizes else None for p in pages]
    starts: Counter[float] = Counter()
    for index, group in enumerate(groups):
        chars = [c for c in sorted(group, key=lambda c: c["x0"]) if c["text"].strip()]
        if pages is not None and pages[index] is not None and chars and chars[0]["x0"] > width * 0.6:
            top = min(c["top"] for c in chars)
            page_height = heights[index] if heights else None
            in_furniture = page_height is not None and not (
                page_height * FURNITURE_BAND < top < page_height * (1 - FURNITURE_BAND))
            if (not in_furniture and round(max(c["size"] for c in chars), 1)
                    < round(page_sizes[pages[index]], 1) - 0.3):
                starts[round(chars[0]["x0"], 0)] += 1
                continue
        for previous, current in zip(chars, chars[1:]):
            # Only where the type actually drops in size, which is the boundary
            # a split would be made at.  Looking instead for the leftmost small
            # character on the line finds any stray footnote digit out to the
            # right and settles on a column that is not there.
            if (
                current["x0"] > width * 0.6
                and round(previous["size"], 1) > round(current["size"], 1) + 0.3
            ):
                starts[round(current["x0"], 0)] += 1
                break
    if not starts:
        return None
    # The column is a band, not a single x: the same column of the 2009
    # excise act starts its notes at 492.0 on some lines and 493.0 on others,
    # 4 and 3 of them, and counted apart neither reached the evidence - so
    # no column was found and art. 82 ust. 6a read "w terminach
    # określonychust. 6a oraz w przepisach".  Neighbours within
    # `MARGIN_COLUMN_BAND` are counted together, and the column starts at the
    # leftmost of them, so a split at it cuts every note in the band.
    def support(x: float) -> int:
        return sum(n for other, n in starts.items() if abs(other - x) <= MARGIN_COLUMN_BAND)

    best = max(starts, key=lambda x: (support(x), starts[x], -x))
    if support(best) < MARGIN_COLUMN_EVIDENCE:
        return None
    return min(x for x in starts if abs(x - best) <= MARGIN_COLUMN_BAND)


#: How many pages a candidate page-furniture line must repeat on, at the same
#: position, before it is treated as furniture rather than content.  Lower
#: than `MARGIN_COLUMN_EVIDENCE`: a furniture line only has to recur near the
#: very top or bottom of the page, where genuine body text is rare, so fewer
#: repeats are already strong evidence - and some of the acts affected run
#: only a dozen pages.
FURNITURE_EVIDENCE = 3

#: What share of the document's pages a repeated line must be seen on before
#: repetition alone makes it furniture.  Three pages was once thought enough,
#: on the reasoning that body text never repeats verbatim near the edge of
#: several pages.  It does: a chapter heading set at the top of a page
#: ("Rozdział 2" on pages 32, 71 and 124 of the GloBE act, at the very same
#: spot), a sanction closing a paragraph ("podlega karze grzywny za
#: wykroczenie skarbowe." at the head of four pages of the KKS), "7.
#: (uchylony)", a footnote's closing line.  An audit against an independent
#: reading of the PDFs found 155 such lines deleted across 32 texts, the
#: sanctions of the KKS among them.  Real furniture - the print-run date, the
#: page stamp - is on practically every page; every deleted line was on under
#: a third of them.  Forty per cent leaves room for a head set on alternate
#: pages only, and nothing real below it.
FURNITURE_PAGE_SHARE = 0.4

#: The right-hand end of an old Dziennik Ustaw page head that the gutter split
#: away from the rest (`—Poz. 535`).  Named by its shape for the same reason
#: `JOURNAL_HEAD` is: it used to be caught by repetition, which the page share
#: above no longer lets it rely on on a long issue.
JOURNAL_HEAD_TAIL = re.compile(r"^[—–-]\s*Poz\.\s*\d+(?:\s*(?:i|,)\s*\d+)*\s*$", re.I)

#: Either half of that head as the old two-column printings split it, as an
#: OCR layer reads it - matched on the letters and digits alone, so that
#: "Dzienni k Ustaw", "Dziennik 'Ustaw" and ".Dziennik Ustaw Nr 43 ." are one
#: shape: "4475 Dziennik Ustaw Nr 83", "Dziennik Ustaw Nr 137 -4382-" and
#: "Dziennik Ustaw Nr 43 434 Poz. 296" on the left, "— 4476 — Poz. 930" or a
#: bare "Poz. 930" on the right.  The scans put the halves at a different spot
#: on every page, so repetition never caught them, and 51 of them were read
#: into the KKS as published in 1999 alone - "niniej Dziennik Ustaw Nr 83
#: 4494szym kodeksie".  Like `JOURNAL_HEAD`, honoured only at a page's edge.
#: Both journals `JOURNAL_HEAD` knows - Monitor Polski's own scans split the
#: same way.
_JOURNAL_HALF = re.compile(
    r"^\d{0,5}(?:(?:dziennikustaw|monitorpolski)nr\d{1,4}\d{0,5}"
    r"(?:poz\d{1,5}(?:i\d{1,5})*)?"
    r"|poz\d{1,5}(?:i\d{1,5})*)$")


def is_journal_half(text: str) -> bool:
    """Whether `text` is an OCR-split half of the journal's own running head.

    Matched on letters and digits alone (see `_JOURNAL_HALF`) for the left,
    noisy half - a real difference from a genuine sentence never survives
    that normalisation, since it is prose, not a shape a page head has. The
    bare "Poz. N" right half is a shorter string with far less to tell it
    apart, so a citation wrapped onto its own line mid-sentence - "...z 1998
    r. Nr 66, poz. 430)" broken after the gutter - normalises to the same
    "poz430" a real head half would.  Read straight from the raw text
    instead: the running head's own "Poz." is always capitalised and the
    number is the last thing on the line; a citation is lower case and
    trails whatever punctuation followed it in the sentence.
    """
    stripped = text.strip()
    normalised = re.sub(r"[^0-9a-ząćęłńóśźż]", "", stripped.lower())
    if not _JOURNAL_HALF.match(normalised):
        return False
    if "dziennikustaw" in normalised or "monitorpolski" in normalised:
        return True
    return "Poz" in stripped and bool(re.search(r"\d\s*$", stripped))

#: How close to the top or bottom edge a line must sit to be a furniture
#: *candidate* at all.  Wider than the 55pt boundary `_classify` itself draws
#: between body text and a header/footer, on purpose: a newer typesetting's
#: print-run date sits in the margin-note column a little short of that
#: boundary (measured ~62pt from the bottom on a 2023 PCC printing), and
#: repetition evidence - not position - is what actually decides furniture
#: here, so this only has to be loose enough to bring the candidate into
#: view.  Real body text *does* sometimes repeat verbatim near an edge of a
#: few pages, which is why the evidence is weighed by `FURNITURE_PAGE_SHARE`.
FURNITURE_ZONE = 100.0


def find_page_furniture(raw_lines: list[tuple[PdfLine, float, float]]) -> set[int]:
    """Indices into ``raw_lines`` of lines that are page furniture, not content.

    `_classify` only judges *position* for small type - a running header or
    footer set at *body size*, like the printing-run date the Kancelaria Sejmu
    stamps in the bottom corner of some older typesettings, reads as an
    ordinary sentence and is spliced into whatever provision happens to be
    open at that point on the page.  What actually marks a line as furniture
    is not its size but that it repeats, verbatim, at the same spot near the
    top or bottom of many pages - a shape genuine body text never has.

    Matched on the line's exact text, not a digit-masked pattern: a footnote
    opening `9)` at the same left edge and a similar height on several
    different pages would otherwise be indistinguishable, digits masked out,
    from a page-number footer that actually does vary by page - and reads as
    furniture too.  So a line seen only once or twice in the zone is left alone
    regardless, since on a short act a coincidence is not impossible and
    misreading real content as furniture would silently delete it.

    That leaves exactly one shape out, and it had to be let back in: a running
    head that *numbers* the page.  This used to say a page-numbered header was
    not among the shapes these typesettings actually use.  It is - the Dziennik
    Ustaw's own printing sets `Dziennik Ustaw - 3 - Poz. 191` at the head of
    every page, at body size, and no two of those strings are equal.  Exact
    text plus size together had no case against it, so it read as an ordinary
    sentence and was spliced into whichever provision was open: ten provisions
    of the 2026 consolidated text of the PCC act, and 279 lines across the
    library.  `JOURNAL_HEAD` names that one shape outright, so it needs no
    evidence from repetition - but it is still only honoured inside the zone,
    which is the second thing a running head always is and a sentence about the
    journal never is.

    Repetition is weighed against the length of the document, not only
    counted: a line has to recur on `FURNITURE_PAGE_SHARE` of its pages as
    well as on `FURNITURE_EVIDENCE` of them.  Three identical lines at the
    same spot were once taken as proof on their own, and on a 400-page act
    that proof is cheap - a "Rozdział 2" or a sanction clause that happens to
    open three pages has it, and was deleted from the act.  Deleting text is
    the one mistake here nothing downstream can see, since every later check
    reads the lines this function has already let through.
    """
    groups: dict[tuple[str, int, int], set[int]] = {}
    members: dict[tuple[str, int, int], list[int]] = {}
    named: set[int] = set()
    all_pages: set[int] = set()
    for i, (line, _width, height) in enumerate(raw_lines):
        all_pages.add(line.page)
        if not (line.top < FURNITURE_ZONE or line.top > height - FURNITURE_ZONE):
            continue
        text = line.text.strip()
        # Known by its shape, so no case has to be built from repetition.
        if JOURNAL_HEAD.match(text) or JOURNAL_HEAD_TAIL.match(text) or is_journal_half(text):
            named.add(i)
            continue
        if any(shape.match(text) for shape in PRINT_DATE_SHAPES):
            named.add(i)
            continue
        key = (text, round(line.x0), round(line.top))
        groups.setdefault(key, set()).add(line.page)
        members.setdefault(key, []).append(i)
    needed = max(FURNITURE_EVIDENCE, FURNITURE_PAGE_SHARE * len(all_pages))
    furniture: set[int] = set(named)
    proven = {key[0] for key, pages in groups.items() if len(pages) >= needed}
    for key, pages in groups.items():
        # The same words as a running head proven elsewhere, standing at the
        # edge at another spot: the print date on the landscape pages of an
        # annex, where the page is turned and the stamp moves with it.  The
        # 2.5.0 page share left it on those 12-22 pages of each late PIT, CIT
        # and VAT text, and "2026-09-16" was read into the annex it closed.
        if len(pages) >= needed or key[0] in proven:
            furniture.update(members[key])
        elif len(pages) >= FURNITURE_EVIDENCE:
            # Kept as text on the strength of the page share alone, which is
            # a judgement, so it is written on the line for a person to see:
            # a sanction closing three paragraphs looks exactly like this, and
            # so would a running head the share rule is wrong about.
            for i in members[key]:
                # A row of nothing but digits - the column numbers a table repeats at
                # the top of each page - is certainly not a running head, so it is a
                # certain case and says so (K20.1), not one more doubt.
                if _COLUMN_NUMBERS.match(raw_lines[i][0].text.strip()):
                    raw_lines[i][0].parser_notes.append((
                        "kept_column_numbers",
                        "numeracja kolumn tabeli powtórzona na górze stron: zostaje w tekście "
                        "tabeli, nie jest nagłówkiem ani stopką strony"))
                    continue
                raw_lines[i][0].parser_notes.append((
                    "kept_at_edge",
                    f"wiersz powtarza się w tym samym miejscu przy krawędzi "
                    f"{len(pages)} z {len(all_pages)} stron; program uznał go za "
                    f"treść, nie za nagłówek ani stopkę strony"))
    return furniture


#: Column numbers a table repeats on every page: "1 2 3 4", "(1) (2)", "1 | 2 | 3".
_COLUMN_NUMBERS = re.compile(r"^[\d\s/|.()—–-]+$")

#: How the ink is binned across the page, in points, to find the corridor.
GUTTER_BIN = 2.0

#: How much ink a bin may hold and still count as empty, against the busiest
#: bin on its own page.  Not zero: these are scans, and a speck in the gutter
#: is not a column of text.
GUTTER_FLOOR = 0.05

#: How wide the corridor must be to be a gutter rather than word spacing.
GUTTER_MIN = 6.0

#: What share of a document's pages must show one.  A single page of an
#: otherwise single-column act is a table, not a layout, and splitting an act
#: that has no columns would be far worse than leaving one that has.
GUTTER_PAGE_SHARE = 0.4


def find_text_columns(
    collected: list[tuple[int, list[dict], float, float]], width: float
) -> dict[int, float]:
    """Where each page divides into two columns of body text, if it does.

    `find_margin_column` above finds the *annotation* column, and both of the
    signals it feeds need a drop in type size, because a note set beside the
    text is smaller than the text.  The Dziennik Ustaw printings from before
    2000 are a different thing entirely: two columns of body text in one face.
    Clustering joins a line of the left column to whichever line of the right
    shares its baseline, and out comes one sentence stitched to another -
    `W ustawie z dnia 26 lipca 1991 r. o podatku oraz trwałe ciężary, jeżeli
    pozostają w związ-`.  Nothing downstream recovers from that: an act's own
    title reads as another act's, the block naming it is rejected, and the act that changes it is reported as touching nothing.

    The signal is a corridor of white down the middle of the page: bin the ink
    by x and take the widest run of near-empty bins in the middle third.  A
    single-column act has no such corridor at all - not a narrow one, none -
    so this separates the two without anyone having to rule on how wide the
    space between two words may be.

    Per page, because these are scans: the columns do not sit at the same x
    from one page to the next, and a document-wide average would cut through
    the text on half of them.
    """
    per_page: dict[int, list[list[dict]]] = {}
    heights: dict[int, float] = {}
    for page_no, group, _w, height in collected:
        per_page.setdefault(page_no, []).append(group)
        heights[page_no] = height

    found: dict[int, float] = {}
    for page_no, groups in per_page.items():
        gutter = _corridor(groups, width)
        if gutter is None:
            # The first page of an old issue sets its masthead and table of
            # contents across the full measure and only then starts the two
            # columns, so no corridor runs the height of the page - and the
            # median gutter of the other pages, which the fallback below
            # would give it, missed this scan's own by enough to read the
            # KKS's art. 1 and its neighbour in the right column as one line.
            # The lower half of such a page is columns only.
            half = heights[page_no] / 2
            gutter = _corridor([g for g in groups if min(c["top"] for c in g) > half], width)
        if gutter is not None:
            found[page_no] = gutter

    if len(found) < len(per_page) * GUTTER_PAGE_SHARE:
        return {}
    # A page whose own corridor search failed - something crosses the middle
    # third that should not be there, a stray character from a repealed
    # provision quoted verbatim, say - still needs a split.  The gutter barely
    # moves page to page in the file this was measured against (314-352), so
    # the median of every page that *did* find one is a far better answer than
    # leaving that one page unsplit, which reads its two columns as one
    # sentence and corrupts everything after it on that page.
    if found:
        ordered = sorted(found.values())
        median = ordered[len(ordered) // 2]
        for page_no in per_page:
            found.setdefault(page_no, median)
    return found


def _corridor(groups: list[list[dict]], width: float) -> float | None:
    """Where a corridor of white down the middle third of these rows ends,
    if they have one - see `find_text_columns`."""
    bins = int(width // GUTTER_BIN) + 2
    low, high = int(width * 0.32 // GUTTER_BIN), int(width * 0.68 // GUTTER_BIN)
    ink = [0] * bins
    for group in groups:
        for c in group:
            if not c["text"].strip():
                continue
            first = int(c["x0"] // GUTTER_BIN)
            last = int(c["x1"] // GUTTER_BIN)
            for b in range(max(0, first), min(last + 1, bins)):
                ink[b] += 1
    peak = max(ink) if ink else 0
    if not peak:
        return None
    floor = peak * GUTTER_FLOOR
    best_run = best_start = run = start = 0
    for b in range(low, min(high + 1, bins)):
        if ink[b] <= floor:
            if run == 0:
                start = b
            run += 1
            if run > best_run:
                best_run, best_start = run, start
        else:
            run = 0
    if best_run * GUTTER_BIN >= GUTTER_MIN:
        # The corridor's right-hand edge: where the second column starts.
        return float((best_start + best_run) * GUTTER_BIN)
    return None


#: How far, in points, a note's line may stand above or below the table row it was
#: clustered with and still be told apart from it by height alone: closer than that
#: and it is the same line (a superscript, a rounding of the glyph boxes), further
#: and the clustering would not have joined them.
STAGGER_MIN = 1.5
STAGGER_MAX = 6.0


def _staggered_note(group: list[dict], margin_x: float | None) -> list[dict]:
    """The glyphs of a margin note that was clustered into a row of a table, or none.

    In an annex the note is set in the same size as the cells, so no drop in size
    marks where it starts, and its line stands only two or three points off the row
    beside it: the two were one cluster, sorted by x, and their letters alternated
    ("wirusobójcpzyoczh. ,1 5" - the cell's "wirusobójczych, 15" and the note's
    "poz. 15 w zał. nr 3" - DU/2004/535, zał. 3).  What tells them apart is the
    height of the glyphs: past the margin column, the ones standing off the row's own
    height, all at one height of their own, are the note - whether the row's own
    glyphs stand out there among them or end at the column.  A note smaller than the
    text beside it is already cut at the column by its size and never gets here.
    """
    if margin_x is None:
        return []
    inked = [c for c in group if c["text"].strip()]
    left = Counter(round(c["top"], 1) for c in inked if c["x0"] < margin_x - 1)
    if not left:
        return []
    row = left.most_common(1)[0][0]
    size = Counter(round(c["size"], 1) for c in inked if abs(c["top"] - row) < 0.5).most_common(1)[0][0]
    beyond = [c for c in group if c["x0"] >= margin_x - 1]
    off = [c for c in beyond if c["text"].strip()
           and STAGGER_MIN <= abs(c["top"] - row) <= STAGGER_MAX
           and abs(round(c["size"], 1) - size) < 0.3]
    if len(off) < 3:
        return []
    heights = [c["top"] for c in off]
    if max(heights) - min(heights) > 1.0:
        return []
    return [c for c in beyond if c in off or (not c["text"].strip() and
            min(abs(c["x0"] - o["x1"]) for o in off) < 1.0)]


def _split_columns(
    group: list[dict], margin_x: float | None = None, gutter: float | None = None,
    width: float | None = None, judged: list[tuple[int, str]] | None = None,
) -> list[list[dict]]:
    """Split a clustered line that spans two columns of the page.

    A margin annotation set beside the text shares its baseline with a body
    line, so clustering pulls the two together and the note's words land in the
    middle of a sentence.  Two signals separate them: a wide gap in a different
    size, and - more reliably - the note starting at the page's known margin
    column, which holds even when the body line runs right up to it.

    `judged`, where given, collects the splits that rest on a judgement rather
    than on a clear gap - `(index of the segment cut, why)` - so the reader
    can put them in front of a person (`PdfLine.parser_notes`).  A note cut
    off at a known column after a plain gap is routine and not listed; one cut
    where the text runs flush into the column, or found by `NOTE_GAP` with no
    column known at all, is exactly where a word of the act could land in the
    note, or a note's word in the act.
    """
    lifted = _staggered_note(group, margin_x)
    if lifted:
        # The note's own line is cut out before the row is read; it stands as the last
        # segment, where a note beside the row goes in any case.
        for c in lifted:
            c["note_line"] = True    # `_render_lines` sets the line aside as a note
        taken = {id(c) for c in lifted}
        rest = [c for c in group if id(c) not in taken]
        return _split_columns(rest, margin_x, gutter, width, judged) + [
            sorted(lifted, key=lambda c: c["x0"])]
    chars = sorted(group, key=lambda c: c["x0"])
    is_running_head = bool(RUNNING_HEADER.match("".join(c["text"] for c in chars).strip()))
    segments: list[list[dict]] = [[]]
    prev: dict | None = None
    inked: dict | None = None
    split_at_margin = False
    split_at_gutter = False
    for c in chars:
        if prev is not None:
            gap = c["x0"] - prev["x1"]
            inked_gap = c["x0"] - inked["x1"] if inked is not None else gap
            beside_the_text = (
                width is not None
                and c["text"].strip()
                and inked is not None
                and c["x0"] >= width * NOTE_REGION
                and inked_gap >= NOTE_GAP
                and round(inked["size"], 1) > round(c["size"], 1) + 0.3
            )
            same_size = abs(round(c["size"], 1) - round(prev["size"], 1)) < 0.3
            # A note is smaller than the text it sits *beside*, which is the
            # relation that matters - not its size against the document's
            # average, since a long annex or a long block of directive
            # citations can make the smaller face the commoner one.  Requiring
            # the drop in size also stops a table set wholly in one face from
            # being cut apart wherever a column happens to fall.
            at_margin = (
                margin_x is not None
                and not split_at_margin
                and c["x0"] >= margin_x - 1
                and prev["x0"] < margin_x - 1
                and (round(prev["size"], 1) > round(c["size"], 1) + 0.3
                     # The one row where the note is not smaller than what it
                     # stands beside: a running head's, where the first words of
                     # the note start on the stamp's own line (N5c).
                     or is_running_head)
                # Never through the middle of a number: the margin column of a text
                # of a hundred pages or more falls inside "s. 64/102", and the cut
                # left "02" for the table above it in the annex ("1" + "02" - 39
                # pages of the 1998 rękodzieło act).  A note starts with a word.
                and not (is_running_head and c["text"].isdigit()
                         and prev["text"].isdigit() and gap < 1.0)
            )
            if at_margin:
                split_at_margin = True
            # The page's own gutter, where the document has one.  Once per
            # line and only where a real gap crosses it, so a glyph that
            # happens to sit at that x in a full-width heading is left alone.
            at_gutter = (
                gutter is not None
                and not split_at_gutter
                and c["x0"] >= gutter - 2
                and prev["x0"] < gutter - 2
                # Or a clean crossing with less white: on a scan the left
                # column's last glyph - the hyphen of "przestęp-" - can end
                # three points short of the right column's first, and the
                # KKS's art. 1 was read on into its neighbour.
                and (gap >= 4 or (prev["x1"] <= gutter and c["x0"] >= gutter))
            )
            if at_gutter:
                split_at_gutter = True
            if (gap > 25 and not same_size) or at_margin or at_gutter or beside_the_text:
                if judged is not None and not at_gutter:
                    if at_margin and inked_gap < 3:
                        judged.append((len(segments) - 1,
                                       "tekst dochodzi do kolumny marginesu bez przerwy"))
                    elif beside_the_text and not at_margin and not (gap > 25 and not same_size):
                        judged.append((len(segments) - 1,
                                       f"kolumna marginesu nieustalona; odcięto po przerwie "
                                       f"{inked_gap:.0f} pt przed mniejszym pismem"))
                segments.append([])
                inked = None
        segments[-1].append(c)
        prev = c
        if c["text"].strip():
            inked = c
    segments = [s for s in segments if s]
    return _give_back_bare_marks(segments, judged)


#: What a segment is when it is only the mark of a footnote ("16)", "2)3)") or a
#: lone paragraph sign - never a margin note, which has words.
_BARE_MARK = re.compile(r"^(?:(?:\d{1,3}\)\s*)+|§)$")


def _give_back_bare_marks(segments: list[list[dict]],
                          judged: list[tuple[int, str]] | None) -> list[list[dict]]:
    """Put a cut-off bare mark back on the line it stands on (K20.2).

    The margin cut fires when the text runs up to the margin column and the next
    glyphs are set smaller - which a raised footnote mark always is, and so is
    the "§" that opens a citation wrapped at the line end.  Cut as notes, the
    ryczałt's "dochodu rocznego" lost its "16)" and the Ordynacja lost a "§".
    `judged` is edited to match: the cuts undone are dropped and the indices of
    the others follow the segments they name.
    """
    merged_into_previous: set[int] = set()
    for k in range(1, len(segments)):
        text = "".join(c["text"] for c in sorted(segments[k], key=lambda c: c["x0"])).strip()
        if _BARE_MARK.match(text):
            merged_into_previous.add(k)
    if not merged_into_previous:
        return segments
    out: list[list[dict]] = []
    new_index: dict[int, int] = {}
    for k, segment in enumerate(segments):
        if k in merged_into_previous:
            out[-1].extend(segment)
            continue
        new_index[k] = len(out)
        out.append(list(segment))
    if judged is not None:
        judged[:] = [(new_index[i], why) for i, why in judged
                     if i in new_index and (i + 1) not in merged_into_previous]
    return out


#: How much smaller than the note line it stands on a glyph must be to be a raised mark of
#: that line, and how far past the line's ends it may stand.
_MARK_RATIO = 0.8
_MARK_REACH = 4.0
#: How far, as a share of the line's type size, the centre of a raised glyph may lie from the
#: centre of the line it is raised over.
_MARK_LEVEL = 0.45


def _return_raised_marks_of_notes(
    collected: list[tuple[int, list[dict], float, float]], margin_x: float | None,
) -> list[tuple[int, list[dict], float, float]]:
    """Give a note's raised glyphs back to the note line they belong to.

    A note's raised index ("art. 328⁴", "§ 8¹") is drawn a little higher than the line, so
    it sorts *before* the line's own letters.  `_cluster_chars_into_lines` then offers it to
    the row above, and a body line set in 12 pt is tolerant enough (it takes anything whose
    centre lies within 6.6 pt) to accept it - however far to the right it stands.  Cut off
    at the margin column the glyph became a "note" of its own (`4`, `1 3`), and the note it
    was part of lost its index: "Dodany § 8[1] w art. 328[4]" read "Dodany § 8w art. 328",
    and a bracketed provision of the act was left with a note that named no provision
    (KSH, art. 328⁴ and eleven others; the VAT act's art. 17).

    Only glyphs standing in the margin column on a row that has body text to the left of
    them are moved, and only to the margin part of another row, much larger than they are
    and level with them - a note's own glyphs may themselves have been clustered with the
    body line beneath, so that row is not "nothing but margin".  A note's own glyphs, set at the size of its line, are never
    taken for raised marks, and a mixed row's own raised mark stays where the cut at the
    margin already puts it.
    """
    if margin_x is None:
        return collected
    left = margin_x - 1

    def margin_part(group: list[dict]) -> list[dict]:
        return [c for c in group if c["text"].strip() and c["x0"] >= left]

    def middle(c: dict) -> float:
        return c["top"] + (c["bottom"] - c["top"]) / 2

    by_page: dict[int, list[int]] = {}
    for index, (page, _group, _width, _height) in enumerate(collected):
        by_page.setdefault(page, []).append(index)
    groups = [list(group) for _page, group, _width, _height in collected]
    for indices in by_page.values():
        for i in indices:
            if not any(c["text"].strip() and c["x0"] < left for c in groups[i]):
                continue
            for c in [c for c in groups[i] if c["x0"] >= left]:
                home = None
                for j in indices:
                    inked = margin_part(groups[j])
                    if j == i or not inked:
                        continue
                    size = _dominant_size(inked)
                    if (c["size"] > size * _MARK_RATIO
                            or not min(d["x0"] for d in inked) - _MARK_REACH <= c["x0"]
                            <= max(d["x1"] for d in inked) + _MARK_REACH):
                        continue
                    level = statistics.median(middle(d) for d in inked if d["size"] >= size * 0.9)
                    gap = abs(middle(c) - level)
                    # A mark is raised by a couple of points; the line above or below, a
                    # whole line pitch away, must never take it ("Dod3a3ny").
                    if gap <= _MARK_LEVEL * size and (home is None or gap < home[0]):
                        home = (gap, j)
                if home is not None:
                    groups[i] = [d for d in groups[i] if d is not c]
                    groups[home[1]].append(c)
    return [(page, group, width, height)
            for (page, _old, width, height), group in zip(collected, groups)]


def _dominant_size(chars: list[dict]) -> float:
    sizes = [round(c["size"], 1) for c in chars if c["text"].strip()]
    if not sizes:
        return 0.0
    counts = Counter(sizes)
    top = max(counts.values())
    # Ties break towards the larger size: the body face defines the line.
    return max(s for s, n in counts.items() if n == top)


#: The white between two glyphs, in points, from which they are cells of a table and
#: not words of a line: a word space at 10 pt is about 2.5, and a table's columns are
#: set a good deal further apart than the widest justified space.
CELL_GAP = 7.0


def split_cells(chars: list[dict], base_size: float) -> tuple[tuple[float, float, str], ...]:
    """A line's glyphs cut into cells where the gap between them is `CELL_GAP` or more."""
    inked = sorted((c for c in chars if c["text"].strip()), key=lambda c: c["x0"])
    groups: list[list[dict]] = []
    for c in inked:
        if groups and c["x0"] - groups[-1][-1]["x1"] < CELL_GAP:
            groups[-1].append(c)
        else:
            groups.append([c])
    cells = []
    for group in groups:
        text, _refs, _lead = _render_line(group, base_size)
        if text:
            cells.append((min(c["x0"] for c in group), max(c["x1"] for c in group), text))
    return tuple(cells)


def _render_line(chars: list[dict], base_size: float) -> tuple[str, tuple[int, ...], int | None]:
    """Serialise one line, dropping footnote markers and keeping unit indices.

    Returns the text, every footnote reference found on the line, and - when the
    line *opens* with a superscript reference - that reference separately: in the
    footnote block it is the number of the note itself.
    """
    chars = sorted(chars, key=lambda c: c["x0"])
    base_mids = [
        c["top"] + (c["bottom"] - c["top"]) / 2
        for c in chars
        if abs(c["size"] - base_size) < 0.3
    ]
    base_mid = statistics.median(base_mids) if base_mids else None

    # Kancelaria Sejmu PDFs normally carry real space glyphs.  Only when a line
    # has none do we infer word breaks from horizontal gaps - inferring them
    # unconditionally would split letter-spaced headings ("U S T A W A").
    infer_spaces = not any(c["text"] in (" ", NBSP) for c in chars)

    tagged: list[tuple[bool, dict]] = []
    for c in chars:
        raised = False
        if base_mid is not None and c["size"] < base_size * 0.92:
            mid = c["top"] + (c["bottom"] - c["top"]) / 2
            raised = mid < base_mid - 0.6
        tagged.append((raised, c))

    out: list[str] = []
    refs: list[int] = []
    lead_ref: int | None = None
    prev: dict | None = None
    i = 0
    after_run = False
    while i < len(tagged):
        raised, c = tagged[i]
        if not raised:
            # Word breaks are measured either when the line carries no space
            # glyphs at all, or right after raised text - the typesetter never
            # sets a space next to a superscript, so "art. 477⁸ § 2" arrives as
            # "477" + "[8]" + "§" with the gap as the only evidence of a space.
            if (
                (infer_spaces or after_run)
                and prev is not None
                and c["text"] not in (" ", NBSP)
                # Closing punctuation always hugs the word before it.
                and c["text"] not in ")]}.,;:!?"
            ):
                gap = c["x0"] - prev["x1"]
                if gap > max(1.0, 0.22 * base_size) and (not out or out[-1] != " "):
                    out.append(" ")
            out.append(c["text"])
            prev = c
            after_run = False
            i += 1
            continue

        run: list[dict] = []
        while i < len(tagged) and tagged[i][0]:
            run.append(tagged[i][1])
            i += 1
        run_raw = "".join(x["text"] for x in run)
        run_text = run_raw.strip()
        # A space that belongs after the raised text is itself set in the small
        # face, so it lands inside the run: "477" + "[8] " + "§".
        trailing_space = run_raw.endswith((" ", NBSP))
        if not run_text:
            # A space set in the raised face is still a space.  The typesetter
            # sets the one *after* a superscript in the small face, so it
            # arrives as a run of its own - "art. 128" + "[1]" + " " + "w" -
            # and dropping that run welded the words on either side together:
            # `dodaje się art. 128¹ w brzmieniu:` came out as `wbrzmieniu`, and
            # with it the verb the vocabulary reads.  Emitted here rather than
            # left to the gap rule below, which never sees this run at all.
            if out and out[-1] != " ":
                out.append(" ")
            prev = run[-1]
            after_run = True
            continue
        if FOOTNOTE_REF_RUN.match(run_text):
            found = [int(n) for n in FOOTNOTE_REF_ONE.findall(run_text)]
            if not "".join(out).strip() and found:
                lead_ref = found[0]
            refs.extend(found)
        else:
            # An editorial-unit index (or anything else we do not recognise) is
            # part of the text: "[1]" is how the Sejm renders a superscript 1.
            # The index binds to the number before it, so a space in front of it
            # is dropped: "art. 477" + "[8]" is art. 477⁸, not "art. 477 ⁸".
            if out and out[-1] == " ":
                out.pop()
            # Some printings set the index as plain raised digits rather than
            # as the literal "[1]" the Sejm's own typesetting carries.  Left
            # bare they weld onto the number they belong to - `art. 125` and a
            # raised `1` came out as `art. 1251` - which is a different
            # article and, in an act that changes another, a provision that is not there.
            # The index may carry a letter of its own, raised with it: the
            # Family Code's art. 99²ᵃ is `99` and a raised `2a`, which read as
            # `art. 992a` and swallowed every article after it up to art. 112.
            if re.fullmatch(r"\d{1,3}[a-z]{0,2}", run_text):
                run_text = f"[{run_text}]"
            out.append(run_text)
            if trailing_space:
                out.append(" ")
        # Keep `prev` on the run so the gap to the next glyph is measured from
        # where the raised text actually ends.
        prev = run[-1]
        after_run = True

    text = "".join(out).replace(NBSP, " ")
    text = re.sub(r"[ \t]+", " ", text).strip()
    # An optional hyphen means something only at the end of a line, where
    # `join_wrapped` reads it as a break in the word.  Anywhere else it is an
    # invisible character that makes "dzia\u00adłalność" a different string from
    # "działalność" for search, citation and comparison alike.
    return re.sub("\u00ad(?!$)", "", text), tuple(refs), lead_ref
