"""A citation does not outlive the bracket it was opened in (K10.3).

The VAT of 2023 opens a „ on page 266 inside `<…>` and closes the fragment with
`.>`; the KKS opens one in `[„dokument handlowy…` and never closes it.  Either
way the rest of the act was read as quoted wording and its headings were
suppressed.  A bracket is how Kancelaria Sejmu fences a wording, so whatever
was opened inside it is closed with it.
"""

from __future__ import annotations

from polish_law_toolkit.text import QuoteSpan


def run(lines):
    span = QuoteSpan()
    for text in lines:
        span.step(text)
    return span


def test_a_quotation_opened_inside_an_angle_bracket_ends_with_it():
    span = run(["<2. Zmiana: „– uwzględniając konieczność", "zapewnienia, że wykaz.>"])
    assert not span.left_open
    assert span.closed_by_bracket == [(0, "zapewnienia, że wykaz.>")]


def test_a_quotation_opened_inside_a_square_bracket_ends_with_it():
    span = run(["[§ 30d. Użyte określenia: „dokument handlowy", "pozostałe słowa.]"])
    assert not span.left_open and len(span.closed_by_bracket) == 1


def test_a_quotation_that_closes_by_itself_inside_the_bracket_is_left_alone():
    span = run(["<2. Zwana dalej „Radą”.", "Dalszy tekst.>"])
    assert not span.left_open and span.closed_by_bracket == []


def test_a_quotation_opened_before_the_bracket_is_not_the_brackets_to_close():
    span = run(["Art. 5. Wstawia się „", "<1. Cytowany ustęp w nawiasie.>"])
    assert span.left_open and span.closed_by_bracket == []


def test_a_raised_index_at_the_end_of_a_line_does_not_close_a_square_bracket():
    span = run(["[1. Zwrot „art. 398[4]", "ciąg dalszy nawiasu."])
    assert span.left_open


def test_a_bracket_closing_in_the_middle_of_a_line_ends_the_quotation_it_enclosed():
    """KKS § 30d: `[„dokument handlowy … ”] <„dokument zastępujący … e-SAD>,` -
    the second quotation is closed by the `>` and never by a „””, so the balance
    stayed open for the rest of the act and swallowed the headings of dział II
    and rozdział 6."""
    span = run([
        "§ 30d. Użyte określenia: [„dokument handlowy",
        "zastępujący uproszczony dokument towarzyszący”] <„dokument zastępujący",
        "e-SAD>, „dokument zastępujący e-AD”, „import”, „eksport”,",
        "„numer referencyjny” mają znaczenie nadane w ustawie.",
    ])
    assert not span.left_open and len(span.closed_by_bracket) == 1


def test_a_stray_bracket_in_a_sentence_does_not_open_a_fence():
    span = run(["Kwota jest <5 000 zł, a „zwana dalej Radą” jest odrębna.", "Dalszy tekst."])
    assert not span.left_open and span.closed_by_bracket == []
