"""Collapsing fraction and stacked formulas into single synthetic lines."""

from polish_law_toolkit.pdf.blocks import apply_blocks
from polish_law_toolkit.pdf.layout import Graphic, PdfLine

BODY_SIZE = 12.0


def math_line(top, x0, x1, text, *, page=1, size=8.5):
    return PdfLine(page=page, top=top, x0=x0, x1=x1, size=size, bold=False,
                   text=text, kind="body", math_font=True)


def body_line(top, x0, x1, text, *, page=1):
    return PdfLine(page=page, top=top, x0=x0, x1=x1, size=BODY_SIZE, bold=False,
                   text=text, kind="body")


def bar(page, x0, x1, top, *, height=0.84):
    return Graphic(kind="rect", page=page, x0=x0, x1=x1, top=top, bottom=top + height)


def test_fraction_assembles_numerator_denominator_and_tail():
    lines = [
        body_line(79.8, 96.5, 434.9, "Art. 27. 1. ... według wzoru:"),
        math_line(105.2, 101.9, 433.9, "jurysdykcyjny krajowy podatek wyrównawczy"),
        body_line(109.5, 433.8, 436.8, "."),
        math_line(118.3, 152.9, 382.8, "suma kwalifikowanego dochodu"),
    ]
    graphics = [bar(1, 101.9, 433.8, 115.1)]
    out = apply_blocks(lines, graphics, BODY_SIZE, base_x0=71.0)

    assert len(out) == 2  # the trigger line, plus one collapsed formula
    formula = out[1]
    assert formula.block == "fraction"
    assert formula.block_parts == (
        "jurysdykcyjny krajowy podatek wyrównawczy",
        "suma kwalifikowanego dochodu",
        ".",
    )
    assert formula.text == (
        "(jurysdykcyjny krajowy podatek wyrównawczy) / "
        "(suma kwalifikowanego dochodu)."
    )
    assert formula.x0 == 71.0  # a continuation line's own column, not the bar's


def test_fraction_with_multiline_numerator_and_denominator():
    """art. 14 (s. 28): three lines above the bar, three below, no tail."""
    lines = [
        body_line(479.1, 96.5, 467.6, "Art. 14. ... według wzoru:"),
        math_line(519.9, 169.9, 364.1, "jurysdykcyjny globalny podatek wyrównawczy"),
        math_line(530.4, 176.8, 359.1, "kwalifikowany dochód nisko opodatkowanej"),
        math_line(541.0, 153.5, 380.5, "jednostki składowej"),
        body_line(544.7, 385.5, 388.5, "."),
        math_line(551.3, 201.1, 332.9, "suma kwalifikowanego dochodu"),
        math_line(561.9, 150.3, 385.6, "wszystkich nisko opodatkowanych jednostek"),
        math_line(572.4, 192.7, 343.1, "zlokalizowanych w danej jurysdykcji"),
    ]
    graphics = [bar(1, 150.3, 385.5, 550.3)]
    out = apply_blocks(lines, graphics, BODY_SIZE, base_x0=71.0)

    formula = next(ln for ln in out if ln.block == "fraction")
    numerator, denominator, tail = formula.block_parts
    assert numerator == (
        "jurysdykcyjny globalny podatek wyrównawczy kwalifikowany dochód nisko "
        "opodatkowanej jednostki składowej"
    )
    assert denominator == (
        "suma kwalifikowanego dochodu wszystkich nisko opodatkowanych jednostek "
        "zlokalizowanych w danej jurysdykcji"
    )
    assert tail == "."
    # The tail sits after the denominator, not spliced into the middle of it.
    assert formula.text.endswith(f"({denominator}){tail}")


