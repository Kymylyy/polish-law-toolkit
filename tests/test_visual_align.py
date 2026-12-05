"""OCR set against the lines the import stored, one line at a time.

Everything here is geometry and strings: stored lines with boxes, and OCR words
standing on them (`helpers.visual`), so each rule can be pinned with the one
word that makes it fire.  What these tests are really about is the difference
from the page-wide bag in `compare` - the cases where a bag says "fine" and the
line does not.
"""

from __future__ import annotations

import pytest

from helpers.visual import (PAGE_HEIGHT, page_of, stored_line, whole_page,
                            words_on)
from polish_law_toolkit.visual import MAX_FINDINGS_PER_PAGE
from polish_law_toolkit.visual.align import PWord, assign, judge_page, undo_column_shift


def judge(lines, words, **kw):
    return judge_page(words, lines, PAGE_HEIGHT, **kw)


def real(judgement):
    """The findings that are about the text: not what the program explained as OCR's own misreading."""
    return [f for f in judgement.findings if f["level"] != "wyjasnione"]


def kinds(judgement, level=None):
    return [(f["kind"], f["level"]) for f in judgement.findings
            if level is None or f["level"] == level]


FIRST = "Podatnik może odliczyć podatek naliczony"
SECOND = "Przepis nie stosuje się do spółek"
THIRD = "Kwota wynosi 100 zł rocznie"


# ------------------------------------------------------------- placing words

def test_a_word_is_given_to_the_line_it_sits_on():
    lines = page_of(FIRST, SECOND)
    words = words_on(lines[0]) + words_on(lines[1])
    owners = assign(words, [ln.box(PAGE_HEIGHT) for ln in lines])
    assert owners == [0] * 5 + [1] * 6


def test_two_columns_need_no_handling_of_their_own():
    left = stored_line(0, "Pierwsza kolumna ma swój tekst", 100, x0=72)
    right = stored_line(1, "Druga kolumna ma inny tekst", 100, x0=330)
    words = words_on(left) + words_on(right)
    assert assign(words, [ln.box(PAGE_HEIGHT) for ln in (left, right)]) == \
        [0] * 5 + [1] * 5


def test_a_word_between_two_lines_goes_to_the_nearer_one():
    lines = page_of("Pierwszy wiersz", "Drugi wiersz", pitch=11)
    word = PWord("wiersz", 95, 80, 109, 120, 111)           # centre 110, line 1 is 100-110
    assert assign([word], [ln.box(PAGE_HEIGHT) for ln in lines]) == [0]


def test_a_word_far_from_every_line_belongs_to_none():
    lines = page_of(FIRST)
    word = PWord("obce", 95, 400, 400, 430, 410)
    assert assign([word], [ln.box(PAGE_HEIGHT) for ln in lines]) == [None]


# -------------------------------------------------------------- words

def test_a_page_the_ocr_agrees_with_has_no_findings():
    lines = page_of(FIRST, SECOND, THIRD)
    assert judge(lines, whole_page(lines)).findings == []


def test_a_single_dropped_word_is_found_although_the_page_has_it_elsewhere():
    """The page-wide bag cannot see this: another line says `nie`."""
    lines = [stored_line(0, FIRST, 100, shown="Podatnik nie może odliczyć podatek naliczony"),
             stored_line(1, SECOND, 114), stored_line(2, THIRD, 128)]
    words = (words_on(lines[0], "Podatnik nie może odliczyć podatek naliczony")
             + words_on(lines[1]) + words_on(lines[2]))
    found = judge(lines, words).findings
    assert [(f["kind"], f["level"], f["words"]) for f in found] == \
        [("word_missing", "mocne", ["nie"])]
    assert found[0]["ordinal"] == 0 and found[0]["unit_id"] == 1
    assert found[0]["ocr"] == "nie" and found[0]["stored"] == FIRST
    x0, top, x1, bottom = found[0]["box"]
    assert 100 <= top and bottom <= 110


def test_the_same_word_read_unsurely_is_only_a_hint():
    lines = [stored_line(0, FIRST, 100, shown="Podatnik nie może odliczyć podatek naliczony")]
    words = words_on(lines[0], "Podatnik nie może odliczyć podatek naliczony")
    words[1].confidence = 70
    assert kinds(judge(lines, words)) == [("word_missing", "wskazowka")]


