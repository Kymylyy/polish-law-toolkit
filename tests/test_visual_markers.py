"""Unit markers read from the image against the units the import opened."""

from __future__ import annotations

import pytest

from helpers.visual import PAGE_HEIGHT, stored_line, words_on
from polish_law_toolkit.visual.align import PWord, judge_page
from polish_law_toolkit.visual.markers import ocr_marker, same_number
from polish_law_toolkit.visual.stored import StoredUnit


def judge(lines, words, units):
    return judge_page(words, lines, PAGE_HEIGHT, units=units)


def unit(uid, unit_type, raw):
    return StoredUnit(uid, unit_type, raw, f"{unit_type} {raw}")


def marker_line(text, unit_id, role="marker", top=100, **kw):
    return stored_line(0, text, top, role=role, unit_id=unit_id, opened=[unit_id], **kw)


def kinds(judgement):
    return [(f["kind"], f["level"]) for f in judgement.findings]


def test_a_different_article_number_on_the_page_is_a_strong_finding():
    line = marker_line("Art. 5. Podatnik może odliczyć", 1, shown="Art. 6. Podatnik może odliczyć")
    words = words_on(line, "Art. 6. Podatnik może odliczyć")
    found = judge([line], words, {1: unit(1, "article", "5")})
    assert ("marker_mismatch", "mocne") in kinds(found)


def test_a_different_type_of_marker_is_only_a_hint():
    line = marker_line("1) dochody z gospodarki leśnej", 1)
    words = words_on(line, "a) dochody z gospodarki leśnej")
    assert kinds(judge([line], words, {1: unit(1, "point", "1")})) == \
        [("marker_mismatch", "wskazowka")]


def test_a_superscript_read_as_a_digit_is_the_same_number():
    line = marker_line("Art. 23[1]. Podatnik może", 1, shown="Art. 231. Podatnik może")
    words = words_on(line, "Art. 231. Podatnik może")
    assert judge([line], words, {1: unit(1, "article", "23[1]")}).findings == []


def test_a_comma_for_the_full_stop_after_art_is_put_right():
    assert ocr_marker(words_on(stored_line(0, "Art, 5. Treść", 100))).raw == "5"


def test_a_quotation_mark_before_an_inserted_marker_is_taken_off():
    assert ocr_marker(words_on(stored_line(0, "„Art. 5a. Treść", 100))).raw == "5a"


@pytest.mark.parametrize("sign", ["8", "S", "$"])
def test_a_section_sign_read_as_another_character_is_not_judged(sign):
    line = marker_line("§ 3. Treść przepisu", 1)
    words = words_on(line, f"{sign} 3. Treść przepisu")
    found = judge([line], words, {1: unit(1, "paragraph", "3")})
    assert not [k for k, _ in kinds(found) if k.startswith("marker_")]
    assert found.chars["markers_unseen"] == 1


def test_a_marker_the_ocr_did_not_see_is_only_counted():
    line = marker_line("Art. 5. Podatnik może odliczyć", 1)
    words = words_on(line, "Podatnik może odliczyć")
    found = judge([line], words, {1: unit(1, "article", "5")})
    assert not [k for k, _ in kinds(found) if k.startswith("marker_")]
    assert found.chars["markers_unseen"] == 1


def test_a_marker_visible_on_the_page_but_absent_from_the_text_layer_was_never_opened():
    stored = stored_line(0, "dochody z gospodarki leśnej", 100, role="text",
                         shown="2) dochody z gospodarki leśnej")
    words = words_on(stored, "2) dochody z gospodarki leśnej")
    assert kinds(judge([stored], words, {})) == [("marker_not_opened", "mocne")]


def test_a_marker_the_text_layer_has_too_is_the_parsers_decision_not_a_finding():
    stored = stored_line(0, "12. kwietnia 2005 r. poz. 3", 100, role="text")
    assert judge([stored], words_on(stored), {}).findings == []


def test_a_number_on_a_deeply_indented_continuation_line_is_not_a_marker():
    marks = [stored_line(i, "Art. 5. Treść przepisu", 100 + i * 14, role="marker",
                         opened=[1]) for i in range(3)]
    deep = stored_line(3, "kwietnia treść", 150, role="text", x0=200,
                       shown="3) kwietnia treść")
    words = [w for ln in marks for w in words_on(ln)] + words_on(deep, "3) kwietnia treść")
    found = judge(marks + [deep], words, {1: unit(1, "article", "5")})
    assert "marker_not_opened" not in [k for k, _ in kinds(found)]


@pytest.mark.parametrize("stored, seen, same", [
    ("5", "5", True), ("5", "6", False), ("1", "l", True), ("23[1]", "231", True),
    ("23[1]", "23", True), ("23[1]", "24", False), ("a", "a", True), ("a", "b", False), ("c", "e", True),
])
def test_two_numbers_are_the_same_unless_they_differ_in_more_than_look_alikes(stored, seen, same):
    assert same_number(stored, seen) is same


def test_a_page_with_no_units_given_skips_the_marker_check():
    line = marker_line("Art. 5. Podatnik", 1, shown="Art. 6. Podatnik")
    found = judge_page(words_on(line, "Art. 6. Podatnik"), [line], PAGE_HEIGHT)
    assert not [k for k, _ in kinds(found) if k.startswith("marker_")]