def test_tail_after_bar_is_placed_after_the_fraction_not_inside_it():
    lines = [
        body_line(678.5, 70.9, 259.4, "... obliczoną według wzoru:"),
        math_line(730.5, 111.6, 385.9, "kwalifikowany dochód (strata)"),
        body_line(734.2, 387.6, 427.1, "∙100 %."),
        math_line(743.0, 115.6, 381.6, "kwalifikowany dochód nisko opodatkowanej"),
    ]
    graphics = [bar(1, 111.6, 385.5, 739.8)]
    out = apply_blocks(lines, graphics, BODY_SIZE, base_x0=71.0)

    formula = next(ln for ln in out if ln.block == "fraction")
    assert formula.block_parts[2] == "∙100 %."
    assert formula.text.endswith(")∙100 %.")


def test_stacked_formula_keeps_its_own_lines_but_stays_one_synthetic_line():
    lines = [
        body_line(517.1, 70.9, 467.5, "... obliczasię jurysdykcyjny ... według"),
        body_line(537.9, 70.9, 198.9, "wzoru:"),
        math_line(564.2, 124.8, 414.0, "(indywidualna stawka podatkowa) +"),
        math_line(585.3, 179.5, 361.9, "dodatkowy podatek wyrównawczy,"),
        body_line(611.5, 92.3, 121.6, "gdzie:"),
    ]
    out = apply_blocks(lines, [], BODY_SIZE, base_x0=71.0)

    assert len(out) == 4  # two prose lines, one collapsed formula, "gdzie:"
    formula = out[2]
    assert formula.block == "stacked"
    assert formula.block_parts == (
        "(indywidualna stawka podatkowa) +",
        "dodatkowy podatek wyrównawczy,",
    )
    assert formula.text == "(indywidualna stawka podatkowa) + dodatkowy podatek wyrównawczy,"
    assert out[3].text == "gdzie:"


def test_lines_with_no_formula_pass_through_unchanged():
    lines = [body_line(79.8, 96.5, 400.0, "Art. 1. Zwykłe zdanie.")]
    out = apply_blocks(lines, [], BODY_SIZE, base_x0=71.0)
    assert out == lines


def test_the_rules_of_a_ruled_table_are_not_fraction_bars():
    """The tax scale of art. 27 ust. 1 of the PIT act is a ruled table in
    10pt type.  Its row rules have the shape of a fraction bar, and the scale
    was stored as "(Podstawa obliczenia podatku Podatek wynosi w złotych) /
    (ponad do) …" with its first bracket repeated.  A rule the table's
    vertical rules meet is a border, not a bar."""
    small = dict(size=10.0)
    lines = [
        body_line(230.0, 97.0, 460.0, "według następującej skali podatkowej:"),
        PdfLine(page=1, top=255.0, x0=72.0, x1=450.0, bold=False, kind="body",
                text="Podstawa obliczenia podatku w złotych Podatek wynosi", **small),
        PdfLine(page=1, top=283.0, x0=72.0, x1=450.0, bold=False, kind="body",
                text="ponad do", **small),
        PdfLine(page=1, top=306.0, x0=72.0, x1=450.0, bold=False, kind="body",
                text="120 000 12% minus kwota zmniejszająca podatek 3600 zł", **small),
    ]
    graphics = [
        bar(1, 70.7, 453.8, 277.7, height=0.5),
        bar(1, 70.7, 453.8, 300.4, height=0.5),
        Graphic(kind="rect", page=1, x0=70.2, x1=70.7, top=250.0, bottom=277.7),
        Graphic(kind="rect", page=1, x0=453.8, x1=454.3, top=278.2, bottom=300.4),
    ]
    out = apply_blocks(lines, graphics, BODY_SIZE, base_x0=71.0)

    assert [ln.block for ln in out] == [None, None, None, None]
    assert [ln.text for ln in out] == [ln.text for ln in lines]


