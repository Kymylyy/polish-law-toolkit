"""A margin note the page layout did not give a larger line to stand beside.

DU/2006/1635, the stamp-duty act, has two notes on its first page, each on rows
of its own, and a thirty-seven page annex of tables set in 10 pt.  Four things went
wrong at once and the publisher's "Opracowano na podstawie: ..." and "Dodany ust. 3 w
art. 1 wejdzie w życie ..." ended up in the middle of art. 2 (found in the plain
html export): the margin column was never found, the annex's tables lent the
first pages a gutter they do not have, the 10 pt of the annex made 10 pt the body size
of the document so that a note in 10 pt was no "small type", and a note printed across
the foot of an annex page had nothing to say it was one.
"""

from __future__ import annotations

from conftest import line
from polish_law_toolkit.pdf.classify import _classify
from polish_law_toolkit.pdf.extract import _order_columns
from polish_law_toolkit.pdf.lines import find_margin_column
from polish_law_toolkit.pdf.model import PdfLine
from polish_law_toolkit.pdf.notes import _collect_margin_notes


def glyphs(text, x0, size, top):
    return [{"text": ch, "x0": x0 + i * 5.0, "x1": x0 + i * 5.0 + 5.0, "size": size,
             "top": top, "bottom": top + size, "fontname": "Times"}
            for i, ch in enumerate(text)]


def test_the_margin_column_is_found_from_notes_that_stand_on_rows_of_their_own():
    rows, pages = [], []
    for page in range(1, 7):
        rows.append(glyphs("Art. 1. Ustawa reguluje", 57.0, 12.0, 300.0))
        rows.append(glyphs("Nowe brzmienie", 491.0, 10.0, 200.0 + page))
        pages += [page, page]
    assert find_margin_column(rows, 595.0, pages, [842.0] * len(rows)) == 491.0


def test_a_stamp_in_the_foot_of_every_page_is_not_a_margin_column():
    """The print date is set small and far right on every page, at the same x - which is
    what a column looks like - and it stands in the strip at the foot that no note does."""
    rows, pages = [], []
    for page in range(1, 9):
        rows.append(glyphs("Art. 1. Ustawa reguluje", 57.0, 12.0, 300.0))
        rows.append(glyphs("2026-11-04", 503.0, 9.0, 798.0))
        pages += [page, page]
    assert find_margin_column(rows, 595.0, pages, [842.0] * len(rows)) is None


def test_small_type_is_measured_against_the_page_and_not_the_document():
    """The act's articles are 12 pt and its tables 10 pt; the notes are 10 pt.  Seen against
    the document's 10 pt they are not smaller than anything; seen against their own
    page's 12 pt they are."""
    rows, pages = [], []
    for page in range(1, 7):
        rows.append(glyphs("Art. 1. Ustawa reguluje", 57.0, 12.0, 300.0))
        rows.append(glyphs("Nowe brzmienie", 491.0, 10.0, 200.0 + page))
        pages += [page, page]
    for page in range(7, 40):    # the annex, all in 10 pt
        rows.append(glyphs("Pozycja opłata stawka", 57.0, 10.0, 300.0))
        pages.append(page)
    assert find_margin_column(rows, 595.0, pages, [842.0] * len(rows)) == 491.0


def _raw(x0, top, text, page=1):
    return (PdfLine(page=page, top=top, x0=x0, x1=x0 + 70, size=10.0, bold=False, text=text), 595.0, 842.0)


def test_a_note_in_the_margin_is_not_shifted_into_the_text_by_a_gutter_that_is_not_there():
    """A page with no corridor of its own is given the median of the pages that have
    one, and the notes, right of that guess, were taken for a right-hand column and
    moved three hundred points left - into the text."""
    body = _raw(57.0, 100.0, "Art. 2. 1. Nie podlega opłacie skarbowej:")
    right = _raw(420.0, 120.0, "inny niż organ")
    note = _raw(491.0, 168.0, "Opracowano na")
    shifts: dict[int, float] = {}
    ordered = _order_columns([body, right, note], {1: 386.0}, shifts, margin_x=491.0)
    assert [item[0].text for item in ordered] == [
        "Art. 2. 1. Nie podlega opłacie skarbowej:", "inny niż organ", "Opracowano na"]
    assert note[0].x0 == 491.0 and shifts == {1: 363.0}


def test_without_a_margin_column_the_right_hand_column_is_shifted_as_before():
    left = _raw(57.0, 100.0, "lewa")
    right = _raw(420.0, 100.0, "prawa")
    _order_columns([left, right], {1: 386.0}, {}, margin_x=None)
    assert right[0].x0 == 57.0


def _classified(text, x0, size, *, body_size, page_size=None, top=400.0):
    ln = PdfLine(page=1, top=top, x0=x0, x1=x0 + 70, size=size, bold=False, text=text)
    return _classify(ln, body_size, 595.0, 842.0, page_size=page_size)


def test_a_line_in_the_margin_column_smaller_than_its_own_page_is_a_note_whatever_the_document_is_set_in():
    assert _classified("Opracowano na", 491.0, 10.0, body_size=10.0, page_size=12.0) == "margin"
    assert _classified("Opracowano na", 491.0, 10.0, body_size=10.0, page_size=10.0) == "body"
    assert _classified("Opracowano na", 491.0, 10.0, body_size=10.0) == "body"


