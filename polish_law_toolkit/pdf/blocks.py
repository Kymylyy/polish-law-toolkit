"""Fractional and stacked formulas printed in the body of a provision.

A formula is typeset with no markup of its own: a thin drawn rule for the
fraction bar, and lines set in a math face (``CambriaMath``) above and below
it.  Left to :mod:`polish_law_toolkit.pdf.layout`'s ordinary classifier, the numerator
and denominator either look like a footnote (too small to be body text) or, at
body size, like an unrelated pair of sentences with nothing tying them to the
bar between them.

This module runs after that classifier and before anything else sees the
lines: it collapses each formula into one synthetic ``PdfLine`` with a
canonical, linear rendering - ``(licznik) / (mianownik)ogon`` for a fraction,
the plain paragraph text for a stacked formula - so every downstream consumer
(the tree builder, FTS, diffing, exports) keeps working exactly as it does for
an ordinary line of prose.  ``block_parts`` carries the pieces a block-aware
view can lay out the way the PDF does; nothing else needs to know they exist.
"""

from __future__ import annotations

from .model import Graphic, PdfLine, SMALL_TYPE_STEP
from .notes import join_wrapped

#: How far, in points, a candidate numerator/denominator line's top may drift
#: from the previous one before it belongs to a different piece of content.
STACK_GAP = 20.0
#: How far to the right of a fraction bar's own right edge a trailing fragment
#: ("∙100 %.", ".") may still start and count as that fraction's tail.
TAIL_X_TOLERANCE = 15.0
#: A stacked (bar-less) formula follows a line ending in one of these.
FORMULA_TRIGGER_SUFFIXES = ("wzoru:", "wzór:")


def _stack(
    indexed: list[tuple[int, PdfLine]], bar: Graphic, body_size: float, *, upward: bool
) -> list[tuple[int, PdfLine]]:
    """The run of small, math-set lines immediately above or below a bar."""
    candidates = [
        (i, ln)
        for i, ln in indexed
        if ln.page == bar.page
        and ln.kind == "body"
        and ln.size < body_size - SMALL_TYPE_STEP
        and ln.x0 < bar.x1 + 10
        and ln.x1 > bar.x0 - 10
        and ((ln.top < bar.top) if upward else (ln.top > bar.top))
    ]
    candidates.sort(key=lambda pair: pair[1].top, reverse=upward)
    picked: list[tuple[int, PdfLine]] = []
    last_top = bar.top
    for i, ln in candidates:
        if abs(ln.top - last_top) > STACK_GAP:
            break
        picked.append((i, ln))
        last_top = ln.top
    if upward:
        picked.reverse()
    return picked


def _find_tail(
    indexed: list[tuple[int, PdfLine]], bar: Graphic, top_lo: float, top_hi: float
) -> tuple[int, PdfLine] | None:
    """The body-size fragment set to the right of the bar, level with the formula."""
    best: tuple[int, PdfLine] | None = None
    for i, ln in indexed:
        if ln.page != bar.page or ln.kind != "body":
            continue
        if not (bar.x1 - 2 <= ln.x0 <= bar.x1 + TAIL_X_TOLERANCE):
            continue
        if not (top_lo - 5 <= ln.top <= top_hi + 5):
            continue
        if best is None or ln.top < best[1].top:
            best = (i, ln)
    return best


#: How close, in points, a vertical rule must come to a horizontal one to be
#: part of the same ruled table.
TABLE_JOIN = 2.0


def _vertical_rules(graphics: list[Graphic]) -> dict[int, list[Graphic]]:
    """Every thin vertical rule, by page."""
    out: dict[int, list[Graphic]] = {}
    for g in graphics:
        if g.kind in ("rect", "line") and (g.x1 - g.x0) <= 2.0 and (g.bottom - g.top) >= 3.0:
            out.setdefault(g.page, []).append(g)
    return out


