"""The tables an annex draws with rules, read from the rules (`pdf.ruling`, `parsing.tables`).

A ruled table's cells are where the PDF draws its boxes, not where the words happen to
fall: a cell that wraps, a list in a cell and a row that has no rule under it are read
as the table is drawn.
"""

from __future__ import annotations

from polish_law_toolkit.parsing.builder import _annex_text
from polish_law_toolkit.parsing.tables import (
    PARAGRAPH, SPAN, read_grid, read_ruled, ruled_runs, span_prefix, spaced_cells, split_span)
from polish_law_toolkit.pdf.model import Graphic, PdfLine, Ruling
from polish_law_toolkit.pdf.ruling import find_rulings, mark_rulings
from polish_law_toolkit.web.export.single import _marked, _with_tables


def vertical(x, top, bottom, page=1):
    return Graphic(kind="line", page=page, x0=x, x1=x + 0.5, top=top, bottom=bottom)


def horizontal(y, x0, x1, page=1):
    return Graphic(kind="line", page=page, x0=x0, x1=x1, top=y, bottom=y + 0.5)


def cell_line(top, *cells, size=10.0, kind="annex", ruled=None):
    """A line made of `(x0, x1, text)` cells, as the PDF reader makes it."""
    return PdfLine(page=1, top=top, x0=cells[0][0], x1=cells[-1][1], size=size, bold=False,
                   text=" ".join(c[2] for c in cells), kind=kind, cells=tuple(cells), ruled=ruled)


def ruling(xs, ys, top=None, bottom=None):
    return Ruling(page=1, top=ys[0] if top is None else top, bottom=ys[-1] if bottom is None else bottom,
                  xs=tuple(xs), ys=tuple(ys))


def grid(xs, ys, x0=50.0, x1=300.0):
    """The rules of a table with column edges `xs` and row edges `ys`, drawn whole."""
    graphics = [vertical(x, ys[0], ys[-1]) for x in xs]
    graphics += [horizontal(y, xs[0], xs[-1]) for y in ys]
    return graphics


# --- the rules of a page -------------------------------------------------------- #


def test_rules_that_cross_one_another_make_one_table_with_its_column_and_row_edges():
    tables = find_rulings(grid([100, 200, 300], [100, 150, 200]))

    assert len(tables) == 1
    assert tables[0].xs == (100.25, 200.25, 300.25)
    assert tables[0].ys == (100.25, 150.25, 200.25)


def test_a_rule_drawn_in_pieces_one_a_row_long_is_one_column_of_the_table():
    graphics = [vertical(100, 100, 150), vertical(100, 150, 200),
                vertical(300, 100, 200), horizontal(100, 100, 300), horizontal(200, 100, 300)]

    tables = find_rulings(graphics)

    assert len(tables) == 1 and tables[0].xs[0] == 100.25


def test_cell_boxes_whose_edges_stop_short_of_the_rule_beside_them_are_still_one_table():
    # A cell box drawn by its own four edges: each row's column edges stop a point or
    # two short of the rule above and below them, not on it.  The rules of the table
    # then meet only across that small gap, and the table must still be one.
    graphics = [
        vertical(50, 108.0, 129.4), vertical(100, 108.0, 129.4), vertical(200, 108.0, 129.4),
        vertical(50, 131.3, 149.7), vertical(100, 131.3, 149.7), vertical(200, 131.3, 149.7),
        horizontal(106.2, 50, 200), horizontal(129.4, 50, 200), horizontal(149.7, 50, 200),
    ]

    tables = find_rulings(graphics)

    assert len(tables) == 1
    assert len(tables[0].xs) == 3 and len(tables[0].ys) == 3


def test_columns_drawn_with_no_rule_across_them_are_a_table_as_long_as_the_columns():
    # The page in the middle of a table that goes on over several pages: its columns run
    # the page's length and no row rule crosses them.
    graphics = [vertical(x, 60, 750) for x in (60, 100, 200, 500)]

    tables = find_rulings(graphics)

    assert len(tables) == 1 and tables[0].ys == (60, 750)
    assert len(tables[0].xs) == 4