def test_a_note_printed_across_the_foot_of_an_annex_page_is_a_note_and_not_a_cell():
    text = "Zmiana w pkt 17 wejdzie w życie z dn. 11.01.2027 r. (Dz. U. z 2026 r. poz. 1206)."
    assert _classified(text, 51.0, 10.0, body_size=10.0, page_size=10.0, top=780.0) == "margin"


def test_the_wording_of_a_provision_is_not_taken_for_such_a_note():
    text = "Zmiana w pkt 17 wejdzie w życie z dniem ogłoszenia."
    assert _classified(text, 71.0, 12.0, body_size=12.0, page_size=12.0) == "body"
    sentence = "Dodanie ust. 3 nastąpi z dn. 1.01.2027 r. po wydaniu zgody"
    assert _classified(sentence, 71.0, 12.0, body_size=12.0, page_size=12.0) == "body"


def test_the_print_date_that_shares_a_row_with_the_end_of_a_note_is_not_part_of_it():
    first = PdfLine(page=2, top=700.0, x0=491.0, x1=560.0, size=10.0, bold=False,
                    text="Dodany § 3 w art. 300 wejdzie w życie z dn. 18.02.2027 r. (Dz.", kind="margin")
    last = PdfLine(page=2, top=712.0, x0=491.0, x1=560.0, size=10.0, bold=False,
                   text="2026-11-05 U. z 2026 r. poz. 176).", kind="margin")
    notes, _ = _collect_margin_notes([first, last])
    assert notes == ["Dodany § 3 w art. 300 wejdzie w życie z dn. 18.02.2027 r. (Dz. U. z 2026 r. poz. 176)."]


def test_an_ustep_opening_with_its_bracket_is_the_next_ustep_wherever_it_stands():
    """In DU/2006/1635 the ladder puts ust. 2 and "<3." one step deeper than an ustęp may
    stand, and the exception for the very next number did not see through the bracket:
    ust. 3 stayed inside the text of ust. 2."""
    from conftest import build

    lines = [line(97.0, "Art. 1. 1. Opłacie podlega:"),
             line(97.0, "2. Opłacie podlega również czynność urzędowa."),
             line(57.0, "kopii."),
             line(97.0, "<3. W sprawach załatwionych milcząco przyjmuje się, że dokonanie"),
             line(57.0, "czynności nastąpiło w dniu załatwienia sprawy.>"),
             line(97.0, "Art. 2. 1. Nie podlega:")]
    for index, ln in enumerate(lines):
        ln.ordinal = index
    root = build(lines, ladder=[51.0, 72.0, 82.0, 93.0, 112.0])
    assert "art. 1 ust. 3" in [u.citation for u in root.walk()]


# ------------------------------------------------ a note clustered into the row of a table


def _row_with_note(row_top, note_top, cell_text, note_text, *, note_x=498.0, cell_x=440.0):
    cell = [dict(c, top=row_top, bottom=row_top + 10) for c in glyphs(cell_text, cell_x, 10.0, row_top)]
    note = [dict(c, top=note_top, bottom=note_top + 10) for c in glyphs(note_text, note_x, 10.0, note_top)]
    return cell + note


def test_a_note_that_shares_a_row_with_a_table_cell_by_a_few_points_is_cut_out_whole():
    """DU/2004/535, zał. 3: the cell "wirusobójczych, 15" and the note "poz. 15 w zał. nr 3"
    stand 2.3 pt apart, in one size, and were read as "wirusobójcpzyoczh. ,1 5"."""
    from polish_law_toolkit.pdf.lines import _split_columns

    row = _row_with_note(637.9, 635.6, "wirusobójczych,", "poz. 15 w zał. nr 3")
    first, second = _split_columns(row, margin_x=498.0)
    assert "".join(c["text"] for c in sorted(first, key=lambda c: c["x0"])).strip() == "wirusobójczych,"
    assert "".join(c["text"] for c in sorted(second, key=lambda c: c["x0"])) == "poz. 15 w zał. nr 3"
    assert all(c.get("note_line") for c in second)


def test_a_row_whose_glyphs_all_stand_at_one_height_is_not_cut_at_the_margin_column():
    from polish_law_toolkit.pdf.lines import _split_columns

    row = _row_with_note(637.9, 637.9, "Pozycja", "Stawka", note_x=498.0, cell_x=100.0)
    assert len(_split_columns(row, margin_x=498.0)) == 1


def test_an_annex_line_at_the_margin_column_is_a_note_and_not_a_cell_of_the_table():
    from polish_law_toolkit.pdf.classify import _mark_annex_zone

    heading = PdfLine(page=1, top=100.0, x0=250.0, x1=330.0, size=12.0, bold=True,
                      text="Załącznik nr 1", centered=True, kind="body")
    cell = PdfLine(page=1, top=140.0, x0=83.0, x1=300.0, size=10.0, bold=False,
                   text="na CN mające zastosowanie", kind="body")
    note = PdfLine(page=1, top=150.0, x0=498.0, x1=570.0, size=10.0, bold=False,
                   text="Nowe brzmienie", kind="body", at_margin_column=True)
    _mark_annex_zone([heading, cell, note], page_count=1)
    assert (cell.kind, note.kind) == ("annex", "margin")
