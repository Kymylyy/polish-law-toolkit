"""Telling the act apart from what is printed around it.

Three ways a consolidated text carries material that is not the act: an
announcement in front of it, a column of amendment notes beside it, and a word
broken across a line ending that happens to look like a marker.  Each one was
found by reading real imports, and each corrupted a provision quietly.
"""

import pytest

from conftest import build, find, line
from polish_law_toolkit.pdf.extract import (_mark_front_matter, act_starts_at,
                                 position_pages, position_range)
from polish_law_toolkit.pdf.lines import (_split_columns, find_margin_column,
                                find_text_columns)
from polish_law_toolkit.pdf.model import PdfLine


def char(text, x0, size=12.0, width=6.0):
    return {"text": text, "x0": x0, "x1": x0 + width, "size": size,
            "top": 100.0, "bottom": 100.0 + size, "fontname": "Times"}


def run(text, x0, size=12.0, width=6.0):
    """A run of characters starting at `x0`, each `width` wide."""
    return [char(ch, x0 + i * width, size, width) for i, ch in enumerate(text)]


def rendered(segments):
    return ["".join(c["text"] for c in sorted(s, key=lambda c: c["x0"]))
            for s in segments]


# ------------------------------------------------------- the margin column


#: Ends at x=470, hard against the margin column - the case that failed.
BODY = run("dochodów osób praw-", 356.0)
NOTE = run("1384, Nr 199,", 473.0, size=9.0, width=4.5)


def test_a_note_beside_the_text_is_split_off_even_with_no_gap():
    """The failure that put `1384, Nr 199,` inside art. 1 of the 2000 text.

    The body line ran flush against the margin column, so the wide-gap test
    that normally separates them had nothing to see.
    """
    segments = _split_columns(BODY + NOTE, margin_x=473.0)
    assert rendered(segments) == ["dochodów osób praw-", "1384, Nr 199,"]


def test_without_a_known_column_a_flush_note_cannot_be_told_apart():
    """Why the column is worth finding: on its own, the line looks continuous."""
    assert len(_split_columns(BODY + NOTE)) == 1


def test_a_running_head_whose_page_number_crosses_the_margin_column_is_not_cut_in_the_number():
    head = run("©Kancelaria Sejmu ", 51.0, size=9.0, width=4.0) + run("s. 64/102", 471.7, size=9.0, width=4.5)
    # the column falls between the "1" and the "0" of "102": 471.7 + 7 * 4.5 = 503.2
    column = head[-2]["x0"]

    assert rendered(_split_columns(head, margin_x=column)) == [
        "©Kancelaria Sejmu s. 64/102"]


def test_a_wide_gap_still_splits_without_a_known_column():
    far = run("uwaga", 520.0, size=9.0, width=4.5)
    assert len(_split_columns(BODY + far)) == 2


def test_the_column_is_found_where_the_type_drops_in_size():
    groups = [BODY + NOTE for _ in range(6)]
    assert find_margin_column(groups, width=595.0) == 473.0


def test_one_stray_small_word_is_not_a_column():
    """A column is a habit of the page, not a single occurrence."""
    groups = [BODY + NOTE, BODY, BODY]
    assert find_margin_column(groups, width=595.0) is None


def test_a_table_set_in_one_size_is_never_cut_into_columns():
    """An annex is a table: its columns are real, and none of them is a note."""
    row = (run("Pozycja", 60.0, size=10.0)
           + run("Stawka", 300.0, size=10.0)
           + run("Symbol", 480.0, size=10.0))
    assert find_margin_column([row] * 8, width=595.0) is None
    assert len(_split_columns(row, margin_x=480.0)) == 1


# ---------------------------------------------------- the announcement first


def centred(text, page=1):
    ln = line(200.0, text, page=page, centered=True)
    return ln


def test_an_act_that_starts_at_the_top_has_no_front_matter():
    lines = [centred("USTAWA"), centred("z dnia 15 lutego 1992 r."),
             line(97.0, "Art. 1. Ustawa reguluje opodatkowanie.")]
    assert act_starts_at(lines) == 0
    assert _mark_front_matter(lines) == 0
    assert [ln.kind for ln in lines] == ["body", "body", "body"]


