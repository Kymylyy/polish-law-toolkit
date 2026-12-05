"""The tables of an annex read into rows of cells, and drawn as tables for the editor."""

from __future__ import annotations

from polish_law_toolkit.parsing.tables import read_table, table_runs
from polish_law_toolkit.pdf.model import PdfLine


def row(*cells, top=100.0):
    """A line made of `(x0, x1, text)` cells."""
    return PdfLine(page=1, top=top, x0=cells[0][0], x1=cells[-1][1], size=10.0, bold=False,
                   text=" ".join(c[2] for c in cells), kind="annex", cells=tuple(cells))


def test_the_second_line_of_a_cell_goes_on_with_the_cell_of_the_row_above():
    lines = [
        row((60, 80, "14."), (112, 250, "Zezwolenie na utworzenie banku"), (400, 480, "0,1 % funduszu")),
        row((112, 200, "spółdzielczego"), top=112.0),
        row((60, 80, "15."), (112, 250, "Zezwolenie"), (400, 480, "0,1 %")),
        row((60, 80, "16."), (112, 250, "Zezwolenie"), (400, 480, "5 %")),
    ]
    assert read_table(lines)[0] == "14.\tZezwolenie na utworzenie banku spółdzielczego\t0,1 % funduszu"
    assert len(read_table(lines)) == 3


def test_a_list_marker_hanging_off_its_text_is_not_a_cell_of_its_own():
    lines = [row((60, 80, "1."), (112, 125, "1)"), (140, 250, "osobie fizycznej"), (400, 440, "36 zł")),
             row((60, 80, "2."), (112, 125, "2)"), (140, 250, "osobie prawnej"), (400, 440, "242 zł")),
             row((60, 80, "3."), (112, 125, "3)"), (140, 250, "pozostałe"), (400, 440, "48 zł"))]
    assert read_table(lines)[0] == "1.\t1) osobie fizycznej\t36 zł"


def test_amounts_set_flush_right_are_one_column_though_they_begin_at_different_places():
    lines = [row((60, 80, "1."), (112, 250, "osobie"), (430, 470, "36 zł")),
             row((60, 80, "2."), (112, 250, "osobie"), (420, 470, "242 zł")),
             row((60, 80, "3."), (112, 250, "osobie"), (410, 470, "1193 zł"))]
    assert [r.split("\t")[-1] for r in read_table(lines)] == ["36 zł", "242 zł", "1193 zł"]


def test_lines_of_running_words_are_no_table():
    lines = [row((60, 500, "Zakład dysponuje środkami finansowymi")) for _ in range(5)]
    assert read_table(lines) is None and table_runs(lines) == []


def test_a_table_is_drawn_for_the_editors_table_extension_and_the_text_around_it_stays_text():
    from polish_law_toolkit.web.export.single import _with_tables

    text = "Wykaz opłat\n14.\tBank\t0,1 %\n15.\tSpółdzielnia\t[0,2 %]\nPrzypisy"
    html = _with_tables(text, "", True, None)
    assert html == ("Wykaz opłat<table><tbody>"
                    "<tr><td>14.</td><td>Bank</td><td>0,1 %</td></tr>"
                    "<tr><td>15.</td><td>Spółdzielnia</td><td><s>[0,2 %]</s></td></tr>"
                    "</tbody></table>Przypisy")


def test_a_text_without_tabs_is_marked_as_it_always_was():
    from polish_law_toolkit.web.export.single import _marked, _with_tables

    text = "linia pierwsza\nlinia druga"
    assert _with_tables(text, "", True, None) == _marked(text, "", True, None)
