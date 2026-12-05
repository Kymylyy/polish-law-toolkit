"""A scan is checked against the act's current text (pdf/reference.py)."""

from __future__ import annotations

from polish_law_toolkit.pdf import reference
from polish_law_toolkit.pdf.rescan import Word

CURRENT = ("<html><body><p>Sąd rozpoznaje sprawy cywilne. Jeżeli wierzyciel wniósł skargę, "
           "sąd oddali skargę.</p><p>Powództwo o zapłatę należności wytoczyć można przed sąd.</p>"
           "</body></html>")


def line_of(*texts, key=(1, 1, 1), top=0, confidence=90.0):
    return [Word(t, 100 + 100 * n, top, 180 + 100 * n, top + 30, confidence, key)
            for n, t in enumerate(texts)]


def texts(pages):
    return [w.text for w in pages[1]]


def test_a_misread_word_between_two_words_the_current_text_has_together_is_put_right_and_said_so():
    pages = {1: line_of("Powództwo", "o", "zapłatę", "należnoścł", "wytoczyć", "można")}
    changes = reference.correct_from_reference(pages, lambda: CURRENT)
    assert "należności" in texts(pages)
    assert changes == ["s. 1: należnoścł -> należności (wg tekstu bieżącego)"]


def test_a_passage_the_current_text_has_rewritten_is_left_as_the_scan_reads_it():
    pages = {1: line_of("Sąd", "rozpoznaje", "wszystkie", "cywilne")}
    assert reference.correct_from_reference(pages, lambda: CURRENT) == []
    assert "wszystkie" in texts(pages)


def test_a_real_word_that_differs_from_the_current_one_is_the_old_wording_not_a_misreading():
    pages = {1: line_of("Jeżeli", "wierzyciel", "wniosła", "skargę")}     # `wniosła` is a word of the text
    current = CURRENT + "<p>Wierzyciel wniosła skargę.</p>"
    assert reference.correct_from_reference(pages, lambda: current) == []


def test_without_a_current_text_nothing_is_changed():
    pages = {1: line_of("Powództwo", "o", "zapłatę", "należnoścł", "wytoczyć", "można")}
    assert reference.correct_from_reference(pages, lambda: None) == []
    assert "należnoścł" in texts(pages)


def test_the_halves_of_a_hyphenated_word_are_not_matched_against_the_text():
    pages = {1: line_of("o", "zapłatę", "należ-", key=(1, 1, 1))
             + line_of("noścl", "wytoczyć", "można", key=(1, 1, 2), top=60)}
    assert reference.correct_from_reference(pages, lambda: CURRENT) == []