def test_a_page_of_a_table_with_one_rule_across_it_has_its_rows_run_as_far_as_its_columns():
    # One row rule in the middle of the page; above it and below it the table goes on,
    # to the top and the bottom of the columns, and the lines there are the table's.
    graphics = [vertical(x, 60, 750) for x in (60, 100, 200, 500)] + [horizontal(300, 60, 500)]

    tables = find_rulings(graphics)

    assert len(tables) == 1
    assert tables[0].ys == (60, 300.25, 750)


def test_two_lines_that_are_no_columns_of_a_table_are_not_one():
    # Two vertical rules (a margin bar, a bracket) are not a table without a rule across.
    assert find_rulings([vertical(60, 60, 750), vertical(500, 60, 750)]) == []


def test_two_tables_on_one_page_are_two_rulings_and_a_lone_underline_is_none():
    graphics = grid([100, 300], [100, 150]) + grid([100, 300], [400, 450]) + [horizontal(600, 100, 300)]

    tables = find_rulings(graphics)

    assert [(t.top, t.bottom) for t in tables] == [(100.25, 150.25), (400.25, 450.25)]


def test_a_title_above_a_ruled_table_is_not_in_the_table_and_the_lines_inside_it_are():
    graphics = grid([100, 200, 300], [100, 200])
    inside = cell_line(120.0, (105, 150, "1."), (210, 280, "Bank"), kind="annex")
    title = cell_line(80.0, (105, 280, "Wykaz opłat"), kind="annex")
    body = cell_line(120.0, (105, 280, "Ustęp"), kind="body")

    mark_rulings([inside, title, body], graphics)

    assert inside.ruled is not None and inside.ruled.ys[0] == 100.25
    assert title.ruled is None and body.ruled is None


def test_a_short_line_between_the_columns_of_a_table_taken_for_a_margin_note_is_a_cell_of_it():
    graphics = grid([100, 200, 300], [100, 200])
    zl_gr = cell_line(130.0, (210, 230, "zł"), (260, 280, "gr"), kind="margin")
    beside = cell_line(130.0, (310, 360, "Uwaga"), kind="margin")

    mark_rulings([zl_gr, beside], graphics)

    assert zl_gr.kind == "annex" and zl_gr.ruled is not None
    assert beside.kind == "margin" and beside.ruled is None


def test_a_row_rule_not_drawn_over_one_column_is_an_open_edge_of_that_column_only():
    graphics = [vertical(x, 100, 200) for x in (100, 200, 300)]
    graphics += [horizontal(100, 100, 300), horizontal(200, 100, 300), horizontal(150, 200, 300)]

    (table,) = find_rulings(graphics)

    assert table.open_h == ((1, 0),) and table.open_v == ()


def test_a_column_rule_not_drawn_along_one_row_is_an_open_edge_of_that_row_only():
    graphics = [vertical(100, 100, 200), vertical(300, 100, 200), vertical(200, 100, 150)]
    graphics += [horizontal(y, 100, 300) for y in (100, 150, 200)]

    (table,) = find_rulings(graphics)

    assert table.open_v == ((1, 1),) and table.open_h == ()


def test_a_rule_drawn_whole_leaves_no_open_edge():
    (table,) = find_rulings(grid([100, 200, 300], [100, 150, 200]))

    assert table.open_h == () and table.open_v == ()


# --- the cells of a ruled table ------------------------------------------------- #

XS = (50.0, 150.0, 300.0)


def test_a_cell_of_a_list_is_a_paragraph_for_each_item_and_a_wrapped_line_goes_on_with_its_cell():
    lines = [
        cell_line(105.0, (55, 70, "1."), (160, 250, "1) osobie fizycznej")),
        cell_line(117.0, (160, 250, "2) osobie prawnej")),
        cell_line(129.0, (160, 250, "Zezwolenie na")),
        cell_line(141.0, (160, 250, "utworzenie")),
    ]

    rows, beside = read_ruled(lines, ruling(XS, (100.0, 200.0)))

    assert rows == [f"1.\t1) osobie fizycznej{PARAGRAPH}2) osobie prawnej Zezwolenie na utworzenie"]
    assert beside == []