def _is_table_rule(bar: Graphic, verticals: dict[int, list[Graphic]]) -> bool:
    """Whether a horizontal rule is a border of a ruled table, not a fraction bar.

    A fraction bar stands alone.  A table's rows are separated by rules of
    exactly the same shape - thin, wider than 20pt - but every one of them
    meets the table's vertical rules.  Without asking, the tax scale of
    art. 27 ust. 1 of the PIT act, a table in 10pt type, was read as a
    fraction: "(Podstawa obliczenia podatku Podatek wynosi w złotych) /
    (ponad do) …", with the first bracket of the scale repeated at the end,
    in every consolidated text since 2016.
    """
    for g in verticals.get(bar.page, ()):
        if not (bar.x0 - TABLE_JOIN <= g.x0 <= bar.x1 + TABLE_JOIN):
            continue
        if g.top - TABLE_JOIN <= bar.bottom and g.bottom + TABLE_JOIN >= bar.top:
            return True
    return False


#: How far, in points, a piece of the middle row may reach into the bar's span and still
#: count as standing beside the fraction rather than under it.
EQUATION_BAR_SLACK = 3.0


def _split_off(text: str, glyphs: int) -> tuple[str, str]:
    """`text` cut after its first `glyphs` non-space characters, both halves stripped.

    The cells of a line carry the spacing the PDF printed ("S− 0,5xW"), `text` the
    spacing the reader normalised it to ("S−0,5 x W"); the two agree on every
    character but the blanks, so the cut found in one is made in the other by
    counting what is not a blank.
    """
    seen = 0
    for at, char in enumerate(text):
        if not char.isspace():
            seen += 1
        if seen == glyphs:
            return text[: at + 1].strip(), text[at + 1:].strip()
    return text.strip(), ""


def _beside_the_bar(
    row: PdfLine, bar: Graphic
) -> tuple[str, str] | None:
    """The row's words before and after the bar, or `None` if it is not a row set beside one.

    A fraction inside an equation ("Z = [K%-3%/K%] x ...") has its bar on the middle of
    the line the equals sign is on: the words before it stand left of the bar, the
    rest right of it, and nothing of the row is under the bar itself.  The row's
    cells say where the gaps are; a row with a cell over the bar is something
    else (a table row, prose crossing a rule) and is not read as one.
    """
    if not row.cells:
        return None
    before: list[str] = []
    after: list[str] = []
    for x0, x1, text in row.cells:
        if x1 <= bar.x0 + EQUATION_BAR_SLACK:
            before.append(text)
        elif x0 >= bar.x1 - EQUATION_BAR_SLACK:
            after.append(text)
        else:
            return None
    glyphs = lambda parts: sum(1 for t in parts for c in t if not c.isspace())  # noqa: E731
    if glyphs(before) + glyphs(after) != sum(1 for c in row.text if not c.isspace()):
        return None  # the cells and the text disagree on what the row says
    lead, rest = _split_off(row.text, glyphs(before))
    return lead, rest


def _math_stack(
    indexed: list[tuple[int, PdfLine]], bar: Graphic, middle: PdfLine, *, upward: bool
) -> list[tuple[int, PdfLine]]:
    """The run of math-set lines above or below the middle row, standing over the bar.

    Unlike `_stack`, which finds the small type of a stand-alone fraction, these
    lines are the size of the text: it is the bar and the face that tell them
    apart, not the size.
    """
    candidates = [
        (i, ln)
        for i, ln in indexed
        if ln.page == bar.page
        and ln.kind == "body"
        and ln.math_font
        and ln is not middle
        and ln.x0 < bar.x1 + 10
        and ln.x1 > bar.x0 - 10
        and ((ln.top < middle.top) if upward else (ln.top > middle.top))
    ]
    candidates.sort(key=lambda pair: pair[1].top, reverse=upward)
    picked: list[tuple[int, PdfLine]] = []
    last_top = middle.top
    for i, ln in candidates:
        if abs(ln.top - last_top) > STACK_GAP:
            break
        picked.append((i, ln))
        last_top = ln.top
    if upward:
        picked.reverse()
    return picked


