"""Layer 1 of the visual check: ink that nothing the parser kept accounts for."""

from __future__ import annotations

import pytest

from conftest import FIXTURES
from polish_law_toolkit.pdf import extract_document
from polish_law_toolkit.visual import MAX_UNREAD_INK
from polish_law_toolkit.visual.ink import unread_ink
from polish_law_toolkit.visual.render import render_pages
from polish_law_toolkit.visual.run import analyse

EXCERPTS = ["cit", "vat", "kpc", "gloge"]


def read(name):
    pdf = (FIXTURES / f"{name}_excerpt.pdf").read_bytes()
    return pdf, extract_document(pdf)


@pytest.mark.parametrize("name", EXCERPTS)
def test_a_page_fully_read_leaves_no_unread_ink(name):
    pdf, doc = read(name)
    report = analyse(pdf, doc)
    assert [p.page for p in report.pages] == list(range(1, doc.page_count + 1))
    for page in report.pages:
        assert page.blobs == [], (name, page.page)
        assert page.ink_ratio <= MAX_UNREAD_INK


def test_a_dropped_line_leaves_a_blob_where_it_stood():
    pdf, doc = read("cit")
    on_page = [ln for ln in doc.lines if ln.page == 3 and ln.kind == "body"]
    dropped = on_page[5]
    kept = [ln for ln in doc.lines if ln.page == 3 and ln is not dropped]
    (_, grey, scale), = render_pages(pdf, pages={3})

    ratio, blobs = unread_ink(grey, scale, 3, doc, kept)

    assert ratio > MAX_UNREAD_INK
    page_height = doc.page_sizes[3][1]
    top, bottom = page_height - dropped.bbox_y1, page_height - dropped.bbox_y0
    assert any(b.top <= bottom and b.bottom >= top for b in blobs)
    assert all(b.top >= top - 3 and b.bottom <= bottom + 3 for b in blobs), \
        "nothing else on the page should light up"


@pytest.mark.parametrize("kind", ["header", "footer", "footnote", "margin"])
def test_page_furniture_is_not_reported_as_unread_ink(kind):
    """The running head, the page number, notes: lines the parser kept under
    another `kind` are still *read*, and must not come back as a finding."""
    pdf, doc = read("cit")
    pages = {ln.page for ln in doc.lines if ln.kind == kind}
    if not pages:
        pytest.skip(f"the excerpt has no {kind} line")
    for number, grey, scale in render_pages(pdf, pages=pages):
        ratio, blobs = unread_ink(grey, scale, number, doc)
        assert blobs == []


def test_a_line_kept_under_no_kind_at_all_still_counts_as_read():
    pdf, doc = read("vat")
    every_line_a_header = [ln for ln in doc.lines if ln.page == 2]
    for ln in every_line_a_header:
        ln.kind = "header"
    (_, grey, scale), = render_pages(pdf, pages={2})
    assert unread_ink(grey, scale, 2, doc)[1] == []


# ------------------------------------------------- against the stored lines

def test_a_line_the_import_did_not_store_leaves_a_hole_even_though_the_reader_read_it():
    """The reader's own copy of the line used to paint it over."""
    from helpers.visual import stored_from_doc

    pdf, doc = read("cit")
    stored = stored_from_doc(doc, page=3, drop=(5,))
    page = analyse(pdf, doc, pages={3}, ocr="nie", stored=stored).pages[0]
    assert page.blobs and page.ink_ratio > MAX_UNREAD_INK
    whole = analyse(pdf, doc, pages={3}, ocr="nie",
                    stored=stored_from_doc(doc, page=3)).pages[0]
    assert whole.blobs == []


def test_a_text_stored_without_line_boxes_is_read_the_old_way():
    from helpers.visual import stored_from_doc

    pdf, doc = read("cit")
    stored = stored_from_doc(doc, page=3)
    for line in stored.lines_by_page[3]:
        line.bbox = None
    page = analyse(pdf, doc, pages={3}, ocr="nie", stored=stored).pages[0]
    assert page.blobs == [] and page.findings == []


def test_a_page_with_no_stored_line_in_a_text_that_has_lines_elsewhere_is_all_unread():
    from helpers.visual import stored_from_doc

    pdf, doc = read("cit")
    stored = stored_from_doc(doc, page=4)           # page 3 has nothing stored
    page = analyse(pdf, doc, pages={3}, ocr="nie", stored=stored).pages[0]
    assert page.ink_ratio > MAX_UNREAD_INK


# ------------------------------------------------------ the rule under the head

def _blank_page(width_pt=595, height_pt=842, scale=100 / 72):
    import numpy as np
    return np.full((int(height_pt * scale), int(width_pt * scale)), 255, dtype=np.uint8), scale


def _ink(grey, scale, x0, top, x1, bottom):
    grey[int(top * scale):int(bottom * scale), int(x0 * scale):int(x1 * scale)] = 0


def _empty_document():
    from polish_law_toolkit.pdf.model import PdfDocument
    return PdfDocument(page_count=1, body_size=10.0)


def test_a_thin_wide_bar_in_the_head_band_of_a_page_is_not_reported_as_unread_ink():
    """The line under "(c)Kancelaria Sejmu": on 1,093 pages of the library it
    was all the ink there was to find, and 98.5% of the alarms past the share."""
    grey, scale = _blank_page()
    _ink(grey, scale, 120, 60, 450, 62)          # 2 pt high, 330 pt wide
    _ink(grey, scale, 120, 400, 300, 412)        # a real line of text no one read

    ratio, blobs = unread_ink(grey, scale, 1, _empty_document())

    assert len(blobs) == 1 and blobs[0].top > 300, "only the line lower down is left"
    assert 0 < ratio < 1


def test_a_page_with_nothing_but_the_head_rule_has_no_unread_ink_at_all():
    grey, scale = _blank_page()
    _ink(grey, scale, 120, 60, 450, 62)

    ratio, blobs = unread_ink(grey, scale, 1, _empty_document())

    assert blobs == [] and ratio == 0.0


def test_a_dark_patch_the_shape_of_a_formula_in_the_head_band_is_still_reported():
    """A formula drawn as a picture is taller than a rule, even where it is wide."""
    grey, scale = _blank_page()
    _ink(grey, scale, 120, 60, 450, 62)
    _ink(grey, scale, 200, 62, 360, 80)          # numerator hanging from the bar

    ratio, blobs = unread_ink(grey, scale, 1, _empty_document())

    assert blobs and ratio > MAX_UNREAD_INK


def test_a_bar_of_the_same_shape_outside_the_head_band_is_still_reported():
    """The fraction bar of a formula in the body of the page is what the layer is for."""
    grey, scale = _blank_page()
    _ink(grey, scale, 120, 300, 450, 302)

    ratio, blobs = unread_ink(grey, scale, 1, _empty_document())

    assert len(blobs) == 1 and ratio == 1.0


def test_a_short_bar_in_the_head_band_is_still_reported():
    grey, scale = _blank_page()
    _ink(grey, scale, 120, 60, 170, 62)          # 50 pt: a dash, not a rule

    assert len(unread_ink(grey, scale, 1, _empty_document())[1]) == 1