def test_a_row_with_no_rule_under_it_begins_where_a_line_opens_the_first_column_after_a_gap():
    lines = [
        cell_line(110.0, (55, 100, "ex 3704"), (160, 290, "Film")),
        cell_line(123.0, (160, 290, "kinematograficzny")),
        cell_line(142.0, (55, 100, "ex 3705"), (160, 290, "Płyty")),
        cell_line(155.0, (160, 290, "fotograficzne")),
    ]

    rows, _ = read_ruled(lines, ruling(XS, (100.0, 200.0)))

    assert rows == ["ex 3704\tFilm kinematograficzny", "ex 3705\tPłyty fotograficzne"]


def test_text_that_stands_beside_the_grid_is_not_a_cell_and_comes_back_after_the_rows():
    lines = [
        cell_line(50.0, (105, 280, "Wykaz opłat, o którym mowa wyżej")),
        cell_line(105.0, (55, 70, "1."), (160, 250, "Bank"), (400, 470, "Nota na marginesie")),
    ]

    rows, beside = read_ruled(lines, ruling(XS, (100.0, 200.0)))

    assert rows == ["1.\tBank"]
    assert beside == ["Wykaz opłat, o którym mowa wyżej", "Nota na marginesie"]


def test_the_cells_keep_the_spaces_their_line_has_between_its_words():
    line = cell_line(105.0, (55, 70, "1."), (160, 200, "Urządzeniado"), (205, 250, "gier"))
    line = PdfLine(page=1, top=105.0, x0=55, x1=250, size=10.0, bold=False,
                   text="1. Urządzenia do gier", kind="annex", cells=line.cells)

    assert spaced_cells(line) == [(55, 70, "1."), (160, 200, "Urządzenia do"), (205, 250, "gier")]


def test_a_line_whose_words_do_not_agree_with_its_cells_keeps_the_cells_as_they_are():
    cells = ((55, 70, "1."), (160, 200, "Urządzeniado"))
    line = PdfLine(page=1, top=105.0, x0=55, x1=200, size=10.0, bold=False,
                   text="1. Coś innego", kind="annex", cells=cells)

    assert spaced_cells(line) == list(cells)


def test_an_annex_with_a_ruled_table_is_read_from_its_rules_and_the_text_around_it_as_printed():
    grid_lines = [
        cell_line(105.0, (55, 70, "1."), (160, 250, "Bank"), ruled=ruling(XS, (100.0, 200.0))),
        cell_line(125.0, (55, 70, "2."), (160, 250, "Spółdzielnia"), ruled=ruling(XS, (100.0, 200.0))),
    ]
    title = cell_line(80.0, (55, 280, "Wykaz opłat"))

    assert _annex_text([title, *grid_lines]) == "Wykaz opłat\n1.\tBank\n2.\tSpółdzielnia"


# --- the export of a table with paragraphs and brackets ------------------------- #


def test_a_cell_with_paragraphs_is_one_paragraph_element_per_paragraph():
    text = f"1.\t1) osobie fizycznej{PARAGRAPH}2) osobie prawnej\t36 zł"

    html = _with_tables(text, "", True, None, track=True)

    assert html == ("<table><tbody><tr><td>1.</td>"
                    "<td><p>1) osobie fizycznej</p><p>2) osobie prawnej</p></td>"
                    "<td>36 zł</td></tr></tbody></table>")


def test_a_bracket_opened_before_a_table_strikes_the_table_until_its_line_closes_it():
    text = "[Stara treść\n1.\tBank\nnowa treść]"

    html = _with_tables(text, "", True, None, track=True)

    assert html == ("<s>[Stara treść</s>"
                    "<table><tbody><tr><td><s>1.</s></td><td><s>Bank</s></td></tr></tbody></table>"
                    "<s>nowa treść]</s>")