def test_a_table_kept_from_becoming_a_formula_is_listed_for_review():
    """Declining the fraction is itself a reading, written on the table's
    first line for the "Poprawki parsera" check."""
    lines = [
        PdfLine(page=1, top=262.0, x0=72.0, x1=450.0, bold=False, kind="body", size=10.0,
                text="Podstawa obliczenia podatku w złotych Podatek wynosi"),
        PdfLine(page=1, top=283.0, x0=72.0, x1=450.0, bold=False, kind="body", size=10.0,
                text="ponad do"),
    ]
    graphics = [
        bar(1, 70.7, 453.8, 277.7, height=0.5),
        Graphic(kind="rect", page=1, x0=70.2, x1=70.7, top=250.0, bottom=277.7),
    ]
    out = apply_blocks(lines, graphics, BODY_SIZE, base_x0=71.0)
    assert [k for k, _ in out[0].parser_notes] == ["table_not_fraction"]


def cells_line(top, x0, x1, text, cells, *, page=1, size=BODY_SIZE):
    return PdfLine(page=page, top=top, x0=x0, x1=x1, size=size, bold=False, text=text,
                   kind="body", math_font=True, cells=tuple(cells))


def excise_formula():
    """art. 30a ust. 3 of the excise act (s. 111 of the PDF), as it was measured: three
    lines in the size of the text, a bar that is as wide as the numerator, and the
    row of the equals sign cut by the gap the bar leaves into `Z =` and the rest."""
    lines = [
        body_line(410.9, 56.6, 440.7, "oblicza się według następującego wzoru:"),
        cells_line(430.4, 181.9, 237.1, "K %−3 %", [(181.9, 237.1, "K % − 3%")]),
        cells_line(439.0, 157.2, 369.8, "Z= x (S−0,5 x W) x E x 0,85",
                   [(157.2, 170.0, "Z ="), (240.0, 369.8, "x (S− 0,5xW) xE x0,85")]),
        cells_line(447.6, 199.0, 219.9, "K %", [(199.0, 219.9, "K %")]),
        body_line(466.3, 82.2, 293.4, "w którym poszczególne symbole oznaczają:"),
    ]
    return lines, [bar(1, 181.9, 237.0, 445.0)]


def test_a_fraction_inside_an_equation_reads_in_the_order_of_the_formula():
    """The three lines are all in the size of the text, so the bar is what tells the
    numerator from the middle row.  Joined top to bottom they said "K %−3 % Z= x (...)
    K %"; the formula is `Z = [K %−3 % over K %] x (...)`."""
    lines, graphics = excise_formula()
    out = apply_blocks(lines, graphics, BODY_SIZE, base_x0=71.0)

    assert len(out) == 3  # the sentence, one collapsed formula, "w którym ..."
    formula = out[1]
    assert formula.block == "equation_fraction"
    assert formula.block_parts == ("Z=", "K %−3 %", "K %", "x (S−0,5 x W) x E x 0,85")
    assert formula.text == "Z= (K %−3 %) / (K %) x (S−0,5 x W) x E x 0,85"


def test_a_row_that_runs_under_the_bar_is_not_an_equation_with_a_fraction_in_it():
    """A cell over the bar means the rule is not beside the row's words - a table's
    line, or prose a rule crosses - and the formula stays what it was read as."""
    lines, graphics = excise_formula()
    lines[2] = cells_line(439.0, 157.2, 369.8, "Z= x (S−0,5 x W) x E x 0,85",
                          [(157.2, 369.8, "Z = x (S− 0,5xW) xE x0,85")])
    out = apply_blocks(lines, graphics, BODY_SIZE, base_x0=71.0)
    assert "equation_fraction" not in [ln.block for ln in out]


def test_an_equation_whose_cells_disagree_with_its_text_is_left_alone():
    lines, graphics = excise_formula()
    lines[2] = cells_line(439.0, 157.2, 369.8, "Z= x (S−0,5 x W) x E x 0,85",
                          [(157.2, 170.0, "Z ="), (240.0, 369.8, "x (S− 0,5xW)")])
    out = apply_blocks(lines, graphics, BODY_SIZE, base_x0=71.0)
    assert "equation_fraction" not in [ln.block for ln in out]
