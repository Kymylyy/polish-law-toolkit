"""A scan whose own text layer is broken is read again with Tesseract (docs/proces-importu.md)."""

from __future__ import annotations

import pytest

from conftest import FIXTURES
from polish_law_toolkit.pdf import extract_document, rescan
from polish_law_toolkit.pdf.rescan import Word
from polish_law_toolkit.visual import ocr

BROKEN = ("Art. 36. Powództwo o zapłatę należn('Ści za prowadzenie sprawy "
          "wytoczy ć mo ż na przed sąd p()łoże nia w y k o n a n i a umo- w y")
CLEAN = "Art. 36. Powództwo o zapłatę należności za prowadzenie sprawy wytoczyć można przed sąd."


def word(text, x0=0, line=(1, 1, 1), confidence=90.0, top=0):
    return Word(text, x0, top, x0 + 10 * len(text), top + 30, confidence, line)


def row(*texts, line=(1, 1, 1), x0=100, top=0, confidence=90.0):
    out, x = [], x0
    for text in texts:
        out.append(word(text, x, line, confidence, top))
        x += 10 * len(text) + 12
    return out


def texts(words):
    return [w.text for w in words]


# ------------------------------------------------------------- is the layer bad


def test_a_layer_full_of_brackets_and_lone_consonants_is_called_damaged_and_clean_text_is_not():
    assert rescan.damage(BROKEN) > rescan.DAMAGE_THRESHOLD
    assert rescan.damage(CLEAN) < rescan.DAMAGE_THRESHOLD / 4


def test_the_prepositions_polish_writes_alone_are_not_counted_against_a_layer():
    assert rescan.damage("w domu i w ogrodzie a o u z") == 0.0


def test_a_file_with_no_text_at_all_is_a_scan_and_is_read_again():
    assert rescan.layer_is_damaged(["", "  ", ""])
    assert rescan.layer_is_damaged([])


def test_one_table_of_single_letters_does_not_condemn_a_file_with_a_good_layer():
    table = "x y z p q r s t k l m n b c d f g h j"
    assert not rescan.layer_is_damaged([CLEAN, CLEAN, table, CLEAN, CLEAN])


def test_the_pages_that_judge_a_layer_are_spread_over_the_file():
    assert rescan.sample_pages(3) == [0, 1, 2]
    picked = rescan.sample_pages(67)
    assert len(picked) == rescan.SAMPLE_PAGES and picked[0] < 10 and picked[-1] > 55


# ---------------------------------------------------------------- the cleaning


def test_a_quotation_mark_with_no_partner_near_it_is_a_speck_and_one_with_a_partner_is_kept():
    stray = rescan.clean_words(row("chyba", "że", "„stan", "sprawy", "wolna"))
    assert texts(stray) == ["chyba", "że", "stan", "sprawy", "wolna"]
    paired = rescan.clean_words(row("zwany", "„zdolność", "sądowa”", "oraz"))
    assert texts(paired) == ["zwany", "„zdolność", "sądowa”", "oraz"]


def test_a_quotation_pair_on_one_line_is_kept_even_when_tesseract_doubts_the_closing_word():
    pair = row("Dzienniku", "„Monitor", "Polski”", "do", "dnia")
    pair[2] = Word("Polski”", pair[2].x0, 0, pair[2].x1, 30, 0.0, pair[2].line)
    assert "Polski”" in texts(rescan.clean_words(pair))


def test_a_mark_that_stands_alone_on_a_page_edge_is_dropped_and_real_punctuation_is_not():
    cleaned = rescan.clean_words(row("\"", "Art.", "55.", "Prokurator", "—"))
    assert texts(cleaned) == ["Art.", "55.", "Prokurator", "—"]
    inked = rescan.clean_words([*row("Treść", "ustawy"), word(".", 500, confidence=20.0)])
    assert texts(inked) == ["Treść", "ustawy"]


def test_a_guillemet_at_the_end_of_a_wrapped_word_is_the_hyphen_it_was_printed_as():
    cleaned = rescan.clean_words(row("ustanawia", "sąd", "opie«"))
    assert texts(cleaned)[-1] == "opie-"


