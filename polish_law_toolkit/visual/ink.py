"""Layer 1: ink no text line and no drawn shape accounts for.

Every line the parser kept is painted out of the page - whatever its `kind`,
because running heads, footnotes and margin notes are all things the reader
*did* see - and so is every graphic it collected.  What dark pixels remain
are, by construction, things no part of the pipeline has a record of.  Nothing
here looks at what the ink is; that is layer 2's question.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..pdf.model import PdfDocument, PdfLine
from . import (BLOB_JOIN_PX, GRAPHIC_MARGIN_PT, INK_LEVEL, LINE_MARGIN_PT,
               MIN_BLOB_AREA, RULE_BAND, RULE_MAX_HEIGHT_PT, RULE_MIN_WIDTH_PT)


@dataclass(frozen=True, slots=True)
class Blob:
    """A connected patch of unread ink; the box is in points, top-down."""

    page: int
    x0: float
    top: float
    x1: float
    bottom: float
    area: int  # pixels

    def as_dict(self) -> dict:
        return {"x0": round(self.x0, 1), "top": round(self.top, 1),
                "x1": round(self.x1, 1), "bottom": round(self.bottom, 1),
                "area": self.area}


def line_box(line: PdfLine, page_height: float | None) -> tuple[float, float, float, float]:
    """A line's `(x0, top, x1, bottom)` in top-down points.

    `bbox_y0/y1` are bottom-up and default to zero on a line built by hand; a
    line without them falls back on `top` and its type size, which is all a
    hand-built line knows.
    """
    if page_height and (line.bbox_y0 or line.bbox_y1):
        return line.x0, page_height - line.bbox_y1, line.x1, page_height - line.bbox_y0
    return line.x0, line.top, line.x1, line.top + line.size


def _paint(mask: np.ndarray, box: tuple[float, float, float, float],
           scale: float, margin: float) -> None:
    x0, top, x1, bottom = box
    h, w = mask.shape
    mask[max(0, int((top - margin) * scale)):min(h, int((bottom + margin) * scale) + 1),
         max(0, int((x0 - margin) * scale)):min(w, int((x1 + margin) * scale) + 1)] = False


def _dilate(mask: np.ndarray, dx: int, dy: int) -> np.ndarray:
    """Grow every patch by `dx` pixels sideways and `dy` up and down.

    Wider than tall, because the thing being joined is a line of type: the
    gaps between the words of one line are several pixels, the gap between two
    lines is not, and two lines are two findings.
    """
    out = mask.copy()
    for _ in range(dx):
        grown = out.copy()
        grown[:, 1:] |= out[:, :-1]
        grown[:, :-1] |= out[:, 1:]
        out = grown
    for _ in range(dy):
        grown = out.copy()
        grown[1:] |= out[:-1]
        grown[:-1] |= out[1:]
        out = grown
    return out


def _components(mask: np.ndarray, weight: np.ndarray) -> list[tuple[int, int, int, int, int]]:
    """Connected patches of a boolean mask as `(x0, y0, x1, y1, pixels)`.

    `pixels` counts the ink of `weight` under each patch, not the patch's own
    (dilated) extent - the number a person wants is how much ink is unread.

    Run-based union-find rather than scipy: the mask here is nearly empty on
    a page that was read well, so the work is proportional to the few runs
    left, and the package keeps to the dependencies it declared.
    """
    runs: list[tuple[int, int, int]] = []  # row, start, end (exclusive)
    for y in np.flatnonzero(mask.any(axis=1)):
        row = mask[y].astype(np.int8)
        edges = np.diff(np.concatenate(([0], row, [0])))
        for s, e in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)):
            runs.append((int(y), int(s), int(e)))
    parent = list(range(len(runs)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    previous: list[int] = []
    previous_row = -2
    current: list[int] = []
    for i, (y, s, e) in enumerate(runs):
        if y != previous_row:
            previous = current if previous_row == y - 1 else []
            current = []
            previous_row = y
        for j in previous:
            _, ps, pe = runs[j]
            if ps < e and s < pe:
                parent[find(i)] = find(j)
        current.append(i)
    groups: dict[int, list[int]] = {}
    for i in range(len(runs)):
        groups.setdefault(find(i), []).append(i)
    out = []
    for members in groups.values():
        ys = [runs[i][0] for i in members]
        out.append((min(runs[i][1] for i in members), min(ys),
                    max(runs[i][2] for i in members), max(ys) + 1,
                    sum(int(weight[runs[i][0], runs[i][1]:runs[i][2]].sum()) for i in members)))
    return out


def _paint_head_rules(left: np.ndarray, scale: float) -> None:
    """Paint out the thin wide bar in the top band of the page, in place.

    The rule under the running head is not in `doc.graphics` (the parser throws
    it away) and sits just far enough below the head's own box to escape the
    margin around it.  It is recognised by shape and place alone: a patch of
    ink at most `RULE_MAX_HEIGHT_PT` high and more than `RULE_MIN_WIDTH_PT`
    wide, wholly inside the top `RULE_BAND` of the page.  Taller patches - a
    formula whose bar is joined to its numerator - are left to be reported.
    """
    band = int(left.shape[0] * RULE_BAND)
    if band < 1 or not left[:band].any():
        return
    for x0, y0, x1, y1, _ in _components(left[:band], left[:band]):
        if y1 >= band:          # runs on below the band: not a rule of the head
            continue
        if (y1 - y0) / scale <= RULE_MAX_HEIGHT_PT and (x1 - x0) / scale > RULE_MIN_WIDTH_PT:
            left[y0:y1, x0:x1] = False


def ink_share(grey: np.ndarray, scale: float,
              box: tuple[float, float, float, float]) -> float:
    """The share of pixels inside a box, in points, that are ink.

    What separates a stored line the page does not show (no ink in its box)
    from one OCR merely failed to read.
    """
    x0, top, x1, bottom = box
    h, w = grey.shape
    patch = grey[max(0, int(top * scale)):min(h, int(bottom * scale) + 1),
                 max(0, int(x0 * scale)):min(w, int(x1 * scale) + 1)]
    return float((patch < INK_LEVEL).mean()) if patch.size else 0.0


def unread_ink(grey: np.ndarray, scale: float, page_no: int, doc: PdfDocument,
               lines: list[PdfLine] | None = None,
               boxes: list[tuple[float, float, float, float]] | None = None,
               ) -> tuple[float, list[Blob]]:
    """`(share of ink unread, the patches it forms)` for one rendered page.

    `lines` defaults to every line of `doc` on the page; the caller passes its
    own to ask what would be unread *without* some of them - which is how a
    test removes a line and looks for the hole.

    `boxes` replaces the lines altogether with the boxes of the lines the
    import *stored* (every role), top-down in points: what is unread is then
    what the database has no record of, so a line the import dropped leaves a
    hole instead of being painted over by the reader's own copy of it.  Drawn
    shapes still come from `doc`: the database does not keep them.
    """
    ink = grey < INK_LEVEL
    total = int(ink.sum())
    if total == 0:
        return 0.0, []
    page_height = (doc.page_sizes.get(page_no) or (None, grey.shape[0] / scale))[1]
    left = ink.copy()
    if boxes is not None:
        for box in boxes:
            _paint(left, box, scale, LINE_MARGIN_PT)
    else:
        if lines is None:
            lines = [ln for ln in doc.lines if ln.page == page_no]
        for ln in lines:
            _paint(left, line_box(ln, page_height), scale, LINE_MARGIN_PT)
    for g in doc.graphics:
        if g.page == page_no:
            _paint(left, (g.x0, g.top, g.x1, g.bottom), scale, GRAPHIC_MARGIN_PT)
    # Graphics the parser discarded on purpose - the rule under the running
    # head - are not in `doc.graphics`; the margin around the head covers a
    # hairline flush against it, and `_paint_head_rules` the one set lower.
    _paint_head_rules(left, scale)
    joined = _dilate(left, BLOB_JOIN_PX, 1) if left.any() else left
    blobs = []
    for x0, y0, x1, y1, area in _components(joined, left):
        if area < MIN_BLOB_AREA:
            continue
        blobs.append(Blob(page_no, x0 / scale, y0 / scale, x1 / scale,
                          y1 / scale, area))
    unread = sum(b.area for b in blobs)
    return unread / total, blobs