def test_an_announcement_before_the_act_is_set_aside():
    """The 1993 consolidation runs to twelve pages before the act begins."""
    lines = [
        line(63.0, "1. Na podstawie art. 16 ustawy z dnia 6 marca 1993 r. ogłasza się"),
        line(85.0, "Art. 29. W ustawie z dnia 16 grudnia 1972 r. wprowadza się zmiany:"),
        centred("USTAWA", page=13),
        centred("z dnia 15 lutego 1992 r.", page=13),
        line(97.0, "Art. 1. Ustawa reguluje opodatkowanie.", page=13),
    ]
    assert _mark_front_matter(lines) == 2
    assert [ln.kind for ln in lines[:2]] == ["front_matter", "front_matter"]
    assert [ln.kind for ln in lines[2:]] == ["body", "body", "body"]


def test_a_file_with_no_title_block_is_left_alone():
    """An excerpt starting mid-act must not have its opening thrown away."""
    lines = [line(97.0, "Art. 5. Podatnikami są osoby prawne.")]
    assert act_starts_at(lines) is None
    assert _mark_front_matter(lines) == 0
    assert lines[0].kind == "body"


def test_a_letter_spaced_title_still_opens_the_act():
    lines = [line(63.0, "obwieszczenie"), centred("U S T A W A")]
    assert act_starts_at(lines) == 1


# --------------------------------------------- a word broken across a line


def test_a_word_carried_over_does_not_open_a_lettered_item():
    """`(know-` / `how)` is one word, not the start of `lit. how`."""
    root = build([
        line(71.0, "7) wartość stanowiącą równowartość informacji związanych z wiedzą"),
        line(71.0, "w dziedzinie przemysłowej, handlowej lub naukowej (know-"),
        line(71.0, "how);"),
    ])
    assert find(root, "pkt 7 lit. how") is None
    assert "know-how" in find(root, "pkt 7").text.replace("- ", "-")


def test_a_marker_after_an_ordinary_line_still_opens_a_unit():
    root = build([
        line(71.0, "1) pierwsza pozycja wyliczenia;"),
        line(71.0, "2) druga pozycja wyliczenia."),
    ])
    assert find(root, "pkt 2") is not None


@pytest.mark.parametrize("tail", ["praw-", "16a-"])
def test_only_a_word_break_suppresses_the_next_marker(tail):
    root = build([
        line(97.0, f"1. Treść kończąca się na {tail}"),
        line(71.0, "1) wygląda jak pozycja wyliczenia;"),
    ])
    assert find(root, "ust. 1 pkt 1") is None


def test_a_line_ending_in_a_dash_between_words_does_not_suppress_a_marker():
    """A tiret's dash stands apart; it is not a word broken in two."""
    root = build([
        line(97.0, "1. Zwalnia się od podatku:"),
        line(71.0, "1) dochody wymienione w wykazie;"),
    ])
    assert find(root, "ust. 1 pkt 1") is not None


# ------------------------------------------------------------ annex paths


def test_two_annexes_printed_under_one_number_are_addressed_separately():
    """An act may print the annexes in force and those taking effect later.

    The 2000 consolidated text of the Corporate Income Tax Act does exactly
    that, so `Załącznik nr 1` appears twice and means two different things.
    A path is how a provision is addressed, so the two cannot share one.
    """
    from polish_law_toolkit.parsing.model import Unit

    root = Unit(unit_type="root", number="")
    for heading in ("Załącznik nr 1", "Załącznik nr 1", "Załącznik nr 2"):
        root.children.append(Unit(unit_type="annex", number="1" if "1" in heading else "2",
                                  heading=heading))
    taken: set[str] = set()
    for i, child in enumerate(root.children, start=1):
        child.ordinal = i
        child.finalise(taken=taken)
    paths = [c.path for c in root.children]
    assert len(set(paths)) == 3, "two provisions cannot share a path"
    assert paths[0] == "zal_1" and paths[1] == "zal_1~2"


def test_a_path_that_is_already_unique_is_left_alone():
    from polish_law_toolkit.parsing.model import Unit

    root = Unit(unit_type="root", number="")
    root.children = [Unit(unit_type="annex", number=str(n)) for n in (1, 2, 3)]
    taken: set[str] = set()
    for i, child in enumerate(root.children, start=1):
        child.ordinal = i
        child.finalise(taken=taken)
    assert [c.path for c in root.children] == ["zal_1", "zal_2", "zal_3"]