def test_a_word_read_below_the_floor_is_not_reported_at_all():
    lines = [stored_line(0, FIRST, 100, shown="Podatnik nie może odliczyć podatek naliczony")]
    words = words_on(lines[0], "Podatnik nie może odliczyć podatek naliczony")
    words[1].confidence = 40
    assert judge(lines, words).findings == []


def test_a_misreading_of_a_long_word_is_not_a_finding():
    lines = page_of(FIRST)
    words = words_on(lines[0], "Podatnik może odliczyć podatek naliczonv")
    assert judge(lines, words).findings == []


def test_a_word_that_drifted_from_the_next_line_is_not_reported_as_missing():
    """OCR put `spółek` on the line above; the line below cannot account for it."""
    lines = [stored_line(0, "Przepis nie stosuje się", 100),
             stored_line(1, "do spółek", 114)]
    words = (words_on(lines[0], "Przepis nie stosuje się")
             + [PWord("spółek", 95, 160, 101, 190, 109)]
             + words_on(lines[1], "do"))
    assert judge(lines, words).findings == []


def test_a_line_read_too_badly_to_trust_reports_none_of_its_words():
    lines = page_of("Podatnik może odliczyć podatek naliczony")
    words = words_on(lines[0], "Xxxxx yyyyy zzzzz www podatek")
    assert [k for k, _ in kinds(judge(lines, words))
            if k == "word_missing"] == []


def test_a_hyphenated_word_split_alike_on_both_sides_matches():
    lines = page_of("Zgodnie z rozporzą-", "dzeniem ministra finansów")
    assert judge(lines, whole_page(lines)).findings == []


def test_words_inside_a_formula_are_not_compared():
    lines = page_of(FIRST)
    words = words_on(lines[0], "Podatnik xyz może odliczyć podatek naliczony")
    words[1].ignore = True
    assert judge(lines, words).findings == []


# ----------------------------------------------------------------- numbers

def test_a_number_that_differs_from_the_stored_one_is_found():
    lines = [stored_line(0, THIRD, 100, shown="Kwota wynosi 1000 zł rocznie")]
    words = words_on(lines[0], "Kwota wynosi 1000 zł rocznie")
    found = judge(lines, words).findings
    assert [(f["kind"], f["level"], f["words"]) for f in found] == \
        [("number_differs", "wskazowka", ["1000"])]   # K18.2: OCR alone is a hint
    assert found[0]["stored"].startswith("100 ")


def test_a_number_the_stored_line_lacks_altogether_is_missing_not_different():
    lines = [stored_line(0, "Kwota wynosi zł rocznie", 100, shown="Kwota wynosi 250 zł rocznie")]
    words = words_on(lines[0], "Kwota wynosi 250 zł rocznie")
    assert kinds(judge(lines, words)) == [("number_missing", "wskazowka")]   # K18.2


def test_a_one_digit_number_is_only_ever_a_hint():
    lines = [stored_line(0, "Art. 5", 100, shown="Art. 5 7")]
    words = words_on(lines[0], "Art. 5 7")
    assert kinds(judge(lines, words)) == [("number_missing", "wskazowka")]


def test_a_number_the_page_has_elsewhere_is_the_neighbours_not_a_finding():
    lines = page_of("Kwota wynosi 100 zł", "oraz 250 zł rocznie")
    words = words_on(lines[0], "Kwota wynosi 100 zł") + [
        PWord("250", 95, 120, 101, 140, 109)] + words_on(lines[1], "oraz zł rocznie")
    assert judge(lines, words).findings == []


def test_a_superscript_read_as_a_digit_matches_the_stored_one():
    lines = [stored_line(0, "art. 23[1] ustawy", 100, shown="art. 230 ustawy")]
    words = words_on(lines[0], "art. 230 ustawy")
    assert judge(lines, words).findings == []


def test_a_footnote_call_is_not_a_number_the_text_lacks():
    lines = [stored_line(0, "Tekst przepisu", 100, shown="Tekst przepisu 23)")]
    words = words_on(lines[0], "Tekst przepisu 23)")
    assert judge(lines, words).findings == []


