"""A PDF's pages as grey bitmaps, and the scale between points and pixels."""

from __future__ import annotations

import io
import threading
from typing import Iterator

import numpy as np

from . import DPI

#: PDFium keeps global state and is not safe to call from several threads at
#: once: a page that opens thirty crops makes the browser ask for thirty page
#: pictures together, the server answers them from its thread pool, and the
#: calls that overlap fail with "Failed to load page/document" - a 500, which
#: the crop shows as an empty frame with only the red box drawn on it.  Every
#: use of the library in this module goes through this lock.
PDFIUM_LOCK = threading.RLock()


def render_pages(pdf_bytes: bytes, dpi: int = DPI,
                 pages: set[int] | None = None) -> Iterator[tuple[int, np.ndarray, float]]:
    """Yield `(page_no, grey, scale)` for each page, one at a time.

    `scale` is pixels per point, so a box in PDF points maps to pixels by
    multiplying.  One page is alive at once: a 400-page code rendered in full
    would hold hundreds of megabytes the caller has no use for, on a machine
    with 8 GB.  `pages` narrows to those 1-based numbers.
    """
    import pypdfium2 as pdfium  # imported here: only this package needs it

    scale = dpi / 72.0
    # The lock is held per page, not across the `yield`: the caller works on
    # the bitmap (OCR, ink) for seconds, and holding it then would stall every
    # page picture the browser asks for meanwhile.  The document is opened
    # afresh for each page for the same reason.
    with PDFIUM_LOCK:
        document = pdfium.PdfDocument(pdf_bytes)
        try:
            count = len(document)
        finally:
            document.close()
    for index in range(count):
        number = index + 1
        if pages is not None and number not in pages:
            continue
        with PDFIUM_LOCK:
            document = pdfium.PdfDocument(pdf_bytes)
            try:
                page = document[index]
                try:
                    bitmap = page.render(scale=scale)
                    grey = np.asarray(bitmap.to_pil().convert("L"))
                finally:
                    page.close()
            finally:
                document.close()
        yield number, grey, scale


def render_png(pdf_bytes: bytes, page_no: int, dpi: int = 110) -> bytes:
    """One page as PNG bytes - for the page view, rendered when asked for."""
    from PIL import Image

    for _, grey, _ in render_pages(pdf_bytes, dpi, {page_no}):
        out = io.BytesIO()
        Image.fromarray(grey).save(out, format="PNG", optimize=True)
        return out.getvalue()
    raise LookupError(f"PDF has no page {page_no}")


#: How much of the page a crop shows above and below the framed line, in
#: points: about three lines of statute either side, enough to read the line
#: among its neighbours.
CROP_MARGIN = 55.0


def render_jpeg(pdf_bytes: bytes, page_no: int, box: tuple[float, float, float, float] | None = None,
                crop: bool = False, dpi: int = 120, quality: int = 78) -> bytes:
    """A page (or a strip of it) as a JPEG, with a red frame burned in around `box`.

    `box` is `(x0, y0, x1, y1)` in PDF user space, origin bottom-left - the
    way `source_lines` stores a line.  The frame is part of the picture, not a
    layer over it, so the file means the same wherever it ends up: opened on
    its own, saved, or sitting in an export beside the cards that name it.  A
    crop is the full width of the page and a few lines either side of the
    frame.
    """
    from PIL import Image, ImageDraw

    for _, grey, scale in render_pages(pdf_bytes, dpi, {page_no}):
        image = Image.fromarray(grey).convert("RGB")
        height_pt = grey.shape[0] / scale
        top = bottom = None
        if box is not None:
            x0, y0, x1, y1 = box
            left, right = min(x0, x1) * scale, max(x0, x1) * scale
            top, bottom = (height_pt - max(y0, y1)) * scale, (height_pt - min(y0, y1)) * scale
            pad = 3
            ImageDraw.Draw(image).rectangle(
                (left - pad, top - pad, right + pad, bottom + pad), outline=(200, 30, 30), width=3)
        if crop and top is not None:
            margin = CROP_MARGIN * scale
            image = image.crop((0, max(0, int(top - margin)),
                                image.width, min(image.height, int(bottom + margin))))
        out = io.BytesIO()
        image.save(out, format="JPEG", quality=quality, optimize=True)
        return out.getvalue()
    raise LookupError(f"PDF has no page {page_no}")


def page_sizes(pdf_bytes: bytes, pages) -> dict[int, tuple[float, float]]:
    """Several pages' `(width, height)` in points, the file opened once.

    For the crops on `/wizualna`: one card per finding, a few dozen on a
    screen, and opening the document for each would be most of the work.
    Pages the file does not have are left out.
    """
    import pypdfium2 as pdfium

    with PDFIUM_LOCK:
        document = pdfium.PdfDocument(pdf_bytes)
        try:
            out = {}
            for page_no in set(pages):
                if 1 <= page_no <= len(document):
                    page = document[page_no - 1]
                    try:
                        out[page_no] = page.get_size()
                    finally:
                        page.close()
            return out
        finally:
            document.close()


def page_size(pdf_bytes: bytes, page_no: int) -> tuple[float, float]:
    """One page's `(width, height)` in points, without rendering it."""
    import pypdfium2 as pdfium

    with PDFIUM_LOCK:
        document = pdfium.PdfDocument(pdf_bytes)
        try:
            if not 1 <= page_no <= len(document):
                raise LookupError(f"PDF has no page {page_no}")
            page = document[page_no - 1]
            try:
                return page.get_size()
            finally:
                page.close()
        finally:
            document.close()