def _detect_equation_fractions(
    lines: list[PdfLine], graphics: list[Graphic], body_size: float, base_x0: float
) -> tuple[dict[int, PdfLine], set[int]]:
    """A fraction printed inside an equation line, all in the size of the text.

    "Z = (K%-3%)/K% x (S-0,5 x W) x E x 0,85" is set as three lines - numerator,
    the line with the sign, denominator - with a drawn bar between the first
    and the last at the height of the middle one.  None of them is small type, so
    `_detect_fractions` passes it by, and `_detect_stacked` joins the lines top to
    bottom: "K %-3 % Z= x (S-0,5 x W) x E x 0,85 K %", the words in the order the
    PDF is read and not the order the formula is.  The bar says which is which: the
    middle row is the one it crosses, the numerator and the denominator are
    the math lines over and under it, and the row's own words go before and after
    the fraction.  The blocks this makes read in the formula's order.
    """
    indexed = list(enumerate(lines))
    verticals = _vertical_rules(graphics)
    bars = [g for g in graphics
            if g.kind == "rect" and (g.bottom - g.top) < 2.0 and (g.x1 - g.x0) > 20]
    replacements: dict[int, PdfLine] = {}
    consumed: set[int] = set()
    for bar in bars:
        if _is_table_rule(bar, verticals):
            continue
        middles = [
            (i, ln) for i, ln in indexed
            if ln.page == bar.page and ln.kind == "body" and ln.math_font
            and ln.top <= bar.top <= ln.top + ln.size
        ]
        if len(middles) != 1:
            continue
        middle_index, middle = middles[0]
        beside = _beside_the_bar(middle, bar)
        if beside is None:
            continue
        numerator = _math_stack(indexed, bar, middle, upward=True)
        denominator = _math_stack(indexed, bar, middle, upward=False)
        if not numerator or not denominator:
            continue
        group = list(numerator) + [(middle_index, middle)] + list(denominator)
        idxs = [i for i, _ in group]
        if any(i in consumed for i in idxs):
            continue

        lead, tail = beside
        num_text = join_wrapped([ln.text for _, ln in numerator])
        den_text = join_wrapped([ln.text for _, ln in denominator])
        text = " ".join(part for part in (lead, f"({num_text}) / ({den_text})", tail) if part)
        replacements[min(idxs)] = PdfLine(
            page=bar.page,
            top=min(ln.top for _, ln in group),
            x0=base_x0,
            x1=max(ln.x1 for _, ln in group),
            size=body_size,
            bold=False,
            text=text,
            bbox_y0=min(ln.bbox_y0 for _, ln in group),
            bbox_y1=max(ln.bbox_y1 for _, ln in group),
            kind="body",
            block="equation_fraction",
            block_parts=(lead, num_text, den_text, tail),
        )
        consumed.update(idxs)
    return replacements, consumed


