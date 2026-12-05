"""The page pictures the OCR view draws its crops from."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from conftest import FIXTURES
from polish_law_toolkit.visual.render import page_size, render_png


def test_page_pictures_asked_for_at_once_all_come_back():
    # A page of findings makes the browser fetch a picture per card together;
    # PDFium is not safe to enter from several threads, and without the lock
    # the overlapping calls failed with "Failed to load page" - the crop showed
    # an empty frame with only the red box.
    pdf = (FIXTURES / "cit_excerpt.pdf").read_bytes()

    def one(i):
        page_size(pdf, 1 + i % 3)
        return render_png(pdf, 1 + i % 3)

    with ThreadPoolExecutor(max_workers=16) as pool:
        pictures = list(pool.map(one, range(48)))

    assert all(p.startswith(b"\x89PNG") for p in pictures)
