"""Layer 2's judgement, on strings: what counts as the same word."""

from __future__ import annotations

from polish_law_toolkit.visual.compare import Word, compare_page, stored_numbers, word_keys


def ocr(text, confidence=95.0, ignore=False):
    return [Word(w, confidence, ignore) for w in text.split()]


def test_quotes_dashes_and_brackets_do_not_make_two_words_differ():
    assert word_keys("„Spółka” – (dalej: «podatnik»)") == ["spółka", "dalej", "podatnik"]


def test_a_number_glued_to_its_unit_is_split_so_the_unit_still_matches():
    assert word_keys("2005r 14dni") == ["r", "dni"]


def test_words_match_whatever_order_the_columns_were_read_in():
    stored = ["Art. 5. Podatnik składa deklarację", "w terminie miesiąca."]
    result = compare_page(stored, ocr("w terminie miesiąca. Art. 5. Podatnik składa deklarację"))
    assert result.missing == [] and result.extra == []


def test_a_word_only_the_image_has_is_reported_as_missing_from_the_text():
    result = compare_page(["Podatnik składa deklarację"],
                          ocr("Podatnik składa deklarację niezwłocznie"))
    assert result.missing == ["niezwłocznie"]


def test_a_word_misread_by_a_letter_is_not_reported_either_way():
    result = compare_page(["Podatnik składa deklarację"],
                          ocr("Podatnik składa deklaracja"))
    assert result.missing == [] and result.extra == []


def test_a_word_the_text_has_and_the_image_lacks_is_listed_as_extra():
    result = compare_page(["Podatnik składa deklarację"], ocr("Podatnik składa"))
    assert result.extra == ["deklarację"]


def test_a_word_split_by_a_line_end_hyphen_is_found_whole_in_the_text():
    result = compare_page(["rozporządzenie wchodzi w życie"],
                          ocr("rozporzą- dzenie wchodzi w życie"))
    assert result.missing == []


def test_words_inside_a_formula_are_left_out_of_the_comparison():
    result = compare_page(["Podatek wynosi"], ocr("Podatek wynosi ΣΩ πr") +
                          [Word("xyzzy", 95.0, ignore=True)])
    assert "xyzzy" not in result.missing


def test_a_word_tesseract_is_unsure_of_is_not_reported():
    result = compare_page(["Podatek"], ocr("Podatek") + [Word("qwzx", 30.0)])
    assert result.missing == []


def test_a_missing_amount_is_reported_even_when_word_overlap_is_high():
    """The case the word score cannot see: every word matches, one digit is gone."""
    stored = ["Kwota wolna od podatku wynosi 3 000 zł rocznie"]
    result = compare_page(stored, ocr("Kwota wolna od podatku wynosi 30 000 zł rocznie"))
    assert result.missing == []
    assert result.numbers_missing == ["30"] or "30" in result.numbers_missing


def test_an_amount_printed_with_a_thin_space_matches_the_text_without_one():
    stored = ["podatek 1 250,00 zł"]
    assert compare_page(stored, ocr("podatek 1 250,00 zł")).numbers_missing == []
    assert compare_page(["podatek 1250,00 zł"], ocr("podatek 1 250,00 zł")
                        ).numbers_missing == []


def test_a_date_is_a_number_too():
    stored = ["z dnia 12.03.2021 r."]
    assert compare_page(stored, ocr("z dnia 12.03.2021 r.")).numbers_missing == []
    assert compare_page(stored, ocr("z dnia 12.08.2021 r.")).numbers_missing == ["12.08.2021"]


def test_single_digits_are_list_markers_and_never_reported():
    assert compare_page(["Art. 5."], ocr("Art. 5. 7 9")).numbers_missing == []


def test_stored_numbers_keep_each_group_of_a_spaced_amount():
    assert {"125000", "25000", "250"} <= stored_numbers(["1 250,00 i 250"])


def test_a_footnote_call_ocr_finds_is_not_a_missing_number():
    assert compare_page(["Ustawa wchodzi w życie"],
                        ocr("Ustawa wchodzi w życie 23)")).numbers_missing == []


def test_a_superscripted_article_number_misread_by_a_digit_is_accepted():
    """`Art. 23[1]` is printed `23¹`; Tesseract read it as `230,`."""
    assert compare_page(["Art. 23[1]. W sprawach"],
                        ocr("Art. 230, W sprawach")).numbers_missing == []
    assert compare_page(["Art. 23. W sprawach"],
                        ocr("Art. 230, W sprawach")).numbers_missing == ["230"]


def test_numbers_printed_apart_but_read_as_one_are_the_same_number():
    assert compare_page(["Art. 29. 1. W celu"],
                        ocr("Art. 29.1. W celu")).numbers_missing == []