def test_a_wording_in_angle_brackets_is_bold_and_its_brackets_end_with_the_line():
    text = "<Nowe brzmienie\nprzepisu>\nZwykły wiersz"

    html = _with_tables(text, "", True, None, track=True)

    assert html == "\n".join([
        _marked("<Nowe brzmienie", "wejdzie_w_zycie", True, None),
        _marked("przepisu>", "wejdzie_w_zycie", True, None),
        _marked("Zwykły wiersz", "", True, None),
    ])


# --- cells that span, rows the rules do not draw, tables of several pages -------- #


def with_open(xs, ys, open_h=(), open_v=()):
    return Ruling(page=1, top=ys[0], bottom=ys[-1], xs=tuple(xs), ys=tuple(ys), open_h=open_h, open_v=open_v)


def page_line(page, top, *cells):
    return PdfLine(page=page, top=top, x0=cells[0][0], x1=cells[-1][1], size=10.0, bold=False,
                   text=" ".join(c[2] for c in cells), kind="annex", cells=tuple(cells))


def test_a_cell_that_spans_two_rows_is_read_once_with_the_rows_it_covers_left_out_of_the_second():
    lines = [cell_line(105.0, (55, 100, "Grupa"), (160, 250, "a")), cell_line(155.0, (160, 250, "b"))]

    rows, _ = read_ruled(lines, with_open(XS, (100.0, 150.0, 200.0), open_h=((1, 0),)))

    assert rows == [f"{span_prefix(2, 1)}Grupa\ta", f"{span_prefix(1, 1, always=True)}b"]


def test_a_name_that_wraps_over_two_rows_the_rules_cut_is_one_cell_of_both():
    lines = [cell_line(105.0, (55, 140, "usługi w zakresie"), (160, 250, "0")),
             cell_line(119.0, (55, 140, "wyrobu"), (160, 250, "1"))]

    rows, _ = read_ruled(lines, with_open(XS, (100.0, 115.0, 200.0), open_h=((1, 0),)))

    assert rows == [f"{span_prefix(2, 1)}usługi w zakresie wyrobu\t0", f"{span_prefix(1, 1, always=True)}1"]


def test_numbers_standing_in_a_column_the_rules_do_not_separate_stay_a_row_each():
    # No rule over the first column, but each box has its own number: the table is set
    # without borders there, and the numbers are rows however close they stand.
    lines = [cell_line(105.0, (55, 100, "1"), (160, 250, "a")), cell_line(155.0, (55, 100, "2"), (160, 250, "b"))]

    rows, _ = read_ruled(lines, with_open(XS, (100.0, 150.0, 200.0), open_h=((1, 0),)))

    assert rows == ["1\ta", "2\tb"]


def test_two_columns_standing_side_by_side_in_a_cell_the_rules_join_are_not_one_text():
    lines = [cell_line(105.0, (55, 100, "12"), (160, 250, "18"))]

    rows, _ = read_ruled(lines, with_open((50.0, 150.0, 300.0), (100.0, 150.0), open_v=((1, 0),)))

    assert rows == ["12\t18"]


def test_a_cell_that_spans_two_columns_is_one_cell_with_its_colspan():
    lines = [cell_line(105.0, (55, 280, "Dwie osie")), cell_line(155.0, (55, 100, "a"), (160, 250, "b"))]

    rows, _ = read_ruled(lines, with_open(XS, (100.0, 150.0, 200.0), open_v=((1, 0),)))

    assert rows == [f"{span_prefix(1, 2)}Dwie osie", "a\tb"]


def test_codes_that_stand_one_to_a_line_with_their_names_beside_them_are_a_row_each():
    xs = (50.0, 100.0, 150.0, 300.0)
    lines = [cell_line(105.0, (55, 90, "01"), (105, 140, "101"), (160, 250, "Budynki")),
             cell_line(117.0, (105, 140, "102"), (160, 250, "Garaże")),
             cell_line(129.0, (105, 140, "103"), (160, 250, "Kioski"))]

    rows, _ = read_ruled(lines, ruling(xs, (100.0, 200.0)))

    assert rows == [f"{span_prefix(3, 1)}01\t101\tBudynki", "102\tGaraże", "103\tKioski"]