# ------------------------------------------------ which way the text is set


def marker_then_text(marker_x, text_x, n=60):
    """`n` provisions, each a marker line followed by its own wrapped text."""
    out = []
    for i in range(1, n + 1):
        out.append(line(marker_x, f"{i}. Treść przepisu numer {i}, która się nie mieści"))
        out.append(line(text_x, "w jednym wierszu i przechodzi do następnego."))
    return out


def test_the_modern_convention_returns_text_flush_left():
    from polish_law_toolkit.parsing.builder import markers_are_outdented

    assert not markers_are_outdented(marker_then_text(marker_x=97.0, text_x=71.0))


def test_the_older_convention_indents_text_under_the_marker():
    from polish_law_toolkit.parsing.builder import markers_are_outdented

    assert markers_are_outdented(marker_then_text(marker_x=65.0, text_x=78.0))


def test_too_few_provisions_to_judge_a_convention_assumes_the_modern_one():
    from polish_law_toolkit.parsing.builder import markers_are_outdented

    assert not markers_are_outdented(marker_then_text(65.0, 78.0, n=3))


def test_an_enumeration_survives_the_older_convention():
    """The failure that collapsed the 1993, 2000 and 2011 consolidated texts.

    The ustęp's own text is indented under its marker, so its punkty sit deeper
    still.  Taking the ustęp's content column as flush left leaves no open unit
    owning that column, and every punkt is read as running text - so the whole
    list vanishes into the provision that introduced it.
    """
    from polish_law_toolkit.parsing import build_tree
    from polish_law_toolkit.pdf.layout import PdfDocument

    # Every level's text is set one step in from its marker, and wraps there.
    lines = []
    for n in range(1, 13):
        lines.append(line(65.0, f"{n}. Amortyzacji podlegają nabyte prawa majątkowe:"))
        lines.append(line(78.0, "nadające się do gospodarczego wykorzystania w dniu"))
        for p_no in (1, 2, 3):
            lines.append(line(85.0, f"{p_no}) prawo numer {p_no} w wyliczeniu ustępu {n}:"))
            lines.append(line(99.0, "o którym mowa w odrębnych przepisach, w tym"))
            for letter in ("a", "b"):
                lines.append(line(106.0, f"{letter}) odmiana {letter} tego prawa,"))
                lines.append(line(120.0, "wraz z przysługującymi do niej uprawnieniami,"))
    doc = PdfDocument(page_count=1, body_size=12.0, lines=lines)
    parsed = build_tree(doc)

    kinds = {}
    for unit in parsed.root.walk():
        if unit is not parsed.root:
            kinds[unit.unit_type] = kinds.get(unit.unit_type, 0) + 1
    assert kinds.get("section") == 12
    assert kinds.get("point") == 36, f"punkty were not recognised: {kinds}"
    assert kinds.get("letter") == 72, f"litery were not recognised: {kinds}"

    # and they hang where they belong, rather than merely existing
    first = next(u for u in parsed.root.walk() if u.citation == "ust. 1 pkt 1")
    assert [c.number for c in first.children] == ["a", "b"]
    assert "odrębnych przepisach" in (first.intro_text or "")


def test_one_column_per_level_is_taken_from_the_markers_own_kind():
    """Geometry alone cannot separate columns that overlap; unit type can."""
    from polish_law_toolkit.parsing.builder import marker_columns

    lines = []
    for i in range(1, 15):
        lines.append(line(65.0, f"{i}. Ustęp numer {i}."))
        # punkty printed at two slightly different columns, as they really are
        lines.append(line(79.0 if i % 2 else 85.0, f"{i}) punkt numer {i},"))
        lines.append(line(106.0, f"a) litera numer {i},"))
    columns = marker_columns(lines)
    assert len(columns) == 3, f"expected one column per level, got {columns}"
    assert columns[0] < columns[1] < columns[2]