def test_the_dollar_tesseract_makes_of_the_section_sign_is_put_right_before_a_number_only():
    cleaned = rescan.clean_words(row("Art.", "38.", "$", "1.", "Powództwo", "$2.", "kosztuje", "5$"))
    assert texts(cleaned) == ["Art.", "38.", "§", "1.", "Powództwo", "§2.", "kosztuje", "5$"]


def test_an_article_header_that_lost_its_full_stop_gets_it_back_only_at_the_start_of_a_line():
    start = rescan.clean_words(row("Art", "18.", "§", "1."))
    assert texts(start)[0] == "Art."
    middle = rescan.clean_words(row("jak", "w", "Art", "18"))
    assert texts(middle)[2] == "Art"


# -------------------------------------------------------- numbers and margins


def pages_with(*numbers):
    words = []
    for n, number in enumerate(numbers):
        words += row("Art.", f"{number}.", "Treść", line=(1, 1, n + 1), top=n * 50)
    return {1: words}


def test_an_article_number_between_two_that_agree_on_what_it_must_be_is_put_right():
    pages = pages_with(1005, 1006, 1807, 1008, 1009)
    changes = rescan.repair_article_numbers(pages)
    assert [w.text for w in pages[1] if w.text.endswith(".") and w.text != "Art."] == [
        "1005.", "1006.", "1007.", "1008.", "1009."]
    assert changes == ["s. 1: Art. 1807 -> Art. 1007"]


def test_a_numbering_that_jumps_is_left_as_printed():
    pages = pages_with(124, 125, 1251, 126, 127)       # 125¹ read as 1251
    assert rescan.repair_article_numbers(pages) == []
    pages = pages_with(10, 12, 13, 14)                  # a repealed article
    assert rescan.repair_article_numbers(pages) == []


def test_a_number_far_from_what_the_neighbours_imply_is_not_guessed_at():
    pages = pages_with(10, 11, 4000, 13, 14)
    assert rescan.repair_article_numbers(pages) == []


def test_columns_are_moved_to_one_margin_whatever_the_paper_did_but_their_indents_stay():
    def page(shift):
        words = []
        for n in range(12):
            indent = 40 if n % 4 == 0 else 0
            words += row("tekst", "wiersza", line=(1, 1, n + 1), x0=shift + indent, top=n * 40)
        for n in range(12):
            words += row("druga", "kolumna", line=(2, 1, n + 1), x0=shift + 900, top=n * 40)
        return words

    def left_edges(words):
        edges = {}
        for w in words:
            edges[w.line] = min(w.x0, edges.get(w.line, w.x0))
        return edges

    a = left_edges(rescan.align_margins(page(100), 1700))
    b = left_edges(rescan.align_margins(page(300), 1700))
    assert a == b
    assert a[(1, 1, 1)] - a[(1, 1, 2)] == 40                      # the indent is as printed
    assert a[(2, 1, 1)] - a[(1, 1, 2)] > 600                      # and the columns stay apart


def test_the_characters_of_a_line_share_one_height_and_one_size_and_carry_their_spaces():
    chars = rescan.characters(row("Dzień", "dobry") + row("drugi", line=(1, 1, 2), top=60),
                              page_height=800.0, scale=0.24)
    first = [c for c in chars if c["top"] == chars[0]["top"]]
    assert "".join(c["text"] for c in first) == "Dzień dobry"
    assert len({c["size"] for c in chars}) == 1
    assert len({(c["top"], c["bottom"]) for c in first}) == 1
    assert [c["idx"] for c in chars] == list(range(len(chars)))


# ------------------------------------------------------------ dictionary fixes


def pages_of(*lines):
    words = []
    for n, text in enumerate(lines):
        words += row(*text.split(), line=(1, 1, n + 1), top=n * 50, confidence=95.0)
    return {1: words}


def doubted(pages, wrong):
    pages[1] = [Word(w.text, w.x0, w.top, w.x1, w.bottom, 40.0, w.line) if w.text == wrong else w
                for w in pages[1]]
    return pages