def test_the_halves_of_a_spaced_amount_read_apart_match_the_whole():
    lines = [stored_line(0, "kwota 1 250,00 zł", 100)]
    words = words_on(lines[0], "kwota 1 250,00 zł")
    assert judge(lines, words).findings == []


# ------------------------------------------------------------------- roles

def test_an_orphan_line_the_page_shows_is_text_the_import_lost():
    lines = [stored_line(0, FIRST, 100), stored_line(1, SECOND, 114, role="orphan", unit_id=None)]
    found = judge(lines, whole_page(lines)).findings
    assert [(f["kind"], f["level"]) for f in found] == [("unrecorded_text", "mocne")]
    assert found[0]["ordinal"] == 1


def test_an_orphan_line_the_ocr_did_not_confirm_says_nothing():
    lines = [stored_line(0, FIRST, 100), stored_line(1, SECOND, 114, role="orphan", unit_id=None)]
    words = words_on(lines[0]) + [PWord("zzz", 95, 72, 115, 90, 123)]
    assert "unrecorded_text" not in [k for k, _ in kinds(judge(lines, words))]


def test_a_running_head_in_the_middle_of_the_page_is_body_text_filed_as_furniture():
    lines = [stored_line(0, FIRST, 400, role="running_head", unit_id=None)]
    assert kinds(judge(lines, whole_page(lines))) == [("unrecorded_text", "wskazowka")]


@pytest.mark.parametrize("top", [30, 770])
def test_a_running_head_at_the_edge_of_the_page_is_what_it_says(top):
    lines = [stored_line(0, "Dziennik Ustaw Poz. 86", top, role="running_head", unit_id=None)]
    assert judge(lines, whole_page(lines)).findings == []


def test_a_line_a_person_skipped_is_information_not_a_defect():
    lines = [stored_line(0, FIRST, 100, role="skipped", unit_id=None)]
    assert kinds(judge(lines, whole_page(lines))) == [("skipped_text", "informacja")]


def test_a_disagreement_on_a_corrected_line_is_already_decided():
    lines = [stored_line(0, FIRST, 100, corrected=True,
                         shown="Podatnik nie może odliczyć podatek naliczony")]
    words = words_on(lines[0], "Podatnik nie może odliczyć podatek naliczony")
    assert kinds(judge(lines, words)) == [("word_missing", "poprawione")]


# ------------------------------------------------------- lines and outsiders

def test_a_stored_line_with_no_ink_in_its_box_is_text_the_page_does_not_show():
    lines = page_of(FIRST, SECOND, THIRD)
    words = words_on(lines[0]) + words_on(lines[2])
    found = judge(lines, words, ink_share=lambda box: 0.0).findings
    assert [(f["kind"], f["level"], f["ordinal"]) for f in found] == \
        [("uncovered_line", "mocne", 1)]


def test_a_stored_line_with_ink_that_ocr_did_not_read_is_a_hint():
    lines = page_of(FIRST, SECOND, THIRD)
    words = words_on(lines[0]) + words_on(lines[2])
    found = judge(lines, words, ink_share=lambda box: 0.2).findings
    assert [(f["kind"], f["level"]) for f in found] == [("uncovered_line", "wskazowka")]


def test_a_short_line_ocr_missed_is_not_worth_reporting():
    lines = page_of(FIRST, "Art. 5.", THIRD)
    words = words_on(lines[0]) + words_on(lines[2])
    assert judge(lines, words, ink_share=lambda box: 0.0).findings == []


def test_a_line_nobody_read_on_a_page_nobody_read_says_nothing_of_the_line():
    lines = page_of(FIRST, SECOND)
    assert judge(lines, [], ink_share=lambda box: 0.0).findings == []


def test_confident_words_on_no_line_that_lie_on_unread_ink_are_strong():
    lines = page_of(FIRST)
    stray = [PWord("Pieczęć", 96, 300, 400, 350, 410, (2, 1, 1)),
             PWord("urzędowa", 96, 355, 400, 410, 410, (2, 1, 1))]
    found = judge(lines, words_on(lines[0]) + stray,
                  blobs=[(290, 395, 420, 415)]).findings
    assert [(f["kind"], f["level"]) for f in found] == [("outside_lines", "mocne")]
    assert found[0]["ocr"] == "Pieczęć urzędowa"