def test_a_wrapped_litera_stays_with_its_own_litera():
    """Where text is indented from its marker, a continuation sits between
    its own level's column and the next.  Rounding to the nearest column hands
    a litera's second line to the punkt above it as a *część wspólna* - which
    is both a lost sentence and an invented one.
    """
    from polish_law_toolkit.parsing import build_tree
    from polish_law_toolkit.pdf.layout import PdfDocument

    lines = []
    for n in range(1, 13):
        lines.append(line(65.0, f"{n}. Podatnikami są następujące podmioty:"))
        lines.append(line(78.0, "wymienione w załączniku do ustawy, a mianowicie:"))
        for p_no in (1, 2, 3):
            lines.append(line(85.0, f"{p_no}) spółki wymienione w punkcie {p_no}:"))
            lines.append(line(99.0, "o ile spełniają warunki określone poniżej,"))
            for letter in ("a", "b"):
                lines.append(line(106.0, f"{letter}) przeciętny kapitał zakładowy,"))
                lines.append(line(120.0, "o którym mowa w ust. 2b, nie niższy niż 250 000 zł,"))
    doc = PdfDocument(page_count=1, body_size=12.0, lines=lines)
    parsed = build_tree(doc)

    litera = next(u for u in parsed.root.walk()
                  if u.citation == "ust. 1 pkt 1 lit. a")
    assert "250 000" in (litera.text or ""), "the litera lost its second line"

    punkt = next(u for u in parsed.root.walk() if u.citation == "ust. 1 pkt 1")
    assert "250 000" not in (punkt.outro_text or ""), \
        "a litera's continuation was passed off as a część wspólna"
    assert "spełniają warunki" in (punkt.intro_text or "")


# ------------------------------------------------------- two-column issues


def _column_page(page_no, left_x=50.0, right_x=410.0, width=600.0, height=800.0):
    """One page of two clean columns of body text, for `find_text_columns`."""
    left = run("dochodów osób prawnych oraz trwałe", left_x)
    right = run("ciężary, jeżeli pozostają w związku", right_x)
    return (page_no, left + right, width, height)


def _scattered_page(page_no, width=600.0, height=800.0):
    """A page whose middle third is peppered with stray ink.

    Reproduces the real failure: something crosses the corridor - a stray
    character from a repealed provision quoted verbatim, on the file this was
    found on - so no run of empty bins in the middle third reaches
    `GUTTER_MIN`, and this page's own search comes back with nothing.
    """
    marks = [char(".", x, size=6.0, width=1.0) for x in range(192, 408, 4)]
    return (page_no, marks, width, height)


