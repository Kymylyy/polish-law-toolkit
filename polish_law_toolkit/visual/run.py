"""The visual check over a whole PDF: render, compare, collect."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from ..eli_client import sha256
from ..pdf.model import PdfDocument
from . import DPI, OCR_DPI, OCR_NOW, OCR_OFF, OCR_QUEUE, VISUAL_VERSION
from .compare import Word, compare_page
from .align import PWord, judge_page, undo_column_shift
from .ink import Blob, ink_share, line_box, unread_ink
from .stored import StoredLine, StoredText, load_stored
from .render import render_pages
from . import ocr as tesseract

#: The most names a page's stored word lists keep.  A page OCR cannot read at
#: all would otherwise store a thousand words nobody will scroll.
MAX_WORDS_KEPT = 120


@dataclass(slots=True)
class PageVisual:
    page: int
    ink_ratio: float = 0.0
    blobs: list[Blob] = field(default_factory=list)
    ocr_status: str = "pominieto"
    ocr_missing: list[str] = field(default_factory=list)
    ocr_extra: list[str] = field(default_factory=list)
    numbers_missing: list[str] = field(default_factory=list)
    #: What OCR found against the stored lines (`align`), and which way the page
    #: was compared: `wiersze`, `strona`, or `None` where OCR did not run.
    findings: list[dict] = field(default_factory=list)
    chars: dict = field(default_factory=dict)
    ocr_method: str | None = None

    def as_row(self) -> dict:
        return {"page": self.page, "ink_ratio": self.ink_ratio,
                "blobs": [b.as_dict() for b in self.blobs],
                "ocr_status": self.ocr_status, "ocr_missing": self.ocr_missing,
                "ocr_extra": self.ocr_extra,
                "numbers_missing": self.numbers_missing,
                "findings": self.findings, "chars": self.chars,
                "ocr_method": self.ocr_method}


@dataclass(slots=True)
class VisualReport:
    pages: list[PageVisual] = field(default_factory=list)
    version: str = VISUAL_VERSION

    def rows(self) -> list[dict]:
        return [p.as_row() for p in self.pages]


def _ocr_page(read: list[tesseract.OcrWord], scale: float, number: int,
              height_pt: float, doc: PdfDocument,
              stored: list[StoredLine] | None = None, *,
              boxes: list[tuple] | None = None,
              units: dict | None = None,
              blobs: list[Blob] = (), ink: Callable[[tuple], float] | None = None,
              ) -> PageVisual:
    """Layer 2 for one page: set what OCR read against the page's stored lines.

    `stored` is what the import wrote for the page.  Given it, each OCR word is
    placed on the stored line it sits on and every line is judged on its own
    (`align.judge_page`); without it - an older import with no line boxes, or a
    caller that has no database - the page's words are set against `doc.lines`,
    what the reader read, as before.  Formula boxes and drawn shapes always
    come from `doc`: the database holds no record of either.
    """
    lines = [ln for ln in doc.lines if ln.page == number]
    height = (doc.page_sizes.get(number) or (None, height_pt))[1]
    # Where the parser read a formula as a block, or in a math face: Tesseract
    # reads stacked fractions as noise and the parser's reading is the better
    # one, so words inside these boxes are not compared.
    doc_boxes = undo_column_shift([line_box(ln, height) for ln in lines],
                                  doc.column_shifts.get(number, 0.0))
    if doc_boxes is None:       # a two-column page whose columns cannot be told apart
        doc_boxes = [line_box(ln, height) for ln in lines]
    formulas = [box for ln, box in zip(lines, doc_boxes) if ln.math_font or ln.block]
    words = []
    for w in read:
        cx, cy = (w.x0 + w.x1) / 2 / scale, (w.top + w.bottom) / 2 / scale
        inside = any(x0 - 2 <= cx <= x1 + 2 and top - 2 <= cy <= bottom + 2
                     for x0, top, x1, bottom in formulas)
        words.append(Word(w.text, w.confidence, ignore=inside))
    texts = [ln.text for ln in (stored if stored is not None else lines)]
    result = compare_page(texts, words)
    page = PageVisual(number, ocr_status="ok",
                      ocr_missing=result.missing[:MAX_WORDS_KEPT],
                      ocr_extra=result.extra[:MAX_WORDS_KEPT],
                      numbers_missing=result.numbers_missing[:MAX_WORDS_KEPT])
    if stored is None:
        return page
    points = [PWord(w.text, w.confidence, w.x0 / scale, w.top / scale,
                    w.x1 / scale, w.bottom / scale, w.line, word.ignore)
              for w, word in zip(read, words)]
    judged = judge_page(
        points, stored, height, boxes=boxes, units=units, blobs=[(b.x0, b.top, b.x1, b.bottom) for b in blobs],
        graphic_boxes=[(g.x0, g.top, g.x1, g.bottom) for g in doc.graphics
                       if g.page == number], ink_share=ink)
    page.findings, page.chars, page.ocr_method = (
        judged.findings, judged.chars, judged.method)
    return page


#: What `analyse` asks of whoever remembers words between runs: the words of
#: a page it already holds, as `OcrWord`s, or `None`.
Cached = Callable[[int], "list[tesseract.OcrWord] | None"]


def analyse(pdf_bytes: bytes, doc: PdfDocument, *,
            pages: set[int] | None = None, ocr: "str | bool" = OCR_NOW,
            cached: Cached | None = None, stored: StoredText | None = None,
            on_ocr: Callable[[int, list[tesseract.OcrWord]], None] | None = None,
            on_page: Callable[[int, int], None] | None = None) -> VisualReport:
    """Look at every page of `pdf_bytes` against what `doc` made of it.

    `pages` narrows to some 1-based page numbers, for a person re-checking a
    few by hand.  Pages are rendered one at a time.  Layer 1 costs a tenth of
    a second for a dozen pages; layer 2 is ~1.4 s a page, and is reported as
    `niedostepny` where Tesseract is not installed, `pominieto` where it was
    not asked for (`OCR_OFF`) and `w_kolejce` where the page waits for a job
    (`OCR_QUEUE`) - different states, which the page must not collapse into
    "no findings".

    Words come from `cached` when it has them: a reprocess rewrites every
    page's row, and without a memory the whole library would go back to the
    queue each time.  What Tesseract reads here is handed to `on_ocr` to be
    kept.  `on_page(done, total)` is called after each page, so a job that
    takes minutes can say how far it has got.

    `stored` is what the import wrote (`stored.load_stored`).  A page whose
    every stored line has a box is judged against it: the unread-ink layer
    paints the *stored* boxes, so a line the import dropped is a hole, and OCR
    is compared line by line.  Any other page keeps the reader-only path.
    """
    ocr = _mode(ocr)
    report = VisualReport()
    total = (len([n for n in pages if 1 <= n <= doc.page_count])
             if pages is not None else doc.page_count)
    use_ocr = ocr != OCR_OFF and tesseract.available()
    status = "pominieto" if ocr == OCR_OFF else "niedostepny"
    for number, grey, scale in render_pages(pdf_bytes, DPI, pages):
        height = (doc.page_sizes.get(number) or (None, grey.shape[0] / scale))[1]
        held = (stored.lines_by_page.get(number, [])
                if stored is not None and stored.page_has_boxes(number) else None)
        shift = doc.column_shifts.get(number, 0.0)
        boxes = None
        if held is not None:
            boxes = undo_column_shift([ln.box(height) for ln in held], shift)
            if boxes is None:   # the columns cannot be told apart: no geometry to judge by
                held = None
        if boxes is None:
            # The reader's own lines, with the right column put back, so a
            # two-column page is not drawn half over the other half.
            own = [ln for ln in doc.lines if ln.page == number]
            boxes = undo_column_shift([line_box(ln, height) for ln in own], shift)
        ratio, blobs = unread_ink(grey, scale, number, doc, boxes=boxes)
        page = PageVisual(number, ratio, blobs, ocr_status=status)
        if use_ocr:
            try:
                words = cached(number) if cached else None
                if words is None and ocr == OCR_QUEUE:
                    page.ocr_status = "w_kolejce"
                else:
                    if words is None:
                        (_, big, big_scale), = render_pages(
                            pdf_bytes, OCR_DPI, {number})
                        words = tesseract.read_words(big)
                        if on_ocr:
                            on_ocr(number, words)
                    else:
                        big_scale = OCR_DPI / 72
                    second = _ocr_page(
                        words, big_scale, number, grey.shape[0] / scale, doc,
                        held, boxes=boxes if held is not None else None,
                        units=stored.units if stored is not None else None, blobs=blobs,
                        ink=lambda box, _g=grey, _s=scale: ink_share(_g, _s, box))
                    page.ocr_status = second.ocr_status
                    page.ocr_missing = second.ocr_missing
                    page.ocr_extra = second.ocr_extra
                    page.numbers_missing = second.numbers_missing
                    page.findings = second.findings
                    page.chars = second.chars
                    page.ocr_method = second.ocr_method
            except Exception:  # Tesseract died on this page; the rest go on
                page.ocr_status = "blad"
        report.pages.append(page)
        if on_page:
            on_page(len(report.pages), total)
    return report


def _mode(ocr: "str | bool | None") -> str:
    """The OCR mode, from a mode or from the booleans older callers pass."""
    if ocr is None:
        return OCR_QUEUE
    if ocr is True:
        return OCR_NOW
    if ocr is False:
        return OCR_OFF
    return ocr


def record(db, text_id: int, pdf_bytes: bytes, doc: PdfDocument, *,
           pages: set[int] | None = None, ocr: "str | bool | None" = OCR_QUEUE,
           on_page: Callable[[int, int], None] | None = None) -> str | None:
    """Analyse a stored text's PDF and keep the result; the failure, if any.

    Returns a sentence instead of raising, and never touches the import: the
    check is BETA and soft, so a renderer that chokes on one odd file must cost
    that file its visual check and nothing else - the same bargain `verify`
    strikes for a report it could not finish.  `None` means it was stored.

    `ocr` is the import's own policy by default: measure the ink now and leave
    the reading of every page to a `wizualna` job (`OCR_QUEUE`).  A caller that
    has been asked to do the whole job - `polish_law_toolkit wizualna`, that job itself -
    says `OCR_NOW`.

    What Tesseract reads is committed page by page: a file of 400 pages takes
    ten minutes, and a write transaction held open that long would stop every
    other writer.  So the caller must not be holding one of its own - the
    commit would end it.
    """
    from ..db.runs import new_run_id

    mode = _mode(ocr)
    sha = sha256(pdf_bytes)
    engine = tesseract.engine() if mode != OCR_OFF and tesseract.available() else ""

    def cached(number: int):
        try:
            raw = db.get_page_ocr(sha, number, OCR_DPI, engine)
        except Exception:
            # `analyse` swallows whatever a page raises and goes on; a failed
            # query would leave PostgreSQL refusing every later one on this
            # connection, `keep`'s commit included, until a rollback.
            db.conn.rollback()
            raise
        return None if raw is None else [tesseract.OcrWord.from_list(w) for w in raw]

    def keep(number: int, words) -> None:
        with db.conn:
            db.put_page_ocr(sha, number, OCR_DPI, engine,
                            [w.as_list() for w in words])

    try:
        report = analyse(pdf_bytes, doc, pages=pages, ocr=mode,
                         stored=load_stored(db, text_id),
                         cached=cached if engine else None,
                         on_ocr=keep if engine else None, on_page=on_page)
    except Exception as exc:  # the renderer is a native library; anything goes
        # Whatever it was may have been a failed query, and the caller goes on
        # using this connection.
        db.conn.rollback()
        return f"Kontrola obrazem (BETA) nie mogła zostać wykonana: {exc}"
    rows = report.rows()
    with db.conn:
        if pages is None:
            db.replace_page_visual(text_id, new_run_id(), report.version, rows)
        else:
            db.merge_page_visual(text_id, new_run_id(), report.version, rows)
    return None