def _detect_fractions(
    lines: list[PdfLine], graphics: list[Graphic], body_size: float, base_x0: float,
    blocked: frozenset[int] | set[int] = frozenset(),
) -> tuple[dict[int, PdfLine], set[int]]:
    indexed = list(enumerate(lines))
    verticals = _vertical_rules(graphics)
    bars = [g for g in graphics if g.kind == "rect" and (g.bottom - g.top) < 2.0 and (g.x1 - g.x0) > 20]
    replacements: dict[int, PdfLine] = {}
    consumed: set[int] = set(blocked)
    noted: set[int] = set()
    for bar in bars:
        numerator = _stack(indexed, bar, body_size, upward=True)
        denominator = _stack(indexed, bar, body_size, upward=False)
        if not numerator or not denominator:
            continue
        if _is_table_rule(bar, verticals):
            # It would have been a fraction, and is not: a reading, so it is
            # written on the table's first line for a person to confirm.
            first_index, first = numerator[0]
            if first_index not in noted:
                noted.add(first_index)
                first.parser_notes.append((
                    "table_not_fraction",
                    "linie nad i pod tym wierszem to krawędzie tabeli (dochodzą do nich "
                    "pionowe linie ramki), więc tabela została tekstem, a nie wzorem "
                    "z kreską ułamkową"))
            continue
        top_lo = numerator[0][1].top
        top_hi = denominator[-1][1].top
        tail = _find_tail(indexed, bar, top_lo, top_hi)

        group = list(numerator) + list(denominator) + ([tail] if tail else [])
        idxs = [i for i, _ in group]
        if any(i in consumed for i in idxs):
            continue

        num_text = join_wrapped([ln.text for _, ln in numerator])
        den_text = join_wrapped([ln.text for _, ln in denominator])
        tail_text = tail[1].text if tail else ""
        text = f"({num_text}) / ({den_text}){tail_text}"

        first_idx = min(idxs)
        synthetic = PdfLine(
            page=bar.page,
            top=min(ln.top for _, ln in group),
            x0=base_x0,
            x1=max(ln.x1 for _, ln in group),
            size=body_size,
            bold=False,
            text=text,
            bbox_y0=min(ln.bbox_y0 for _, ln in group),
            bbox_y1=max(ln.bbox_y1 for _, ln in group),
            kind="body",
            block="fraction",
            block_parts=(num_text, den_text, tail_text),
        )
        replacements[first_idx] = synthetic
        consumed.update(idxs)
    return replacements, consumed


def _detect_stacked(
    lines: list[PdfLine], body_size: float, already_consumed: set[int]
) -> tuple[dict[int, PdfLine], set[int]]:
    replacements: dict[int, PdfLine] = {}
    consumed: set[int] = set()
    n = len(lines)
    i = 0
    while i < n:
        ln = lines[i]
        if (
            i not in already_consumed
            and ln.kind == "body"
            and ln.text.rstrip().lower().endswith(FORMULA_TRIGGER_SUFFIXES)
        ):
            group: list[PdfLine] = []
            j = i + 1
            while (
                j < n
                and j not in already_consumed
                and j not in consumed
                and lines[j].kind == "body"
                and lines[j].math_font
                and lines[j].page == ln.page
            ):
                group.append(lines[j])
                j += 1
            if group:
                text = join_wrapped([g.text for g in group])
                synthetic = PdfLine(
                    page=group[0].page,
                    top=group[0].top,
                    x0=group[0].x0,
                    x1=max(g.x1 for g in group),
                    size=body_size,
                    bold=False,
                    text=text,
                    bbox_y0=min(g.bbox_y0 for g in group),
                    bbox_y1=max(g.bbox_y1 for g in group),
                    kind="body",
                    block="stacked",
                    block_parts=tuple(g.text for g in group),
                )
                replacements[i + 1] = synthetic
                consumed.update(range(i + 1, j))
                i = j
                continue
        i += 1
    return replacements, consumed


def apply_blocks(
    lines: list[PdfLine], graphics: list[Graphic], body_size: float, base_x0: float
) -> list[PdfLine]:
    """Collapse fraction and stacked formulas into single synthetic lines.

    Returns a new list in the same reading order, with each formula's lines
    replaced by one entry (placed where the first consumed line was) and every
    other line passed through unchanged.
    """
    # The equation read first: its lines are text-size math, which the other two
    # would take for a stack of lines to join top to bottom.
    eq_repl, eq_consumed = _detect_equation_fractions(lines, graphics, body_size, base_x0)
    frac_repl, frac_consumed = _detect_fractions(
        lines, graphics, body_size, base_x0, blocked=eq_consumed)
    frac_repl = {**eq_repl, **frac_repl}
    frac_consumed = frac_consumed | eq_consumed
    stacked_repl, stacked_consumed = _detect_stacked(lines, body_size, frac_consumed)
    consumed = frac_consumed | stacked_consumed

    out: list[PdfLine] = []
    for i, ln in enumerate(lines):
        if i in frac_repl:
            out.append(frac_repl[i])
        elif i in stacked_repl:
            out.append(stacked_repl[i])
        elif i not in consumed:
            out.append(ln)
    return out