def test_a_page_whose_own_search_fails_gets_the_median_of_the_others():
    collected = [_column_page(p) for p in (1, 2, 3, 4)] + [_scattered_page(5)]
    found = find_text_columns(collected, 600.0)

    assert set(found) == {1, 2, 3, 4, 5}, "the scattered page must not be left out"
    others = [x for page, x in found.items() if page != 5]
    assert found[5] == sorted(others)[len(others) // 2]
    # Barely moves page to page on a real file (314-352); nowhere near the
    # columns' own x - if this drifted there, the fallback would be splitting
    # the wrong place rather than not splitting at all.
    assert 350.0 <= found[5] <= 470.0


def test_a_single_column_document_gets_no_split_at_all():
    """A one-column act must not have a gutter manufactured for it - see
    `GUTTER_PAGE_SHARE`.  The line has to actually cross the middle third on
    both sides, or the empty space past a short line reads as a corridor of
    its own."""
    collected = [
        (p, run("Art. 1. Ustawa reguluje opodatkowanie dochodów osób prawnych "
               "oraz fizycznych na zasadach określonych w niniejszej ustawie.", 71.0),
         600.0, 800.0)
        for p in (1, 2, 3, 4)
    ]
    assert find_text_columns(collected, 600.0) == {}


# --------------------------------------------------- Dziennik Ustaw issues


def _header(page, text):
    return PdfLine(page=page, top=40.0, x0=50.0, x1=500.0, size=9.0, bold=False,
                   text=text, kind="header")


def _body(page, text="Art. 1. Traktuje o czymś."):
    return PdfLine(page=page, top=100.0, x0=71.0, x1=400.0, size=12.0, bold=False,
                   text=text, kind="body")


def test_position_range_follows_one_position_across_a_shared_page():
    lines = [
        _header(1, "Dziennik Ustaw Nr 21 -368 -Poz. 85 i 86"), _body(1),
        _header(2, "Dziennik Ustaw Nr 21 -369 Poz. 86"), _body(2),
        _header(3, "Dziennik Ustaw Nr 21 -370 Poz. 86 i 87"), _body(3),
        _header(4, "Dziennik Ustaw Nr 21 -371 Poz. 87"), _body(4),
    ]
    assert position_range(lines, 86) == {1, 2, 3}
    assert position_range(lines, 85) == {1}
    assert position_range(lines, 87) == {3, 4}
    assert position_range(lines, 99) == set(), "a position never printed must not match everything"


def test_a_head_set_in_lower_case_still_names_its_position():
    """`JOURNAL_HEAD` reads `poz.` either way; the position reader did not,
    so a page headed that way inherited the page before it."""
    lines = [
        _header(1, "Dziennik Ustaw Nr 54 -1001 -Poz. 534"), _body(1),
        _header(2, "Dziennik Ustaw Nr 54 -1002 -poz. 535"), _body(2),
    ]
    assert position_pages(lines)[2] == {535}


def test_a_stray_line_reading_poz_n_on_a_page_with_a_running_header_is_not_a_masthead():
    """`_MASTHEAD_POSITION_RE` is for a page with no running header at all -
    a masthead page. A page that already has one and happens to carry, on a
    line of its own, the same shape a masthead has (a footnote reference
    wrapped onto its own line, say) must not add a position that page's own
    header never named."""
    lines = [
        _header(1, "Dziennik Ustaw Nr 21 -368 -Poz. 86"), _body(1),
        PdfLine(page=1, top=200.0, x0=71.0, x1=120.0, size=9.0, bold=False,
               text="Poz. 1723", kind="body"),
    ]
    assert position_pages(lines)[1] == {86}


def test_position_range_inherits_across_an_unreadable_header():
    """A page whose header cannot be read - a rule mistaken for text, a print
    gap - belongs with the page before it, the same assumption
    `_mark_front_matter` already makes about a page with no header at all."""
    lines = [
        _header(1, "Dziennik Ustaw Nr 21 -368 -Poz. 86"), _body(1),
        _header(2, "Dziennik Ustaw Nr 21"), _body(2),          # header truncated
        _header(3, "Dziennik Ustaw Nr 21 -370 Poz. 87"), _body(3),
    ]
    pages = position_pages(lines)
    assert pages[2] == {86}, "page 2 inherits page 1's positions, not none"
    assert position_range(lines, 86) == {1, 2}


def test_note_starts_a_point_apart_are_one_column():
    """The excise act starts its notes at x=492 on four lines and x=493 on
    three.  Counted apart, neither reached the evidence and no column was
    found; counted as one band, the column is there - at its leftmost x."""
    note_492 = run("ust. 6a oraz", 492.0, size=9.96, width=4.5)
    note_493 = run("art. 82 wejdą", 493.0, size=9.96, width=4.5)
    groups = [BODY + note_492] * 4 + [BODY + note_493] * 3
    assert find_margin_column(groups, width=595.0) == 492.0


def test_a_smaller_note_after_a_body_line_splits_off_without_a_known_column():
    """Art. 82 ust. 6a of the excise act read `w terminach określonychust. 6a
    oraz w przepisach`: the note sat 22pt from the last glyph - measured from
    the space after it, 21.8pt, short of the 25 the gap test wanted."""
    body = run("w terminach określonych", 330.0) + [char(" ", 468.0, width=3.0)]
    note = run("ust. 6a oraz", 492.5, size=9.96, width=4.5)
    segments = _split_columns(body + note, width=595.32)
    assert rendered(segments) == ["w terminach określonych ", "ust. 6a oraz"]


def test_a_smaller_table_cell_in_the_middle_of_the_page_stays_on_its_row():
    """The narrower gap is trusted only out in the margin: a smaller cell in
    the middle of a table row is part of that row - at the same 20pt gap
    that splits a note off out at the edge."""
    row = run("Pozycja", 60.0) + run("uwaga", 122.0, size=9.0, width=4.5)
    assert len(_split_columns(row, width=595.0)) == 1


def test_the_first_page_names_its_position_in_the_masthead():
    """An issue's first page has no running head: its masthead prints
    `Poz. 1685` on a line of its own.  Read only as a header, that page named
    no position, and the whole of it - art. 1 of the GloBE act included - was
    set aside as another act's in the O and I renditions."""
    lines = [
        _header(1, "DZIENNIK USTAW"), _header(1, "Poz. 1685"), _body(1),
        _header(2, "Dziennik Ustaw – 2 – Poz. 1685"), _body(2),
    ]
    assert position_range(lines, 1685) == {1, 2}


def test_a_note_cut_off_on_a_judgement_is_listed_and_a_plain_cut_is_not():
    """The narrow-gap rule, with no column known, is a reading to confirm; a
    note after a wide gap at a known column is routine."""
    body = run("w terminach określonych", 330.0) + [char(" ", 468.0, width=3.0)]
    note = run("ust. 6a oraz", 492.5, size=9.96, width=4.5)
    judged = []
    _split_columns(body + note, width=595.32, judged=judged)
    assert [index for index, _why in judged] == [0]

    judged = []
    far_note = run("ust. 6a oraz", 520.0, size=9.0, width=4.5)
    _split_columns(run("krótki wiersz", 71.0) + far_note, margin_x=520.0,
                   width=595.0, judged=judged)
    assert judged == []


def test_a_page_given_to_the_act_by_its_masthead_is_listed():
    from polish_law_toolkit.pdf.extract import _mark_outside_position
    lines = [
        _header(1, "Poz. 1685"), _body(1),
        _header(2, "Dziennik Ustaw – 2 – Poz. 1685"), _body(2),
        _header(3, "Dziennik Ustaw – 3 – Poz. 1686"), _body(3),
    ]
    marked, kept = _mark_outside_position(lines, 1685)
    assert kept == {1, 2}
    notes = [kind for ln in lines for kind, _ in ln.parser_notes]
    assert notes == ["masthead_page", "outside_position"]


def test_an_old_journal_head_split_by_the_gutter_is_furniture_in_both_halves():
    """"4475 Dziennik Ustaw Nr 83" and "Poz. 930", however the OCR spelled
    them, at a different spot on every scanned page: 51 of them were read
    into the KKS as published in 1999."""
    from polish_law_toolkit.pdf.lines import is_journal_half
    for half in ("4475 Dziennik Ustaw Nr 83", "Dziennik Ustaw Nr 137 -4382-", "Poz. 930",
                 "— 4476 — Poz. 930", "Dzienni k Ustaw Nr 83", ".Dziennik Ustaw Nr 43 .",
                 "Dziennik 'Ustaw Nr 43 434 Poz. 296", "Poz. 85 i 86"):
        assert is_journal_half(half), half
    for text in ("poz. 395, Nr 137, poz. 638", "ogłasza się w Dzienniku Ustaw Nr 5",
                 "Dziennik Ustaw"):
        assert not is_journal_half(text), text


def test_a_monitor_polski_head_split_by_the_gutter_is_also_a_journal_half():
    """`JOURNAL_HEAD` already knows both journals; `_JOURNAL_HALF` only knew
    the Dziennik Ustaw shape."""
    from polish_law_toolkit.pdf.lines import is_journal_half
    assert is_journal_half("Monitor Polski Nr 12 -430 -")
    assert is_journal_half("Poz. 930")  # the bare right half is shared


def test_a_citation_wrapped_onto_its_own_line_is_not_a_journal_half():
    """A citation ending "...poz. 430)" broken after the page's gutter
    normalises to the same "poz430" a real bare "Poz. 430" head half does.
    The running head's own half is always capitalised and has nothing after
    the number; a citation mid-sentence is neither."""
    from polish_law_toolkit.pdf.lines import is_journal_half
    assert not is_journal_half("poz. 430)"), "lower case, and not the head's own half"
    assert not is_journal_half("Poz. 430)"), "capitalised, but the paren still follows"
    assert not is_journal_half("poz. 430"), "lower case, as a real citation is written"
    assert is_journal_half("Poz. 430"), "capitalised with nothing after it is still a head half"


def test_a_bare_position_number_over_the_act_gives_the_page_its_position():
    """"930" over "USTAWA" is all the first page of the KKS's issue says;
    read as nothing, the page and art. 1 on it went to the position before."""
    number = PdfLine(page=1, top=416.0, x0=77.0, x1=95.0, size=10.0, bold=False,
                     text="930", kind="body")
    title = PdfLine(page=1, top=442.0, x0=313.0, x1=360.0, size=12.0, bold=True,
                    text="U S T A W A", kind="body")
    lines = [_header(1, "DZIENNIK USTAW"), _body(1), number, _body(1, "§ 4. Jeżeli…"), title,
             _header(2, "Dziennik Ustaw Nr 83 – 4474 – Poz. 930"), _body(2)]
    assert position_range(lines, 930) == {1, 2}


def test_a_bare_number_that_is_not_over_an_act_names_no_position():
    lines = [_header(1, "Dziennik Ustaw – 1 – Poz. 929"),
             PdfLine(page=1, top=300.0, x0=77.0, x1=95.0, size=10.0, bold=False,
                     text="930", kind="body"), _body(1)]
    assert position_range(lines, 930) == set()


def test_a_heading_centred_in_its_column_is_centred():
    """Measured against the page's margins, a heading centred in either column
    of an old two-column printing balanced in neither, and fourteen chapters
    of the KKS as published were read as text."""
    from polish_law_toolkit.pdf.classify import _mark_centered
    left = [PdfLine(page=1, top=100.0 + 11 * i, x0=68.0, x1=300.0, size=10.0, bold=False,
                    text="wiersz lewej szpalty", kind="body") for i in range(10)]
    right = [PdfLine(page=1, top=100.0 + 11 * i, x0=330.0, x1=562.0, size=10.0, bold=False,
                     text="wiersz prawej szpalty", kind="body") for i in range(10)]
    heading = PdfLine(page=1, top=250.0, x0=160.0, x1=208.0, size=10.0, bold=False,
                      text="Rozdział 22", kind="body")
    _mark_centered(left + right + [heading], {1: 315.0})
    assert heading.centered
    assert not any(ln.centered for ln in left + right)


def test_a_page_whose_top_spans_the_measure_still_finds_its_gutter():
    """An issue's first page: masthead and contents across the page, the
    columns below.  No corridor runs the page's height; the lower half has one."""
    width, height = 595.0, 842.0
    collected = [(1, run("DZIENNIK USTAW RZECZYPOSPOLITEJ POLSKIEJ I SPIS", 60.0), width, height)]
    for i in range(20):
        top = 450.0 + 15 * i
        row = [dict(c, top=top, bottom=top + 12) for c in run("lewa szpalta tekstu", 70.0)]
        row += [dict(c, top=top, bottom=top + 12) for c in run("prawa szpalta tekstu", 340.0)]
        collected.append((1, row, width, height))
    for page in (2, 3):
        for i in range(30):
            top = 60.0 + 20 * i
            row = [dict(c, top=top, bottom=top + 12) for c in run("lewa szpalta", 70.0)]
            row += [dict(c, top=top, bottom=top + 12) for c in run("prawa szpalta", 340.0)]
            collected.append((page, row, width, height))
    gutters = find_text_columns(collected, width)
    assert 190.0 < gutters[1] <= 340.0


# ----------------------------------- what is not a note even when cut as one


@pytest.mark.parametrize("mark", ["1)", "16)", "§"])
def test_a_lone_footnote_mark_or_paragraph_sign_beside_the_text_is_not_a_note(mark):
    """K20.2: the ryczałt's `…dochodu rocznego` + raised `16)` and the
    Ordynacja's `…uprzednio` + `§` were cut off as margin notes, because the text
    ran into the margin column and the mark is set smaller.  A note has words; a
    bare mark of a footnote or a paragraph sign belongs to the line it stands on."""
    tail = run(mark, 473.0, size=9.0, width=4.5)
    judged: list = []
    segments = _split_columns(BODY + tail, margin_x=473.0, judged=judged)
    assert len(segments) == 1 and judged == []
    assert rendered(segments)[0].endswith(mark)


def test_a_note_with_words_is_still_cut_off_beside_the_text():
    judged: list = []
    segments = _split_columns(BODY + NOTE, margin_x=473.0, judged=judged)
    assert len(segments) == 2


# ------------------------------------------- two notes printed over each other (N5b)


def stream(text, x0, idx0, top=700.0, size=10.0, width=5.5):
    return [{**char(ch, x0 + i * width, size, width), "top": top, "bottom": top + size,
             "doctop": top, "idx": idx0 + i} for i, ch in enumerate(text)]


def test_two_runs_printed_at_one_spot_are_two_lines_not_one_of_interleaved_letters():
    """Ordynacja art. 299: the end of one note, `1098).`, and the start of the
    next, `Zmiana`, sit on the same baseline and the same columns, so sorting
    by x wove them into `Z10m9i8a)n. a`.  The file draws one after the other;
    a pen that jumps back to the left is starting something new."""
    from polish_law_toolkit.pdf.lines import _cluster_chars_into_lines

    rows = _cluster_chars_into_lines(stream("1098).", 492.0, 0) + stream("Zmiana", 492.0, 6))
    assert rendered(rows) == ["1098).", "Zmiana"]


def test_a_row_whose_pen_only_moves_right_is_one_line():
    from polish_law_toolkit.pdf.lines import _cluster_chars_into_lines

    rows = _cluster_chars_into_lines(stream("Zmiana ", 492.0, 0) + stream("w art. 5", 531.0, 7))
    assert len(rows) == 1


def test_two_columns_read_one_after_the_other_that_do_not_overlap_stay_one_row():
    """The pen also jumps back between a row's cells; only an overlap is a clash."""
    from polish_law_toolkit.pdf.lines import _cluster_chars_into_lines

    rows = _cluster_chars_into_lines(stream("prawa", 300.0, 0) + stream("lewa", 60.0, 5))
    assert len(rows) == 1


# ------------------------------- a note starting on the running head's own row (N5c)


def test_the_first_words_of_a_note_set_on_the_stamps_row_are_cut_off_it():
    """The Ordynacja of 2025: `©Kancelaria Sejmu s. 1/347` and `Opracowano na`
    share the top row, in one size, so the note's opening words stayed on the
    stamp - and the note began at `podstawie:`.  Only a running head's row is
    cut at the margin column without a drop in size; a table row never is."""
    head = run("©Kancelaria Sejmu s. 1/347", 57.0, size=10.0, width=5.0)
    note = run("Opracowano na", 493.0, size=10.0, width=5.0)
    segments = _split_columns(head + note, margin_x=493.0)
    assert rendered(segments) == ["©Kancelaria Sejmu s. 1/347", "Opracowano na"]


def test_a_table_row_in_one_size_is_still_not_cut_at_the_margin_column():
    row = run("Pozycja", 60.0, size=10.0) + run("Stawka", 493.0, size=10.0)
    assert len(_split_columns(row, margin_x=493.0)) == 1


def test_a_soft_hyphen_inside_a_rendered_line_is_dropped_but_one_ending_it_is_kept():
    """The optional hyphen means a word break only at a line's end, where the
    join reads it; anywhere else it is an invisible character (B2)."""
    from polish_law_toolkit.pdf.lines import _render_line

    mid, _, _ = _render_line(run("dzia\u00adłalność", 100.0), 12.0)
    end, _, _ = _render_line(run("prowadzi księ\u00ad", 100.0), 12.0)
    assert mid == "działalność"
    assert end.endswith("\u00ad")


def test_a_title_torn_by_the_gutter_still_opens_the_act():
    """The 1998 Dziennik Ustaw sets `USTAWA` letter-spaced across the gutter of
    a two-column page; the split leaves `USTA` and `WA`, on one baseline.
    """
    left = line(284.0, "USTA", centered=True)
    left.top = 259.0
    right = line(48.0, "WA")
    right.top = 259.0
    assert act_starts_at([line(48.0, "2. Rada Ministrów"), left, right]) == 1


def test_the_tail_of_the_previous_act_in_the_other_column_is_set_aside():
    """Reading order puts the right column after the title, so the previous
    act's tail there (`Art. 7 … Prezydent`) became the middle of art. 4."""
    tail_left = line(48.0, "przez wojewodów i inne organy")
    tail_left.top = 145.0
    title = centred("USTAWA")
    title.top = 259.0
    art = line(66.0, "Art. 1. Ustawa określa obowiązki.")
    art.top = 331.0
    tail_right = line(48.0, "Art. 7. Ustawa wchodzi w życie z dniem 1 stycznia")
    tail_right.top = 71.0
    lines = [tail_left, title, art, tail_right]
    assert _mark_front_matter(lines) == 2
    assert [ln.kind for ln in lines] == ["front_matter", "body", "body", "front_matter"]