def test_a_doubted_word_one_slip_from_a_word_the_file_uses_often_is_put_right_and_said_so():
    pages = pages_of(*["sąd rozpoznaje sprawę dłużnika"] * 6, "wierzyciel dłużnlka wniósł")
    doubted(pages, "dłużnlka")
    changes = rescan.correct_words(pages, rescan.build_lexicon(pages))
    assert changes == ["s. 1: dłużnlka -> dłużnika"]
    assert "dłużnika" in [w.text for w in pages[1]]


def test_a_word_read_with_confidence_is_left_alone_even_if_it_looks_like_a_slip():
    pages = pages_of(*["sąd rozpoznaje sprawę dłużnika"] * 6, "wierzyciel dłużnlka wniósł")
    assert rescan.correct_words(pages, rescan.build_lexicon(pages)) == []


def test_the_halves_of_a_hyphenated_word_are_not_corrected_into_other_words():
    pages = pages_of(*["sąd rozpoznaje sprawę dłużnika"] * 6, "wierzyciel dłużni-", "ka wniósł")
    doubted(pages, "dłużni-")
    assert rescan.correct_words(pages, rescan.build_lexicon(pages)) == []


def test_a_change_at_the_end_of_a_word_is_an_inflection_and_not_a_slip():
    pages = pages_of(*["sąd rozpoznaje sprawę dłużnika dłużnik"] * 6, "wierzyciel dłużni wniósł")
    doubted(pages, "dłużni")
    assert rescan.correct_words(pages, rescan.build_lexicon(pages)) == []


# ---------------------------------------------------- inside extract_document


@pytest.fixture
def fake_tesseract(monkeypatch, tmp_path):
    monkeypatch.setenv("POLISH_LAW_TOOLKIT_HOME", str(tmp_path))
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "engine", lambda: "stub")
    calls = []

    def read(png, single_thread=False):
        calls.append(1)
        words = []
        for n, text in enumerate(["Art. 1. Sąd rozpoznaje sprawy cywilne.",
                                  "Art. 2. Sąd orzeka na rozprawie."]):
            words += row(*text.split(), line=(1, 1, n + 1), top=300 + n * 80, x0=400)
        return words

    monkeypatch.setattr(rescan, "read_words", read)
    return calls


def excerpt():
    return (FIXTURES / "kpc_excerpt.pdf").read_bytes()


def test_a_file_with_a_good_layer_is_not_read_again(fake_tesseract):
    document = extract_document(excerpt())
    assert fake_tesseract == []
    assert any("Art." in line.text for line in document.lines)


def test_a_file_with_a_damaged_layer_is_read_from_tesseract_instead(fake_tesseract, monkeypatch):
    monkeypatch.setattr(rescan, "layer_is_damaged", lambda sampled: True)
    document = extract_document(excerpt())
    assert fake_tesseract
    body = [line.text for line in document.lines]
    assert "Art. 1. Sąd rozpoznaje sprawy cywilne." in body
    assert "Art. 2. Sąd orzeka na rozprawie." in body


def test_the_reading_is_kept_so_a_second_import_does_not_pay_for_it_again(fake_tesseract, monkeypatch):
    monkeypatch.setattr(rescan, "layer_is_damaged", lambda sampled: True)
    extract_document(excerpt())
    first = len(fake_tesseract)
    extract_document(excerpt())
    assert len(fake_tesseract) == first


def test_without_tesseract_a_damaged_file_is_read_as_it_always_was(fake_tesseract, monkeypatch):
    monkeypatch.setattr(rescan, "layer_is_damaged", lambda sampled: True)
    monkeypatch.setattr(ocr, "available", lambda: False)
    document = extract_document(excerpt())
    assert fake_tesseract == []
    assert any("Art." in line.text for line in document.lines)


def test_the_setting_can_turn_the_second_reading_off(fake_tesseract, monkeypatch):
    monkeypatch.setattr(rescan, "layer_is_damaged", lambda sampled: True)
    monkeypatch.setenv("POLISH_LAW_TOOLKIT_PONOWNY_ODCZYT_SKANOW", "nie")
    extract_document(excerpt())
    assert fake_tesseract == []
