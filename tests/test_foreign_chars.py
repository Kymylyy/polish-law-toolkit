"""Characters that are not Polish, and are not supposed to be there (B2).

Cheap, and independent of the second reader: 79 of the 106 consolidated texts
hold some, mostly right (a French name, a Greek letter in a formula), and the
ones that are not right are the ones that matter - a font read wrongly writes
`dzia∏alność`, and a layer of Cyrillic in a Latin word cannot be searched.
"""

from __future__ import annotations

from polish_law_toolkit.verify import CHECK_LABELS
from polish_law_toolkit.verify.content import _check_foreign_chars


def row(text, uid=1, page=3):
    return {"id": uid, "citation": f"art. {uid}", "heading": None, "intro_text": None,
            "text": text, "outro_text": None, "page_from": page, "unit_type": "article"}


def test_a_polish_text_passes_with_nothing_to_say():
    check = _check_foreign_chars([row("Podatnicy są obowiązani prowadzić księgi przychodów.")])
    assert check.passed and check.items == []


def test_a_symbol_standing_where_a_letter_belongs_is_reported_with_its_word():
    check = _check_foreign_chars([row("w zakresie dzia∏alności gospodarczej")])
    assert not check.passed
    assert any("dzia∏alności" in item and "s. 3" in item for item in check.items)


def test_a_word_mixing_cyrillic_and_latin_letters_is_reported():
    check = _check_foreign_chars([row("zasady cъбиpaтeлното prawa")])
    assert not check.passed
    assert any("cyrylicy" in item for item in check.items)


def test_a_foreign_proper_name_is_counted_but_does_not_fail_the_check():
    check = _check_foreign_chars([row("Konwencja podpisana w Genewie przez François Müllera i Dvořáka")])
    assert check.passed and "obcych liter" in check.detail


def test_a_greek_letter_standing_alone_in_a_formula_is_not_a_stray_symbol():
    assert _check_foreign_chars([row("współczynnik α oraz β wynosi 0,5")]).passed


def test_an_invisible_soft_hyphen_left_in_the_text_is_reported_with_its_count():
    check = _check_foreign_chars([row("księ\u00adgi"), row("rozcho\u00addów", uid=2)])
    assert not check.passed and any("miękki łącznik" in item for item in check.items)


def test_the_check_has_a_caption_of_its_own():
    assert CHECK_LABELS["foreign_chars"] == "Znaki spoza polskiego alfabetu"
