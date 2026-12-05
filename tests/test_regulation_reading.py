"""Reading a regulation's printing: its opener, its pages of different type size, its annex."""

from __future__ import annotations

from conftest import line, numbered
from polish_law_toolkit.parsing.builder import SIGNATURE_RE, annexes_of
from polish_law_toolkit.pdf.extract import _page_body_sizes, act_starts_at


def test_a_notice_is_skipped_up_to_the_centred_word_rozporzadzenie():
    lines = numbered([line(72.0, "OBWIESZCZENIE MINISTRA FINANSÓW"),
                      line(300.0, "ROZPORZĄDZENIE", centered=True),
                      line(72.0, "§ 1. Treść.")])
    assert act_starts_at(lines) == 1


def test_a_minister_signing_on_behalf_of_another_is_a_signature_and_not_text():
    assert SIGNATURE_RE.match("Minister Finansów: wz. T. Robaczyński")
    assert not SIGNATURE_RE.match("Minister Finansów wydaje decyzję.")


def test_pages_of_a_smaller_body_than_the_documents_get_a_body_size_of_their_own():
    def row(page, size, text):
        found = line(72.0, text, page=page)
        found.size = size
        return found, 400.0, size
    raw = [row(1, 10.0, "Tekst rozporządzenia, dość długi akapit. " * 3) for _ in range(10)]
    raw += [row(2, 12.0, "Tekst załącznika, dość długi wiersz formularza. " * 3) for _ in range(30)]
    assert _page_body_sizes(raw, 12.0) == {1: 10.0}


def test_a_page_set_in_the_documents_own_size_gets_no_size_of_its_own():
    found = line(72.0, "Tekst " * 40)
    assert _page_body_sizes([(found, 400.0, 12.0)] * 10, 12.0) == {}


def test_an_annex_heading_printed_twice_is_one_annex():
    heading = "Załącznik do rozporządzenia"
    lines = numbered([line(300.0, heading, centered=True), line(300.0, "Ministra Finansów", centered=True),
                      line(300.0, heading + " Ministra Finansów z dnia 4 lipca 2022 r.", centered=True),
                      line(72.0, "Treść formularza.")])
    assert len(annexes_of(lines)) == 1


def test_the_caption_over_all_the_annexes_of_a_regulation_opens_the_annex_zone_even_early_in_the_file():
    from polish_law_toolkit.pdf.classify import _mark_annex_zone

    def row(text, x0, page):
        found = line(x0, text, page=page)
        found.kind = "body"
        found.bold = text.startswith("Załącznik nr")
        return found
    lines = numbered([
        row("§ 3. Przepis.", 72.0, 1), row("6) uchyla się załącznik nr 3 do rozporządzenia.", 51.0, 2),
        row("Załączniki do rozporządzenia Ministra Zdrowia", 150.0, 3), row("z dnia 24 kwietnia 2017 r. (poz. 979)", 150.0, 3),
        row("Załącznik nr 1", 251.0, 3), row("1. Witaminy:", 72.0, 4),
        row("Załącznik nr 2", 51.0, 4), row("2. Składniki mineralne:", 72.0, 4)] + [row("Treść.", 72.0, 9)] * 3)
    _mark_annex_zone(lines, page_count=9)
    assert [ln.kind for ln in lines[:2]] == ["body", "body"]
    assert all(ln.kind == "annex" for ln in lines[2:])
    assert len(annexes_of(lines[2:])) == 2


def test_a_sentence_of_the_body_that_opens_on_the_word_annexes_does_not_open_the_zone():
    from polish_law_toolkit.pdf.classify import _mark_annex_zone

    lines = numbered([line(72.0, "Załączniki do wniosku składa się w terminie:", page=1),
                      line(72.0, "1) siedmiu dni;", page=1)] + [line(72.0, "Treść.", page=9)] * 3)
    _mark_annex_zone(lines, page_count=9)
    assert all(ln.kind == "body" for ln in lines)


def test_a_page_with_an_act_title_and_a_long_footnote_is_not_set_in_a_size_of_its_own():
    """The first page of the Prawo lotnicze: title and headings in 12 pt, then
    a title footnote in 10 pt four times as long.  Taking the 10 pt for the
    page's body turned the footnote into the act's first provisions and
    swallowed art. 1 and 2."""
    def row(size, text):
        found = line(72.0, text, page=9)
        found.size = size
        return found, 400.0, size
    raw = [row(12.0, "Dział I") for _ in range(6)]
    raw += [row(10.0, "Niniejsza ustawa dokonuje wdrożenia dyrektyw. " * 3) for _ in range(30)]
    assert _page_body_sizes(raw, 12.0) == {}