def test_the_same_words_with_no_ink_unaccounted_for_are_a_hint():
    lines = page_of(FIRST)
    stray = [PWord("Pieczęć", 96, 300, 400, 350, 410, (2, 1, 1)),
             PWord("urzędowa", 96, 355, 400, 410, 410, (2, 1, 1))]
    assert kinds(judge(lines, words_on(lines[0]) + stray)) == \
        [("outside_lines", "wskazowka")]


def test_a_lone_word_on_no_line_is_a_speck_not_a_finding():
    lines = page_of(FIRST)
    stray = [PWord("X", 96, 300, 400, 310, 410, (2, 1, 1))]
    assert judge(lines, words_on(lines[0]) + stray).findings == []


def test_words_inside_a_drawn_shape_are_not_outside_the_lines():
    lines = page_of(FIRST)
    stray = [PWord("Rysunek", 96, 300, 400, 350, 410, (2, 1, 1)),
             PWord("poglądowy", 96, 355, 400, 410, 410, (2, 1, 1))]
    assert judge(lines, words_on(lines[0]) + stray,
                 graphic_boxes=[(280, 380, 450, 430)]).findings == []


def test_a_page_with_no_stored_line_that_shows_text_was_lost_entirely():
    words = [PWord(f"słowo{i}", 96, 72 + 40 * (i % 8), 100 + 12 * (i // 8),
                   100 + 40 * (i % 8), 110 + 12 * (i // 8), (1, 1, i // 8))
             for i in range(24)]
    found = judge([], words, graphic_boxes=[(0, 0, 600, 800)]).findings
    assert [(f["kind"], f["level"]) for f in found] == [("outside_lines", "mocne")]
    assert "bez żadnego zapisanego wiersza" in found[0]["stored"]


def test_a_blank_page_with_no_stored_line_says_nothing():
    assert judge([], []).findings == []


# ------------------------------------------------------------------ the page

def test_words_that_do_not_sit_on_the_stored_lines_make_the_page_unaligned():
    lines = page_of(*[f"Wiersz numer {i} ma kilka słów tutaj" for i in range(10)])
    shifted = [PWord(w.text, w.confidence, w.x0 + 300, w.top, w.x1 + 300, w.bottom, w.line)
               for w in whole_page(lines)]
    judgement = judge(lines, shifted)
    assert judgement.method == "strona"
    assert [f["kind"] for f in judgement.findings] == ["page_unaligned"]


def test_a_few_stray_words_do_not_make_a_short_page_unaligned():
    lines = page_of(FIRST)
    stray = [PWord("podpis", 96, 400, 600, 440, 610)]
    assert judge(lines, words_on(lines[0]) + stray).method == "wiersze"


def test_at_most_forty_findings_are_kept_and_the_rest_are_counted():
    lines = [stored_line(i, "Pierwszy drugi trzeci", 20 + i * 12,
                         shown="Pierwszy nie drugi trzeci") for i in range(60)]
    words = [w for ln in lines for w in words_on(ln, "Pierwszy nie drugi trzeci")]
    found = judge(lines, words).findings
    assert len(found) == MAX_FINDINGS_PER_PAGE + 1
    assert found[-1]["kind"] == "truncated" and found[-1]["obcieto"] == 60 - MAX_FINDINGS_PER_PAGE


def test_the_worst_findings_survive_the_cut():
    lines = [stored_line(i, "Pierwszy drugi trzeci", 20 + i * 12,
                         shown="Pierwszy nie drugi trzeci") for i in range(60)]
    words = [w for ln in lines for w in words_on(ln, "Pierwszy nie drugi trzeci")]
    for w in words[1::4][:30]:
        w.confidence = 70
    levels = [f["level"] for f in judge(lines, words).findings if f["kind"] != "truncated"]
    assert levels == sorted(levels, key=["mocne", "wskazowka"].index)


# ------------------------------------------------------------ two-column pages

def test_the_right_column_is_put_back_where_the_page_has_it():
    left = [(72, 100, 340, 110), (72, 300, 340, 310)]
    right = [(72, 100, 340, 110), (72, 300, 340, 310)]
    placed = undo_column_shift(left + right, 270.0)
    assert placed[:2] == left
    assert placed[2:] == [(342, 100, 610, 110), (342, 300, 610, 310)]


def test_a_page_with_no_shift_is_left_as_it_is():
    boxes = [(72, 100, 340, 110), (72, 114, 340, 124)]
    assert undo_column_shift(boxes, 0.0) == boxes


def test_a_shifted_page_whose_columns_cannot_be_told_apart_is_not_guessed_at():
    assert undo_column_shift([(72, 100, 340, 110), (72, 300, 340, 310)], 270.0) is None
    assert undo_column_shift([(72, 100, 340, 110), None], 270.0) is None


def test_the_words_of_a_two_column_page_find_their_lines_once_it_is_put_back():
    left = [stored_line(0, "Lewa kolumna ma tekst", 100), stored_line(1, "Lewa kolumna ma więcej", 300)]
    # The right column as the database stores it: shifted into the left frame.
    right = [stored_line(2, "Prawa kolumna ma tekst", 100),
             stored_line(3, "Prawa kolumna ma więcej", 300)]
    lines = left + right
    boxes = undo_column_shift([ln.box(PAGE_HEIGHT) for ln in lines], 270.0)
    words = (words_on(left[0]) + words_on(left[1])
             + [PWord(w.text, 95, w.x0 + 270, w.top, w.x1 + 270, w.bottom, w.line)
                for ln in right for w in words_on(ln)])
    assert judge(lines, words, boxes=boxes).findings == []
    # Left where the database has them, the right column's words are on no line.
    assert assign(words, [ln.box(PAGE_HEIGHT) for ln in lines])[-8:] == [None] * 8


def test_an_article_number_with_a_letter_misread_as_a_word_is_not_a_missing_word():
    """`1a.` read as `la.`: the letter-only keys keep the `a`, OCR says `la`."""
    lines = [stored_line(0, "1a. Podatnik ma zarząd na terytorium", 100)]
    words = words_on(lines[0], "la. Podatnik ma zarząd na terytorium")
    assert real(judge(lines, words)) == []


def test_a_long_digit_and_letter_token_misread_the_same_way_is_excused_too():
    lines = [stored_line(0, "art. 11a ust. 1 pkt 5", 100)]
    words = words_on(lines[0], "art. la ust. 1 pkt 5")
    assert real(judge(lines, words)) == []


@pytest.mark.parametrize("stored, seen", [
    ("ust. 1c, są zwolnieni", "ust. le, są zwolnieni"),
    ("zgodnie z art. 16g ust. 1", "zgodnie z art. l6g ust. 1"),
    ("5e. W przypadku samochodu", "Se. W przypadku samochodu"),
])
def test_a_digit_and_letter_token_misread_in_the_usual_ways_is_not_a_missing_word(stored, seen):
    lines = [stored_line(0, stored, 100)]
    assert real(judge(lines, words_on(lines[0], seen))) == []


@pytest.mark.parametrize("stored, seen", [
    ("Art. 24l. (uchylony)", "Art. 241. (uchylony)"),
    ("g) dochodów z nieruchomości", "9) dochodów z nieruchomości"),
])
def test_a_number_that_is_a_stored_token_with_look_alike_characters_is_not_different(stored, seen):
    lines = [stored_line(0, stored, 100)]
    assert real(judge(lines, words_on(lines[0], seen))) == []


def test_two_stored_words_read_without_the_gap_are_not_a_missing_word():
    lines = [stored_line(0, "obrotowego, a w razie jego braku", 100)]
    assert real(judge(lines, words_on(lines[0], "obrotowego, aw razie jego braku"))) == []


def test_a_numbered_ustep_read_with_a_polish_letter_for_the_digit_is_not_a_missing_word():
    lines = [stored_line(0, "o których mowa w ust. 2e, rozumie się", 100)]
    assert real(judge(lines, words_on(lines[0], "o których mowa w ust. że, rozumie się"))) == []


def test_a_non_ascii_letter_read_as_another_is_counted_per_page():
    lines = [stored_line(0, "Ûrodło prawa jest Ûstawą", 100)]
    found = judge(lines, words_on(lines[0], "órodło prawa jest óstawą"))
    assert found.findings == []
    # Words are folded to lower case, so the letters are too.
    assert found.chars["swapped"] == {"û": {"ó": 2}}
    assert found.chars["seen"]["û"] == 2 and found.chars["seen"]["ł"] == 1


# ------------------------------------------------- explained on the OCR's word (K18.1)

def test_a_digit_misread_as_a_letter_is_kept_as_explained_on_the_ocr_alone_not_dropped():
    lines = [stored_line(0, "1a. Podatnik ma zarząd na terytorium", 100)]
    found = judge(lines, words_on(lines[0], "la. Podatnik ma zarząd na terytorium"))
    (explained,) = found.findings
    assert (explained["kind"], explained["level"], explained["why"]) ==         ("ocr_misread", "wyjasnione", "cyfra_jako_litera")
    assert explained["ocr"] == "la." and explained["box"] is not None


def test_a_number_with_look_alike_characters_is_kept_as_explained_once():
    lines = [stored_line(0, "Art. 24l. (uchylony)", 100)]
    found = judge(lines, words_on(lines[0], "Art. 241. (uchylony)"))
    assert [(f["kind"], f["level"]) for f in found.findings] == [("ocr_misread", "wyjasnione")]


def test_two_words_read_without_the_gap_are_kept_as_explained_with_their_own_reason():
    lines = [stored_line(0, "obrotowego, a w razie jego braku", 100)]
    (explained,) = judge(lines, words_on(lines[0], "obrotowego, aw razie jego braku")).findings
    assert (explained["level"], explained["why"]) == ("wyjasnione", "slowa_razem")


def test_an_explanation_never_puts_a_page_on_the_list_to_look_at():
    from polish_law_toolkit.visual.check import flagged

    lines = [stored_line(0, "1a. Podatnik ma zarząd na terytorium", 100)]
    found = judge(lines, words_on(lines[0], "la. Podatnik ma zarząd na terytorium"))
    page = {"blobs": [], "ink_ratio": 0.0, "ocr_method": "wiersze",
            "findings": found.findings, "numbers_missing": [], "ocr_missing": []}
    assert not flagged(page)


# ------------------------------------------------- the block around a finding

def test_a_finding_keeps_the_whole_ocr_block_with_its_fragment_marked():
    """The word alone ("nie") cannot show whether the OCR or the import is
    wrong; the paragraph the OCR read it in, with the word marked, can."""
    lines = [stored_line(0, FIRST, 100, shown="Podatnik nie może odliczyć podatek naliczony"),
             stored_line(1, SECOND, 114), stored_line(2, THIRD, 128)]
    words = (words_on(lines[0], "Podatnik nie może odliczyć podatek naliczony")
             + words_on(lines[1]) + words_on(lines[2], tesseract_line=(1, 2, 1)))
    found = judge(lines, words).findings[0]
    shown = "Podatnik nie może odliczyć podatek naliczony"
    assert found["ocr_block"] == shown + "\n" + SECOND
    start, end = found["ocr_mark"]
    assert found["ocr_block"][start:end] == "nie"
    x0, top, x1, bottom = found["ocr_block_box"]
    assert top < 110 and bottom > 114          # both lines of the paragraph, not the third


def test_a_block_too_long_to_keep_is_cut_around_the_fragment():
    from polish_law_toolkit.visual.align import OCR_BLOCK_CHARS, attach_blocks

    words = [PWord(f"słowo{i}", 95, 72 + (i % 10) * 40, 100 + (i // 10) * 12,
                   72 + (i % 10) * 40 + 35, 110 + (i // 10) * 12, (1, 1, i // 10))
             for i in range(400)]
    target = words[300]
    finding = {"box": [target.x0, target.top, target.x1, target.bottom], "ocr": "słowo300"}
    attach_blocks([finding], words)
    assert len(finding["ocr_block"]) <= OCR_BLOCK_CHARS + 2
    start, end = finding["ocr_mark"]
    assert finding["ocr_block"][start:end] == "słowo300"
