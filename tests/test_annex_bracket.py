"""An annex whose heading sits in a bracket still opens the annex zone (K3.1).

The CIT of 1993 prints `[Załącznik do ustawy` and `<Załącznik Nr 1 do ustawy`.
The opener pattern was anchored at the start of the line and did not take the
bracket, so the zone never opened and 388 lines of a table of depreciation
rates were read as footnotes with no number.
"""

from __future__ import annotations

import pytest

from conftest import LADDER, build, line
from polish_law_toolkit.pdf.classify import ANNEX_OPENER, _mark_annex_zone
from polish_law_toolkit.pdf.layout import PdfLine


def pdf_line(page, text, *, bold=False, x0=71.0, kind="body"):
    return PdfLine(page=page, top=100.0, x0=x0, x1=x0 + 300, size=12.0 if not bold else 13.0,
                   bold=bold, text=text, kind=kind, centered=bold)


@pytest.mark.parametrize("text", [
    "Załącznik nr 1", "Załączniki do ustawy", "[Załącznik do ustawy",
    "<Załącznik Nr 1 do ustawy", "< Załącznik nr 2",
])
def test_the_opener_takes_a_bracket_in_front_of_it(text):
    assert ANNEX_OPENER.match(text)


@pytest.mark.parametrize("text", ["w załączniku nr 2", "[1) załącznik", "Załącznikowy"])
def test_the_opener_still_refuses_what_is_not_an_annex_heading(text):
    assert not ANNEX_OPENER.match(text)


def test_a_table_under_a_bracketed_annex_heading_is_annex_material_not_footnotes():
    lines = [pdf_line(p, f"treść strony {p}") for p in range(1, 7)]
    lines += [pdf_line(7, "[Załącznik do ustawy", bold=True),
              pdf_line(7, "Grupa 1 – 2,5 %", kind="footnote"),
              pdf_line(8, "Grupa 2 – 4,5 %", kind="footnote")]
    _mark_annex_zone(lines, page_count=8)
    assert [ln.kind for ln in lines[-3:]] == ["annex", "annex", "annex"]


def test_the_builder_opens_a_bracketed_annex_and_keeps_the_bracket_on_its_heading():
    from polish_law_toolkit.parsing import build_tree
    from polish_law_toolkit.pdf.layout import PdfDocument

    lines = [pdf_line(1, "Art. 1. 1. Ustawa.", x0=97.0),
             pdf_line(2, "<Załącznik Nr 1 do ustawy", bold=True, kind="annex"),
             pdf_line(2, "Grupa 1 – 2,5 %", kind="annex")]
    doc = PdfDocument(page_count=2, body_size=12.0, lines=lines, indent_ladder=list(LADDER))
    annexes = [u for u in build_tree(doc).root.children if u.unit_type == "annex"]
    assert [a.number for a in annexes] == ["1"]
    assert annexes[0].heading.startswith("<")
    assert "Grupa 1" in annexes[0].text


def test_front_matter_of_another_act_is_not_swallowed_by_the_annex_zone():
    lines = [pdf_line(p, f"treść strony {p}") for p in range(1, 7)]
    lines += [pdf_line(7, "Załącznik nr 1", bold=True),
              pdf_line(7, "Tabela", kind="footnote"),
              pdf_line(8, "Cudza strona", kind="front_matter")]
    _mark_annex_zone(lines, page_count=8)
    assert [ln.kind for ln in lines[-3:]] == ["annex", "annex", "front_matter"]


def test_an_annex_opener_in_front_matter_does_not_open_the_zone():
    lines = [pdf_line(p, f"treść strony {p}") for p in range(1, 7)]
    lines += [pdf_line(7, "Załącznik nr 1", bold=True, kind="front_matter"),
              pdf_line(8, "dalszy tekst")]
    _mark_annex_zone(lines, page_count=8)
    assert {ln.kind for ln in lines} == {"body", "front_matter"}
