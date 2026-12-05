"""Stored lines and the OCR words that stand where they are, without a renderer.

The comparison with the stored text is geometry: which word sits on which line.
So a test builds a page of `StoredLine`s with boxes of a known size and puts
`PWord`s exactly on them, and then moves, drops or changes the one word the
test is about.
"""

from __future__ import annotations

from polish_law_toolkit.visual.align import PWord
from polish_law_toolkit.visual.stored import StoredLine, StoredText

PAGE_HEIGHT = 800.0
LINE_HEIGHT = 10.0
CHAR_WIDTH = 5.0
GAP = 3.0
LEFT = 72.0


def layout(text: str, x0: float = LEFT) -> list[tuple[str, float, float]]:
    """`(token, x0, x1)` for each space-separated token of a line, left to right."""
    out, x = [], x0
    for token in text.split():
        width = len(token) * CHAR_WIDTH
        out.append((token, x, x + width))
        x += width + GAP
    return out


def stored_line(ordinal: int, text: str, top: float, *, role: str = "text",
                unit_id: int | None = 1, x0: float = LEFT, shown: str | None = None,
                corrected: bool = False, opened: list[int] | None = None) -> StoredLine:
    """A line of `text` whose box starts at `top` (points from the top of the page).

    `shown` is what the page really prints when the stored `text` differs from
    it - a word the import dropped - because the box is the line's extent on
    the page and not the extent of whatever was stored.  The box is kept the
    way the database keeps it: PDF user space, origin at the bottom left.
    """
    tokens = layout(shown if shown is not None else text, x0)
    x1 = tokens[-1][2] if tokens else x0
    return StoredLine(
        ordinal=ordinal, page=1, role=role, text=text, unit_id=unit_id,
        opened=opened or [], corrected=corrected,
        bbox=(x0, PAGE_HEIGHT - (top + LINE_HEIGHT), x1, PAGE_HEIGHT - top))


def page_of(*texts: str, first_top: float = 100.0, pitch: float = 14.0,
            **kw) -> list[StoredLine]:
    """One line per text, going down the page."""
    return [stored_line(i, text, first_top + i * pitch, **kw)
            for i, text in enumerate(texts)]


def words_on(line: StoredLine, text: str | None = None, *, conf: float = 95.0,
             tesseract_line: tuple[int, int, int] | None = None) -> list[PWord]:
    """The OCR words of `text` (by default the line's own) standing on `line`.

    Spread from the left edge of the box at the helper's own character width -
    so `text` should be what the box was made from (`stored_line(shown=...)`).
    """
    x0, y0, _x1, y1 = line.bbox
    top, bottom = PAGE_HEIGHT - y1, PAGE_HEIGHT - y0
    return [PWord(token, conf, a, top + 1, b, bottom - 1,
                  tesseract_line or (1, 1, line.ordinal + 1))
            for token, a, b in layout(line.text if text is None else text, x0)]


def whole_page(lines: list[StoredLine], **override: str) -> list[PWord]:
    """OCR agreeing with every line, except where `override` says `ordinal=text`.

    Keyword names are `l<ordinal>`: `whole_page(lines, l2="Podatnik nie może")`.
    """
    words: list[PWord] = []
    for line in lines:
        words += words_on(line, override.get(f"l{line.ordinal}"))
    return words


def as_text(lines: list[StoredLine]) -> StoredText:
    """The page as a `StoredText`, for `run.analyse`."""
    out = StoredText()
    for line in lines:
        out.lines_by_page.setdefault(line.page, []).append(line)
    return out


def stored_from_doc(doc, *, drop: tuple[int, ...] = (), page: int | None = None) -> StoredText:
    """What an import of `doc` would have stored, line for line.

    `drop` leaves out the lines at those positions among the page's lines - an
    import that lost them - and `page` keeps one page only.
    """
    out = StoredText()
    seen: dict[int, int] = {}
    for line in doc.lines:
        if page is not None and line.page != page:
            continue
        bucket = out.lines_by_page.setdefault(line.page, [])
        position = seen.get(line.page, 0)
        seen[line.page] = position + 1
        if position in drop:
            continue
        bucket.append(StoredLine(
            ordinal=line.ordinal, page=line.page, role="text", text=line.text,
            unit_id=1, bbox=(line.x0, line.bbox_y0, line.x1, line.bbox_y1)))
    return out


def ocr_words_of(doc, number: int, scale: float, *, skip: tuple[str, ...] = ()):
    """What Tesseract would read from `doc`'s page: its lines' words, in pixels.

    Each line's words are spread across the line's own box in proportion to
    their length, which is close enough to where the glyphs are for a word to
    land on its line.  `skip` leaves out words by text.
    """
    from polish_law_toolkit.visual.ocr import OcrWord

    height = doc.page_sizes[number][1]
    words = []
    for index, line in enumerate(ln for ln in doc.lines if ln.page == number):
        tokens = line.text.split()
        total = sum(len(t) for t in tokens) + max(0, len(tokens) - 1)
        if not total:
            continue
        top, bottom = height - line.bbox_y1, height - line.bbox_y0
        x, per = line.x0, (line.x1 - line.x0) / total
        for token in tokens:
            width = len(token) * per
            if token not in skip:
                words.append(OcrWord(
                    token, int(x * scale), int(top * scale), int((x + width) * scale),
                    int(bottom * scale), 95.0, (1, 1, index + 1)))
            x += width + per
    return words