def test_a_rate_that_stands_beside_only_some_of_the_codes_goes_in_the_row_of_its_code():
    xs = (50.0, 100.0, 150.0, 300.0)
    lines = [cell_line(105.0, (55, 90, "2,5"), (105, 140, "101"), (160, 250, "Budynki")),
             cell_line(117.0, (105, 140, "102"), (160, 250, "Garaże")),
             cell_line(129.0, (55, 90, "10"), (105, 140, "103"), (160, 250, "Kioski")),
             cell_line(141.0, (105, 140, "104"), (160, 250, "Silosy"))]

    rows, _ = read_ruled(lines, ruling(xs, (100.0, 200.0)))

    assert rows == ["2,5\t101\tBudynki", "\t102\tGaraże", "10\t103\tKioski", "\t104\tSilosy"]


def test_the_header_a_table_prints_again_on_its_next_page_is_left_out():
    ys = (100.0, 120.0, 140.0, 180.0, 220.0)
    page_1 = [page_line(1, 105.0, (55, 100, "Lp."), (160, 250, "Nazwa")),
              page_line(1, 125.0, (55, 100, "1"), (160, 250, "2")),
              page_line(1, 145.0, (55, 100, "1."), (160, 250, "Bank"))]
    page_2 = [page_line(2, 105.0, (55, 100, "Lp."), (160, 250, "Nazwa")),
              page_line(2, 125.0, (55, 100, "1"), (160, 250, "2")),
              page_line(2, 145.0, (55, 100, "2."), (160, 250, "Kasa"))]
    parts = [(page_1, Ruling(page=1, top=100.0, bottom=220.0, xs=XS, ys=ys)),
             (page_2, Ruling(page=2, top=100.0, bottom=220.0, xs=XS, ys=ys))]

    rows, _ = read_grid(parts)

    assert rows == ["Lp.\tNazwa", "1\t2", "1.\tBank", "2.\tKasa"]


def test_a_row_the_page_break_cut_goes_on_in_the_first_band_of_the_next_page():
    xs = (50.0, 150.0, 300.0, 400.0)
    ys = (100.0, 120.0, 140.0, 180.0, 220.0)
    head = [(55, 100, "Lp."), (160, 250, "Nazwa"), (310, 390, "Opłata")]
    numbers = [(55, 100, "1"), (160, 250, "2"), (310, 390, "3")]
    page_1 = [page_line(1, 105.0, *head), page_line(1, 125.0, *numbers),
              page_line(1, 145.0, (55, 100, "1."), (160, 250, "Spółdzielnie i"), (310, 390, "5 zł"))]
    page_2 = [page_line(2, 105.0, *head), page_line(2, 125.0, *numbers),
              page_line(2, 145.0, (160, 250, "zakłady")),
              page_line(2, 185.0, (55, 100, "2."), (160, 250, "Kasa"), (310, 390, "6 zł"))]
    parts = [(page_1, Ruling(page=1, top=100.0, bottom=220.0, xs=xs, ys=ys)),
             (page_2, Ruling(page=2, top=100.0, bottom=220.0, xs=xs, ys=ys))]

    rows, _ = read_grid(parts)

    assert rows == ["Lp.\tNazwa\tOpłata", "1\t2\t3", "1.\tSpółdzielnie i zakłady\t5 zł", "2.\tKasa\t6 zł"]


def test_a_span_prefix_is_read_back_into_its_spans_and_a_plain_cell_has_none():
    assert split_span(f"{span_prefix(3, 2)}tekst") == (3, 2, "tekst")
    assert split_span("tekst") == (1, 1, "tekst")
    assert span_prefix(1, 1) == ""


def test_a_cell_with_a_span_is_a_td_with_its_rowspan_and_colspan_and_its_covered_row_is_a_row():
    text = f"{span_prefix(2, 1)}Grupa\ta\n{span_prefix(1, 1, always=True)}b"

    html = _with_tables(text, "", True, None, track=True)

    assert html == ('<table><tbody><tr><td rowspan="2">Grupa</td><td>a</td></tr>'
                    '<tr><td>b</td></tr></tbody></table>')
