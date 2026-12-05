"""The second completeness check: words PDFium read, against the stored text (K1.1, K1.2, K1.5).

`coverage` divides the importer's own characters by the importer's own
characters: a line it set aside as furniture is in neither, so losing it
scores 100%.  This one counts the words a different engine reads on each page
and asks how many the stored text accounts for, apart from the ones the program
can explain, and says which pages fall short.
"""

from __future__ import annotations

import pytest

from polish_law_toolkit.verify.content import _check_coverage_independent
from polish_law_toolkit.verify import CHECK_LABELS
from polish_law_toolkit.verify.independent import independent_reading
from test_independent_reading import GLYPHS, _article, _read_as


def stats_for(monkeypatch, page_text, rows):
    from polish_law_toolkit.verify import independent

    monkeypatch.setattr(independent, "_page_texts", lambda _pdf, _pages: [(1, page_text)])
    stats: dict = {}
    independent.independent_reading(b"", rows, stats=stats)
    return stats


def test_a_page_whose_words_are_all_accounted_for_passes_with_no_items(monkeypatch):
    stats = stats_for(monkeypatch, "Art. 1. " + GLYPHS, [_article(1, 1, GLYPHS)])
    check = _check_coverage_independent(stats)
    assert check.passed and check.items == [] and check.value == 1.0
    assert "100,00%" in check.detail


def test_a_sentence_lost_from_the_text_is_counted_as_missing_on_its_page(monkeypatch):
    lost = " ".join(["Podatnicy są obowiązani prowadzić ewidencję środków trwałych"] * 3)
    stats = stats_for(monkeypatch, "Art. 1. " + GLYPHS + " " + lost, [_article(1, 1, GLYPHS)])
    assert stats["missing"][1] >= 15
    check = _check_coverage_independent(stats)
    assert not check.passed
    assert check.items[0].startswith("strona 1:") and "brakuje" in check.items[0]


def test_words_the_pdf_never_printed_are_counted_as_excess_apart_from_the_missing(monkeypatch):
    extra = " ".join(["dopisane przez program słowa których plik nigdy nie drukował"] * 3)
    stats = stats_for(monkeypatch, "Art. 1. " + GLYPHS, [_article(1, 1, GLYPHS + " " + extra)])
    assert stats["excess"][1] >= 15 and not stats["missing"].get(1)
    check = _check_coverage_independent(stats)
    assert not check.passed and "nadmiar" in check.items[0] or "których plik nie drukuje" in check.items[0]


def test_a_few_stray_words_on_a_page_stay_under_the_floor(monkeypatch):
    stats = stats_for(monkeypatch, "Art. 1. " + GLYPHS + " ewidencję środków", [_article(1, 1, GLYPHS)])
    assert _check_coverage_independent(stats).passed


def test_without_the_file_the_check_is_not_applicable():
    check = _check_coverage_independent(None)
    assert not check.applicable and check.name == "coverage_independent"


def test_the_check_has_a_caption_of_its_own():
    assert CHECK_LABELS["coverage_independent"] == "Kompletność tekstu — drugi odczyt"


def test_a_provision_with_too_many_unaccounted_words_is_named_beside_its_page(monkeypatch):
    """K2.5: the same sum by provision, so the item says which provision, not
    only which page."""
    lost = " ".join(["Podatnicy są obowiązani prowadzić ewidencję środków trwałych"] * 3)
    rows = [_article(1, 1, GLYPHS)]
    stats = stats_for(monkeypatch, "Art. 1. " + GLYPHS + " " + lost, rows)
    items = _check_coverage_independent(stats).items
    assert any(item.startswith("przepis art. 1 (s. 1):") for item in items)
    assert any(item.startswith("strona 1:") for item in items)


def test_a_loss_cancelled_by_a_surplus_on_the_same_page_is_still_caught(monkeypatch):
    """K1.4: the old percentage nets them to nothing; here each is counted on its own."""
    lost = " ".join(["Podatnicy są obowiązani prowadzić ewidencję środków trwałych"] * 3)
    extra = " ".join(["dopisane przez program słowa których plik nigdy nie drukował"] * 3)
    stats = stats_for(monkeypatch, "Art. 1. " + GLYPHS + " " + lost, [_article(1, 1, GLYPHS + " " + extra)])
    assert stats["missing"][1] >= 15 and stats["excess"][1] >= 15
    check = _check_coverage_independent(stats)
    assert not check.passed and len(check.items) >= 1


def test_a_page_with_a_big_loss_is_listed_even_when_the_whole_text_passes(monkeypatch):
    """K1.4: one page short of the floor in a long, otherwise faithful text."""
    lost = " ".join(["Podatnicy są obowiązani prowadzić ewidencję środków trwałych"] * 3)
    page_words = {"missing": {1: 0, 2: 18}, "excess": {}, "pdf_words": {1: 2000, 2: 120},
                  "stored_words": 2100, "unit_missing": {}, "unit_excess": {}, "unit_words": {},
                  "unit_pages": {}, "unit_names": {}, "pdf_lines": []}
    check = _check_coverage_independent(page_words)
    assert not check.passed and check.items[0].startswith("strona 2:")
