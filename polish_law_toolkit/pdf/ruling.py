"""The tables an annex draws with rules, read from the drawing as grids (`Ruling`).

An annex is set as tables, and most of them are ruled: every cell is a box the PDF
draws.  The text reader (`parsing.tables`) guesses the columns from the white between
the words, which is right for a table without rules and wrong for one with: a cell that
wraps onto a second line becomes a row of its own, a list inside a cell becomes a run
of words, and a heading that stands in no column is taken for a row.  The rules say
where the cells are, so where a page has them the grid is read from them.

A table is the rules that cross one another: a vertical rule and a horizontal one that
cross are drawn as one table, and a page can hold several.  A column edge is a vertical
rule, a row edge a horizontal one.  A table that is not ruled is not a `Ruling`; the
lines of it keep the guess they always had.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Iterable, Sequence

from .model import Graphic, PdfLine, Ruling

#: A rule thinner than this (points) is a line; a rule shorter than this is no rule.
THIN = 2.0

#: Two rules whose positions lie this close (points) are the same rule.
SAME = 1.5

#: How far a rule may stop short of the rule it crosses and still cross it.  A cell
#: drawn as its own box stops its column edges a point or two short of the rule above
#: and below it (the VAT annexes: 1.4-1.9 pt); with less reach each row of such a table
#: is a table of its own, and the page reads as no table at all.
REACH = 2.0

#: A column that runs past the last (or before the first) row rule by more than this
#: (points) has rows beyond it: the table goes on there, over the edge of the page.
EDGE = 3.0

#: Columns drawn with no rule across them are one table when each is at least this long
#: (points) and they share this part of the shorter one's length.
MIN_COLUMN = 100.0
SHARED = 0.8

#: Where in its line a text's height is taken to sit, as a share of its size from
#: the top of the line: the middle of the letters, not their top or foot.
MIDDLE = 0.6


def _clusters(values: Iterable[float]) -> list[float]:
    """The positions a list of rules sits at, with rules within `SAME` of one another as one."""
    groups: list[list[float]] = []
    for value in sorted(values):
        if groups and value - groups[-1][-1] <= SAME:
            groups[-1].append(value)
        else:
            groups.append([value])
    return [sum(group) / len(group) for group in groups]


#: Pieces of one edge that stop this far (points) short of one another still draw it whole:
#: a cell drawn as its own box ends its rules a point or two before the next box begins.
DRAWN_GAP = 4.0


def _drawn(pieces: list[tuple[float, float]], lo: float, hi: float) -> bool:
    """Whether `pieces` (start, end), taken together, run from `lo` to `hi`."""
    if hi <= lo:
        return True
    reach: float | None = None
    for start, end in sorted(pieces):
        if reach is None:
            if start > lo + DRAWN_GAP:
                return False
            reach = end
        elif start > reach + DRAWN_GAP:
            return False
        else:
            reach = max(reach, end)
        if reach >= hi:
            return True
    return False


def _open_edges(xs: Sequence[float], ys: Sequence[float], vs: Sequence[Graphic],
                hs: Sequence[Graphic]) -> tuple[tuple[tuple[int, int], ...], tuple[tuple[int, int], ...]]:
    """The inner edges of a grid that its rules do not draw (`Ruling.open_h`, `Ruling.open_v`).

    A cell that spans two rows has no rule between them; one that spans two columns has
    none between those.  The edge is open where, across the width of a column (or along
    the height of a row), the rules at that position do not run the whole way.  The
    outer edges are the table's own and are never open: a page of the middle of a table
    has no top or bottom rule, and its first row is still a row of its own.
    """
    open_h = []
    for k in range(1, len(ys) - 1):
        at = [(h.x0, h.x1) for h in hs if abs((h.top + h.bottom) / 2 - ys[k]) <= SAME + 0.5]
        for c in range(len(xs) - 1):
            if not _drawn(at, xs[c] + REACH, xs[c + 1] - REACH):
                open_h.append((k, c))
    open_v = []
    for k in range(1, len(xs) - 1):
        at = [(v.top, v.bottom) for v in vs if abs((v.x0 + v.x1) / 2 - xs[k]) <= SAME + 0.5]
        for r in range(len(ys) - 1):
            if not _drawn(at, ys[r] + REACH, ys[r + 1] - REACH):
                open_v.append((k, r))
    return tuple(open_h), tuple(open_v)


def _crosses(vertical: Graphic, horizontal: Graphic) -> bool:
    x = (vertical.x0 + vertical.x1) / 2
    y = (horizontal.top + horizontal.bottom) / 2
    return (horizontal.x0 - REACH <= x <= horizontal.x1 + REACH
            and vertical.top - REACH <= y <= vertical.bottom + REACH)


def _page_rulings(page: int, graphics: Sequence[Graphic]) -> list[Ruling]:
    verticals = [g for g in graphics if g.x1 - g.x0 < THIN and g.bottom - g.top > THIN]
    horizontals = [g for g in graphics if g.bottom - g.top < THIN and g.x1 - g.x0 > THIN]
    rules = verticals + horizontals
    parent = list(range(len(rules)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def join(a: int, b: int) -> None:
        parent[root(a)] = root(b)

    # A rule is drawn in pieces, one a row long: two pieces on one line that meet end
    # to end are one rule, and the rules that cross them make the table.
    for i, a in enumerate(verticals):
        for j in range(i + 1, len(verticals)):
            b = verticals[j]
            if (abs((a.x0 + a.x1) - (b.x0 + b.x1)) / 2 <= SAME
                    and a.top - REACH <= b.bottom and b.top - REACH <= a.bottom):
                join(i, j)
    offset = len(verticals)
    for i, a in enumerate(horizontals):
        for j in range(i + 1, len(horizontals)):
            b = horizontals[j]
            if (abs((a.top + a.bottom) - (b.top + b.bottom)) / 2 <= SAME
                    and a.x0 - REACH <= b.x1 and b.x0 - REACH <= a.x1):
                join(offset + i, offset + j)
    for i, v in enumerate(verticals):
        for j, h in enumerate(horizontals, start=offset):
            if _crosses(v, h):
                join(i, j)

    # A table that goes on over several pages has, on a page of its middle, its columns
    # drawn and nothing across them (its top and bottom are on other pages).  Columns that
    # run the same stretch of the page, with no rule crossing them, are one table.
    members: dict[int, list[int]] = defaultdict(list)
    for i in range(len(rules)):
        members[root(i)].append(i)
    columns = [ids for ids in members.values() if all(i < offset for i in ids)]
    stretch = {ids[0]: (min(verticals[i].top for i in ids), max(verticals[i].bottom for i in ids))
               for ids in columns}
    for n, a in enumerate(columns):
        for b in columns[n + 1:]:
            (a_top, a_bottom), (b_top, b_bottom) = stretch[a[0]], stretch[b[0]]
            shorter = min(a_bottom - a_top, b_bottom - b_top)
            if shorter >= MIN_COLUMN and min(a_bottom, b_bottom) - max(a_top, b_top) >= SHARED * shorter:
                join(a[0], b[0])

    tables: dict[int, tuple[list[Graphic], list[Graphic]]] = defaultdict(lambda: ([], []))
    for i, rule in enumerate(rules):
        group = tables[root(i)]
        (group[0] if i < len(verticals) else group[1]).append(rule)

    out: list[Ruling] = []
    for vs, hs in tables.values():
        xs = _clusters((v.x0 + v.x1) / 2 for v in vs)
        ys = _clusters((h.top + h.bottom) / 2 for h in hs)
        if not vs:
            continue
        # The columns end where the table does on this page: a page of the middle of a
        # table has no top or bottom rule, and the rows run as far as the columns do.
        top, bottom = min(v.top for v in vs), max(v.bottom for v in vs)
        if not ys:
            ys = [top, bottom]
        else:
            if top < ys[0] - EDGE:
                ys.insert(0, top)
            if bottom > ys[-1] + EDGE:
                ys.append(bottom)
        # A grid is at least one cell: two column edges and two row edges; columns drawn
        # with no rule across them need three, or two lines in a page are a table.
        if len(xs) < (2 if hs else 3) or len(ys) < 2:
            continue
        open_h, open_v = _open_edges(xs, ys, vs, hs)
        out.append(Ruling(page=page, top=ys[0], bottom=ys[-1],
                          xs=tuple(xs), ys=tuple(ys), open_h=open_h, open_v=open_v))
    return sorted(out, key=lambda r: (r.page, r.top))


def find_rulings(graphics: Sequence[Graphic]) -> list[Ruling]:
    """Every ruled table in `graphics` (the rules of every page), top to bottom on each page."""
    by_page: dict[int, list[Graphic]] = defaultdict(list)
    for g in graphics:
        if g.kind in ("rect", "line"):
            by_page[g.page].append(g)
    out: list[Ruling] = []
    for page, items in sorted(by_page.items()):
        out.extend(_page_rulings(page, items))
    return out


def mark_rulings(lines: Sequence[PdfLine], graphics: Sequence[Graphic]) -> None:
    """Set `ruled` on every annex line that stands within a ruled table of its page.

    A line is in a table when its middle lies between the table's top and bottom rules;
    a title above the table, or a footnote below it, is not.  Lines that stand in no
    ruled table keep `ruled` at None.

    A line the layout pass took for a margin note is the one exception: a note stands
    beside the text, but a short line (the "zł gr" under a heading cell) can sit in the
    middle of a table's columns and be taken for one.  Such a line that lies wholly
    between the table's outer rules is a cell of it, so it becomes an annex line;
    notes beside the table, outside its columns, stay what they were.
    """
    rulings = find_rulings(graphics)
    by_page: dict[int, list[Ruling]] = defaultdict(list)
    for ruling in rulings:
        by_page[ruling.page].append(ruling)
    for line in lines:
        if line.kind not in ("annex", "margin"):
            continue
        middle = line.top + line.size * MIDDLE
        found = next(
            (r for r in by_page.get(line.page, ())
             if r.top - REACH <= middle <= r.bottom + REACH
             and (line.kind == "annex"
                  or (r.xs[0] - REACH <= line.x0 and line.x1 <= r.xs[-1] + REACH))),
            None,
        )
        if line.kind == "margin":
            if found is None:
                continue
            line.kind = "annex"
        line.ruled = found
