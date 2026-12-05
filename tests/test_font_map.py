"""A file set in a Mac-encoded Polish font is read with its letters put right (K15.2, D-10)."""

from __future__ import annotations

from types import SimpleNamespace

from polish_law_toolkit.diffing import EXPLAINED_BY_DEFAULT, EXPLAINED_GROUPS, WHY, group_of
from polish_law_toolkit.pdf import fontmap
from polish_law_toolkit.pdf.extract import _repair_font_encoding

GARBLED = "w∏oskà cz´Êç je˝eli zpóêniejsza ustaliç paƒstwa"


def raw(*lines):
    return [(SimpleNamespace(text=t, page=p, parser_notes=[]), 600.0, 800.0) for p, t in lines]


def test_the_known_words_come_out_right():
    assert fontmap.repair(GARBLED) == "włoską część jeżeli zpóźniejsza ustalić państwa"


def test_a_file_is_taken_for_this_font_only_when_the_stray_letters_are_many_and_the_real_one_absent():
    assert fontmap.looks_mis_encoded([GARBLED * 40])
    assert not fontmap.looks_mis_encoded(["Zwykły polski tekst z literą ł i ą. " * 40])
    assert not fontmap.looks_mis_encoded(["à ´ ∏ " * 5])          # too few to be the font


def test_the_ambiguous_capital_is_left_alone():
    assert "Ñ" not in fontmap.MAC_POLISH
    assert fontmap.repair("ROZPORZÑDZENIE") == "ROZPORZÑDZENIE"


def test_lines_are_repaired_and_the_change_is_said_once_per_page_with_the_reason():
    lines = raw(*[(1 + i // 100, GARBLED) for i in range(200)])
    _repair_font_encoding(lines)
    assert all("∏" not in line.text for line, _, _ in lines)
    notes = [n for line, _, _ in lines for n in line.parser_notes]
    assert len(notes) == 2 and notes[0][0] == "font_remapped"
    assert "„∏” → „ł”" in notes[0][1] and "sprawdź w PDF-ie" in notes[0][1]


def test_an_ordinary_file_is_not_touched():
    lines = raw((1, "Art. 1. Ustawa określa zasady."), (1, "§ 2. Ułamek ½ ł"))
    before = [line.text for line, _, _ in lines]
    _repair_font_encoding(lines)
    assert [line.text for line, _, _ in lines] == before and not lines[0][0].parser_notes


def test_the_repair_is_an_explained_difference_in_a_category_of_its_own():
    assert "font_remapped" in EXPLAINED_BY_DEFAULT and "font_remapped" in WHY
    _, group, heading = group_of("font_remapped")
    assert group == "kodowanie" and group in EXPLAINED_GROUPS and "czcionki" in heading
