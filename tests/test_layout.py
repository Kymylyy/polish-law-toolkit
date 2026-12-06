"""Layout stage: line assembly, classification, footnotes and de-hyphenation."""

from collections import Counter

import pytest

from conftest import FIXTURES
from polish_law_toolkit.pdf.classify import _classify
from polish_law_toolkit.pdf.extract import _footnote_floors, extract_document
from polish_law_toolkit.pdf.lines import (_cluster_chars_into_lines, _render_line,
                                find_page_furniture)
from polish_law_toolkit.pdf.model import PdfLine
from polish_law_toolkit.pdf.notes import (_assemble_footnotes, _collect_margin_notes,
                                build_vocabulary, join_wrapped)


def char(text, x0, *, size=12.0, top=100.0, font="Times"):
    """One glyph, shaped the way pdfplumber reports them."""
    height = size
    return {
        "text": text, "x0": x0, "x1": x0 + size * 0.5, "top": top,
        "bottom": top + height, "doctop": top, "size": size, "fontname": font,
    }


def run(chars, base=12.0):
    return _render_line(chars, base)


# --------------------------------------------------------------- line assembly


def test_superscript_joins_the_line_it_is_raised_above():
    # A raised glyph has a different `top`, so grouping by `top` would split it off.
    chars = [char("A", 10), char("[", 20, size=8.0, top=98.5), char("1", 25, size=8.0, top=98.5)]
    groups = _cluster_chars_into_lines(chars)
    assert len(groups) == 1


def test_next_line_starts_a_new_group():
    chars = [char("A", 10), char("B", 20, top=121.0)]
    assert len(_cluster_chars_into_lines(chars)) == 2


def test_unit_index_is_kept_footnote_reference_is_dropped():
    # "Art. 4[1]." with a footnote marker "2)" after it.
    chars = (
        [char(c, 10 + 6 * i) for i, c in enumerate("Art. 4")]
        + [char(c, 46 + 3 * i, size=8.0, top=98.5) for i, c in enumerate("[1]")]
        + [char(".", 55)]
        + [char(c, 58 + 3 * i, size=8.0, top=98.5) for i, c in enumerate("2)")]
    )
    text, refs, lead = run(chars)
    assert text == "Art. 4[1]."
    assert refs == (2,)
    assert lead is None


def test_an_index_set_as_plain_raised_digits_stays_an_index_not_part_of_the_number():
    """Some printings raise a bare `1` instead of printing the literal `[1]`;
    welded on, `art. 125` + raised `1` read as `art. 1251`."""
    chars = (
        [char(c, 10 + 6 * i) for i, c in enumerate("art. 125")]
        + [char("1", 58, size=8.0, top=98.5)]
        + [char(c, 62 + 6 * i) for i, c in enumerate(" w")]
    )
    text, refs, _lead = run(chars)
    assert text == "art. 125[1] w"
    assert refs == ()


def test_a_raised_index_carrying_a_letter_stays_an_index_too():
    """The Family Code raises `2a` whole over art. 99; welded on, art. 99²ᵃ
    read as art. 992a, and every article after it up to 112 was swallowed."""
    chars = (
        [char(c, 10 + 6 * i) for i, c in enumerate("Art. 99")]
        + [char(c, 52 + 4 * i, size=8.0, top=98.5) for i, c in enumerate("2a")]
        + [char(".", 60)]
    )
    text, refs, _lead = run(chars)
    assert text == "Art. 99[2a]."
    assert refs == ()


def test_space_set_in_the_small_face_after_an_index_is_kept():
    """"art. 477" + "[8] " + "§" - the space belongs to the raised run."""
    chars = (
        [char(c, 10 + 6 * i) for i, c in enumerate("art. 477")]
        + [char(c, 58 + 3 * i, size=8.0, top=98.5) for i, c in enumerate("[8] ")]
        + [char("§", 72)]
    )
    text, _refs, _lead = run(chars)
    assert text == "art. 477[8] §"


def test_leading_superscript_is_reported_separately():
    chars = [char(c, 10 + 4 * i, size=6.5, top=98.5) for i, c in enumerate("12)")]
    chars += [char(c, 30 + 6 * i, size=10.0) for i, c in enumerate("Zmiany")]
    _text, refs, lead = run(chars, base=10.0)
    assert lead == 12 and refs == (12,)


def test_several_adjacent_references_are_all_captured():
    chars = [char("X", 10)]
    chars += [char(c, 20 + 4 * i, size=8.0, top=98.5) for i, c in enumerate("2)3)")]
    _text, refs, _lead = run(chars)
    assert refs == (2, 3)


def test_explicit_spaces_are_trusted_over_inferred_ones():
    # Letter-spaced "U S T A W A" must not gain spaces of its own.
    chars = [char(c, 10 + 11 * i) for i, c in enumerate("USTAWA")] + [char(" ", 90)]
    text, _refs, _lead = run(chars)
    assert text == "USTAWA"


def test_spaces_are_inferred_when_the_line_has_none():
    chars = [char(c, 10 + 6 * i) for i, c in enumerate("Art.")]
    chars += [char(c, 45 + 6 * i) for i, c in enumerate("1.")]
    text, _refs, _lead = run(chars)
    assert text == "Art. 1."


# ------------------------------------------------------------------ footnotes


def fn_line(text, lead=None, page=1):
    return PdfLine(page=page, top=700, x0=71, x1=400, size=10.0, bold=False,
                   text=text, kind="footnote", lead_ref=lead)


def test_footnote_numbering_comes_from_the_superscript_not_the_text():
    """An enumeration inside a note must not be read as the next note."""
    notes, _provenance, _stray = _assemble_footnotes([
        fn_line("Niniejsza ustawa wdraża dyrektywy:", lead=1),
        fn_line("1) dyrektywy Rady 90/434/EWG;"),
        fn_line("2) dyrektywy Rady 90/435/EWG."),
        fn_line("Zmiany tekstu jednolitego ogłoszono w Dz. U. poz. 340.", lead=2),
    ])
    assert [n.number for n in notes] == [1, 2]
    assert notes[0].text.startswith("Niniejsza ustawa wdraża")
    assert "90/435/EWG" in notes[0].text


def test_a_footnote_wrapping_mid_word_is_joined_by_the_acts_own_vocabulary():
    """The body's hyphens were resolved against the act's words; a note's
    never were, because the vocabulary was counted only after the notes had
    been assembled - so the same word stood joined in a provision and as
    `uzasadnie-nie` in the note beneath it."""
    notes, _p, _s = _assemble_footnotes([
        fn_line("Zmiany wymienionej ustawy zostały ogłoszone w uzasadnie-", lead=1),
        fn_line("nie do projektu."),
    ], Counter({"uzasadnienie": 3}))
    assert notes[0].text.endswith("w uzasadnienie do projektu.")

    notes, _p, _s = _assemble_footnotes([
        fn_line("Zmiany wymienionej ustawy zostały ogłoszone w uzasadnie-", lead=1),
        fn_line("nie do projektu."),
    ])
    assert "uzasadnie-nie" in notes[0].text, "with no corpus the hyphen is kept"


def test_footnote_continued_on_the_next_page_is_stitched():
    notes, _provenance, _stray = _assemble_footnotes([
        fn_line("dyrektywy Rady w sprawie wspólnego systemu", lead=1, page=1),
        fn_line("opodatkowania spółek.", page=2),
    ])
    assert len(notes) == 1
    assert notes[0].text == "dyrektywy Rady w sprawie wspólnego systemu opodatkowania spółek."


def test_footnote_with_no_number_and_no_open_block_is_reported_not_glued():
    """A stray line 24 pages after the last note must not become part of it."""
    notes, provenance, stray = _assemble_footnotes([
        fn_line("dyrektywy Rady w sprawie wspólnego systemu", lead=1, page=1),
        fn_line("jurysdykcyjny krajowy podatek wyrównawczy", page=25),
    ])
    assert [n.text for n in notes] == ["dyrektywy Rady w sprawie wspólnego systemu"]
    assert 1 not in provenance  # the stray line got no home
    assert len(stray) == 1
    assert stray[0].kind == "stray_small_type"
    assert stray[0].line_index == 1


# ------------------------------------------------------ classification bounds


def small_line(top, *, page=1, math_font=False, x0=101.9):
    return PdfLine(page=page, top=top, x0=x0, x1=x0 + 300, size=8.5, bold=False,
                   text="x", math_font=math_font)


def test_small_line_above_the_text_block_is_not_a_footnote():
    """A formula set at 8.5pt above the page's own text is not a note about it."""
    kind = _classify(small_line(top=105.2), body_size=12.0, page_width=595.0,
                     page_height=841.9, footnote_floor=700.0)
    assert kind == "body"


def test_small_line_below_the_text_block_is_still_a_footnote():
    kind = _classify(small_line(top=705.0), body_size=12.0, page_width=595.0,
                     page_height=841.9, footnote_floor=700.0)
    assert kind == "footnote"


def test_math_font_line_is_never_a_footnote_wherever_it_sits():
    """Even below the floor - a formula that happens to run to the page bottom."""
    kind = _classify(small_line(top=705.0, math_font=True), body_size=12.0,
                     page_width=595.0, page_height=841.9, footnote_floor=700.0)
    assert kind == "body"


def test_a_repealed_note_that_ends_the_page_is_not_taken_for_a_footnote():
    """"(uchylony)" under a Dział is 10 pt; as the page's last line it lies below the floor."""
    note = PdfLine(page=48, top=464.0, x0=57.0, x1=110.0, size=10.0, bold=False, text="(uchylony)")
    kind = _classify(note, body_size=12.0, page_width=595.0, page_height=841.9, footnote_floor=438.0)
    assert kind == "body"


def test_small_type_that_only_looks_like_the_repealed_note_is_still_a_footnote():
    line = PdfLine(page=48, top=464.0, x0=57.0, x1=300.0, size=10.0, bold=False,
                   text="(uchylony) w brzmieniu nadanym ustawą")
    kind = _classify(line, body_size=12.0, page_width=595.0, page_height=841.9, footnote_floor=438.0)
    assert kind == "footnote"


# ---------------------------------------------------------- the footnote floor

PAGE_HEIGHT = 841.9


def floor_lines(*, stamp_top, pages=(1, 2, 3, 4)):
    """Four pages: body text, then footnotes, then a body-size date stamp."""
    raw = []
    for page in pages:
        raw.append((PdfLine(page=page, top=300.0, x0=71.0, x1=500.0, size=10.0,
                            bold=False, text=f"treść strony {page}"),
                    595.0, PAGE_HEIGHT))
        raw.append((PdfLine(page=page, top=700.0, x0=71.0, x1=500.0, size=9.0,
                            bold=False, text="1) przypis"),
                    595.0, PAGE_HEIGHT))
        raw.append((PdfLine(page=page, top=stamp_top, x0=480.0, x1=530.0, size=10.0,
                            bold=False, text="2024-11-21"),
                    595.0, PAGE_HEIGHT))
    return raw


def test_a_body_size_date_stamp_does_not_lower_the_footnote_floor():
    """`D20241685L.pdf` stamps `2024-11-21` at 10pt, `top=785`, on every page.

    Counted as text it dragged the floor below every real footnote and all ten
    of the act's notes were read as body - their wording spliced into whatever
    provision happened to be open, which cost the act its tekst pierwotny.
    """
    raw = floor_lines(stamp_top=785.0)
    furniture = find_page_furniture(raw)

    floors = _footnote_floors(raw, body_size=10.0, furniture=furniture)
    assert floors == {1: 300.0, 2: 300.0, 3: 300.0, 4: 300.0}
    # And with the floor where it belongs, the note below it stays a note.
    assert _classify(raw[1][0], body_size=10.0, page_width=595.0,
                     page_height=PAGE_HEIGHT, footnote_floor=floors[1]) == "footnote"


def test_a_body_size_line_that_is_not_furniture_still_sets_the_floor():
    """The stamp is excluded because it repeats, not because it sits low."""
    raw = floor_lines(stamp_top=785.0)
    raw[2][0].text = "zwykły wiersz treści"      # page 1 only, so not furniture

    floors = _footnote_floors(raw, body_size=10.0, furniture=find_page_furniture(raw))
    assert floors[1] == 785.0
    assert floors[2] == 300.0


def test_fraction_bar_is_found_and_the_running_header_rule_is_not(gloge):
    """The header carries its own thin rule on every page; it must not remain."""
    doc, _parsed = gloge
    # The fraction bar itself survives, at the site the PDF actually draws it.
    assert any(
        g.kind == "rect" and g.page == 3 and 100 < g.x0 < 105 and 430 < g.x1 < 435
        for g in doc.graphics
    )
    # The header rule repeats at the same site on every page of the source
    # file; none of those three copies survives into `doc.graphics`.
    assert not any(g.page in (1, 2, 3) and g.top < 60 and g.x0 < 75 for g in doc.graphics)


def test_margin_notes_report_which_line_fed_which_note():
    a = PdfLine(page=1, top=100.0, x0=490.0, x1=560.0, size=10.0, bold=False,
               text="Opracowano na", kind="margin")
    b = PdfLine(page=1, top=112.0, x0=490.0, x1=560.0, size=10.0, bold=False,
               text="podstawie: t.j.", kind="margin")
    notes, provenance = _collect_margin_notes([a, b])
    assert notes == ["Opracowano na podstawie: t.j."]
    assert provenance == {0: 1, 1: 1}


# -------------------------------------------------------------- de-hyphenation


def test_compound_repeating_its_hyphen_is_unambiguous():
    assert join_wrapped(["działalności badawczo-", "-rozwojowej."]) == \
        "działalności badawczo-rozwojowej."


def test_split_word_is_rejoined_when_the_act_uses_it_elsewhere():
    vocab = Counter({"uzasadnienie": 4, "oddalonego": 2})
    assert join_wrapped(["stanowiły uzasadnie-", "nie oddalonego wniosku."], vocab) == \
        "stanowiły uzasadnienie oddalonego wniosku."


def test_compound_is_kept_when_its_second_half_is_a_word_of_its_own():
    vocab = Counter({"skarbowego": 30, "urzedu": 5})
    assert join_wrapped(["naczelnika urzędu celno-", "skarbowego w terminie"], vocab) == \
        "naczelnika urzędu celno-skarbowego w terminie"


def test_split_word_whose_tail_occurs_only_here_is_rejoined():
    # "czający" appears once - contributed by this very line - so it is a fragment.
    vocab = Counter({"czający": 1, "wyciąg": 6})
    assert join_wrapped(["uzna wyciąg za niewystar-", "czający."], vocab) == \
        "uzna wyciąg za niewystarczający."


def test_hyphen_is_preserved_when_there_is_no_corpus_to_consult():
    assert join_wrapped(["Zasady techniczno-", "organizacyjne określa minister."]) == \
        "Zasady techniczno-organizacyjne określa minister."


def test_the_prefix_nie_at_the_end_of_a_line_is_rejoined_even_when_its_tail_is_a_word_of_its_own():
    """Art. 32 § 2 of the Ordynacja: "niemożliwe" occurs once, "możliwe" many times."""
    vocab = Counter({"możliwe": 9, "dokumenty": 5})
    assert join_wrapped(["przekazanie ich podatnikowi jest nie-", "możliwe."], vocab) == \
        "przekazanie ich podatnikowi jest niemożliwe."


def test_a_suspended_nie_before_a_conjunction_keeps_its_hyphen():
    vocab = Counter({"lub": 9, "małoletni": 3})
    assert join_wrapped(["osoby nie-", "lub małoletnie"], vocab) == "osoby nie-lub małoletnie"


def test_vocabulary_counts_occurrences():
    vocab = build_vocabulary([fn_line("Ustawa reguluje ustawa"), fn_line("Ustawa")])
    assert vocab["ustawa"] == 3
    assert "reguluje" in vocab


# ------------------------------------------------------- end to end on real PDFs


def test_cit_excerpt_classification(cit):
    doc, _parsed = cit
    assert doc.body_size == 12.0
    assert doc.indent_ladder[:3] == [71.0, 97.0, 120.0]
    assert doc.body_lines and doc.annex_lines
    kinds = Counter(ln.kind for ln in doc.lines)
    assert kinds["header"] >= 8          # one running header per page
    assert kinds["body"] > kinds["margin"]


def test_running_headers_are_not_body_text(cit):
    doc, _parsed = cit
    assert not any("Kancelaria Sejmu" in ln.text for ln in doc.body_lines)


def test_basis_note_is_read_from_the_margin(cit):
    doc, _parsed = cit
    assert doc.margin_notes
    assert doc.margin_notes[0].startswith("Opracowano na podstawie:")


def test_annex_zone_is_separated_from_the_body(cit):
    doc, _parsed = cit
    assert any("WYKAZ ROCZNYCH STAWEK" in ln.text for ln in doc.annex_lines)
    assert not any("WYKAZ ROCZNYCH STAWEK" in ln.text for ln in doc.body_lines)


def test_footnotes_are_recovered_whole(cit):
    doc, _parsed = cit
    first = next(f for f in doc.footnotes if f.number == 1)
    assert first.text.startswith("Niniejsza ustawa dokonuje w zakresie swojej regulacji")
    assert "90/434/EWG" in first.text


def test_scanned_or_empty_pdf_is_rejected():
    with pytest.raises(Exception):
        extract_document(b"%PDF-1.4 not really a pdf")


def test_fixture_files_exist():
    assert (FIXTURES / "cit_excerpt.pdf").exists()


def test_superscript_indices_in_text():
    from polish_law_toolkit.text import superscript_indices, to_superscript

    assert superscript_indices("art. 477[8] § 2") == "art. 477⁸ § 2"
    assert superscript_indices("art. 130[1a]") == "art. 130¹ᵃ"
    assert superscript_indices("bez indeksu") == "bez indeksu"
    assert to_superscript("1q") is None  # Unicode has no superscript q


def journal_head_lines(*, pages=(1, 2)):
    """Pages headed the way the Dziennik Ustaw's own printing heads them.

    At body size, and carrying the page number - so no two of the heads are
    the same string, which is the whole difficulty.
    """
    raw = []
    for page in pages:
        raw.append((PdfLine(page=page, top=40.0, x0=71.0, x1=500.0, size=10.0,
                            bold=False, text=f"Dziennik Ustaw – {page} – Poz. 191"),
                    595.0, PAGE_HEIGHT))
        raw.append((PdfLine(page=page, top=300.0, x0=71.0, x1=500.0, size=10.0,
                            bold=False, text=f"treść strony {page}"),
                    595.0, PAGE_HEIGHT))
    return raw


def test_a_page_numbered_running_head_is_furniture_without_repeating():
    """`D20260191L.pdf` heads every page `Dziennik Ustaw – N – Poz. 191`.

    Every one of those is a different string, so the evidence-by-repetition
    rule never gathered a case against any of them, and they are set at body
    size, so the size test had nothing to say either.  Ten provisions of the
    2026 tekst jednolity of the PCC act carried a page head in their wording -
    and each one then read as a discrepancy against the reconstruction.

    Two pages on purpose: `FURNITURE_EVIDENCE` is three, and the point is that
    this shape needs no evidence at all.
    """
    raw = journal_head_lines()
    furniture = find_page_furniture(raw)

    assert furniture == {0, 2}
    assert _classify(raw[0][0], body_size=10.0, page_width=595.0,
                     page_height=PAGE_HEIGHT, furniture=True) == "header"


def test_a_head_naming_two_positions_is_furniture_too():
    """An older issue prints several acts, and a page shared by two of them
    is headed `Poz. 85 i 86`.  Anchored on one number the shape never matched
    those pages, and every such head names a different pair, so repetition
    never caught them either: they were spliced into the open provision."""
    heads = [
        (PdfLine(page=page, top=40.0, x0=71.0, x1=500.0, size=10.0, bold=False,
                 text=text), 595.0, PAGE_HEIGHT)
        for page, text in ((1, "Dziennik Ustaw Nr 21 -368 -Poz. 85 i 86"),
                           (2, "Dziennik Ustaw Nr 21 -369 -Poz. 86, 87 i 88"))
    ]
    assert find_page_furniture(heads) == {0, 1}


def test_a_sentence_citing_the_journal_is_not_a_running_head():
    """The shape is anchored to the whole line, and only read near an edge.

    A provision citing where another act was published says `Dziennik Ustaw`
    and `Poz.` in the same breath, and dropping one of those would delete
    wording rather than furniture.
    """
    mid_page = (PdfLine(page=1, top=300.0, x0=71.0, x1=500.0, size=10.0, bold=False,
                        text="Dziennik Ustaw – 3 – Poz. 191"), 595.0, PAGE_HEIGHT)
    in_sentence = (PdfLine(page=1, top=40.0, x0=71.0, x1=500.0, size=10.0, bold=False,
                           text="ogłoszoną w Dziennik Ustaw pod Poz. 191 i zmienioną"),
                   595.0, PAGE_HEIGHT)

    assert find_page_furniture([mid_page, in_sentence]) == set()


# ------------------------------------------- repetition weighed by the length


def edge_line(page, text, *, top=50.0, x0=250.0):
    return (PdfLine(page=page, top=top, x0=x0, x1=x0 + 80.0, size=12.0,
                    bold=False, text=text), 595.0, PAGE_HEIGHT)


def a_long_act(pages=180, stamp="2026-03-26"):
    """A body line mid-page and a print-run stamp at the foot, on every page."""
    raw = []
    for page in range(1, pages + 1):
        raw.append(edge_line(page, f"treść strony {page}", top=300.0, x0=71.0))
        raw.append(edge_line(page, stamp, top=800.0, x0=480.0))
    return raw


def test_a_chapter_heading_opening_three_pages_of_a_long_act_is_not_furniture():
    """`Rozdział 2` opens pages 32, 71 and 124 of the GloBE act at the very
    same spot.  Three repeats used to be proof enough, and three chapters of
    the act lost their headings - their titles glued onto the article before.
    Repetition is now weighed against the act's length."""
    raw = a_long_act()
    for page in (32, 71, 124):
        raw.append(edge_line(page, "Rozdział 2", top=91.0, x0=243.5))
    furniture = find_page_furniture(raw)

    headings = {i for i, (ln, _w, _h) in enumerate(raw) if ln.text == "Rozdział 2"}
    stamps = {i for i, (ln, _w, _h) in enumerate(raw) if ln.text == "2026-03-26"}
    assert not headings & furniture
    assert stamps <= furniture


def test_a_sanction_closing_paragraphs_at_the_head_of_four_pages_is_kept():
    """The KKS lost `podlega karze grzywny za wykroczenie skarbowe.` from
    every paragraph that happened to end at the top of a page - four of them
    in one text, and with them the penalty."""
    raw = a_long_act(pages=115)
    for page in (51, 66, 67, 75):
        raw.append(edge_line(page, "podlega karze grzywny za wykroczenie skarbowe.",
                             top=91.0, x0=71.0))
    furniture = find_page_furniture(raw)
    kept = [i for i, (ln, _w, _h) in enumerate(raw) if ln.text.startswith("podlega")]
    assert not set(kept) & furniture


def test_a_short_act_still_finds_its_stamp_on_three_pages():
    """The page share must not lift the floor on a short act: a stamp on each
    of three pages is still furniture."""
    raw = a_long_act(pages=3)
    furniture = find_page_furniture(raw)
    assert {i for i, (ln, _w, _h) in enumerate(raw) if ln.text == "2026-03-26"} <= furniture


def test_the_split_off_tail_of_an_old_journal_head_is_furniture_by_its_shape():
    """`—Poz. 535`: the gutter cuts an old Dziennik Ustaw head in two, and the
    right half, on a handful of pages of a long issue, is named by its shape
    now that repetition alone no longer carries it."""
    raw = a_long_act(pages=93)
    raw.append(edge_line(6, "—Poz. 535", top=40.0, x0=44.0))
    furniture = find_page_furniture(raw)
    assert len(raw) - 1 in furniture


def test_a_repeated_edge_line_kept_as_text_is_put_before_a_person():
    """Keeping it is a judgement of the page-share rule, so it is written on
    the line for the "Poprawki parsera" check rather than taken silently."""
    raw = a_long_act()
    for page in (32, 71, 124):
        raw.append(edge_line(page, "Rozdział 2", top=91.0, x0=243.5))
    find_page_furniture(raw)
    kept = [ln for ln, _w, _h in raw if ln.text == "Rozdział 2"]
    assert all([k for k, _ in ln.parser_notes] == ["kept_at_edge"] for ln in kept)
    assert "3 z 180 stron" in kept[0].parser_notes[0][1]
    stamps = [ln for ln, _w, _h in raw if ln.text == "2026-03-26"]
    assert all(not ln.parser_notes for ln in stamps)


def test_the_print_date_moved_on_the_turned_pages_of_an_annex_is_still_furniture():
    """On the landscape pages of an annex the stamp stands elsewhere, on a
    few pages only - too few to be proof on their own, and the late PIT, CIT
    and VAT texts read "2026-09-16" into the annex it closed.  The words are
    the running head's, proven on every other page."""
    raw = a_long_act(pages=400)
    for page in range(380, 395):
        raw.append(edge_line(page, "2026-03-26", top=30.0, x0=700.0))
    furniture = find_page_furniture(raw)
    turned = {i for i, (ln, _w, _h) in enumerate(raw) if ln.text == "2026-03-26" and ln.top == 30.0}
    assert len(turned) == 15 and turned <= furniture
    assert all(not raw[i][0].parser_notes for i in turned)


def _row(text, x0, *, top, size=10.0, width=5.0, font="Times"):
    return [{"text": ch, "x0": x0 + i * width, "x1": x0 + (i + 1) * width, "top": top,
             "bottom": top + size, "doctop": top, "size": size, "fontname": font}
            for i, ch in enumerate(text)]


def _texts(groups):
    return ["".join(c["text"] for c in sorted(g, key=lambda c: c["x0"])) for g in groups]


def test_two_lines_of_a_note_are_not_interleaved_by_a_taller_line_beside_them():
    """"1.07.2021 r. (Dz." over "U. z 2020 r. poz." in the KAS's margin came
    out as "1U..0 7z. 22002210 rr.. p(Dozz.." - a 12-point body line between
    them carried the line's reference down onto the note's next line."""
    chars = (_row("1.07.2021 r. (Dz.", 492.0, top=162.7)
             + _row("Organ zawiadamia", 71.0, top=166.7, size=12.0, width=6.0)
             + _row("U. z 2020 r. poz.", 492.0, top=174.1))
    texts = _texts(_cluster_chars_into_lines(chars))
    assert any("1.07.2021 r. (Dz." in t for t in texts)
    assert "U. z 2020 r. poz." in texts


def test_one_glyph_blown_up_by_an_ocr_layer_does_not_swallow_the_next_line():
    """A single "w" the 1991 PIT's OCR set at 15.7 points widened the line so
    far that "wartość" and "ustalona" from two lines were read letter by
    letter into "swtaarltoonśać"."""
    chars = ([dict(_row("w", 177.0, top=152.9, size=15.7)[0])]
             + _row("skarbowy ustali", 326.0, top=153.1, size=8.8, width=4.5)
             + _row("ustalona w ten sposób", 391.0, top=164.1, size=8.8, width=4.5))
    texts = _texts(_cluster_chars_into_lines(chars))
    assert any(t.endswith("ustalona w ten sposób") and "ustali" not in t for t in texts)


def test_the_two_text_layers_of_a_scan_stay_one_line():
    """Helvetica and a hidden OCR font two points lower, alternating word by
    word, on one baseline: one line, the words in their order."""
    chars = (_row("osobom", 59.0, top=168.9, size=8.8, width=5.0)
             + _row("równo", 290.0, top=168.9, size=8.8, width=5.0)
             + _row("uważa się wartość", 96.0, top=170.9, size=6.7, width=4.0,
                    font="GlyphLessFont+HiddenHorzOCR"))
    texts = _texts(_cluster_chars_into_lines(chars))
    assert texts == ["osobom" + "uważa się wartość" + "równo"]


def test_a_figure_beside_a_fractions_bar_is_not_read_into_its_numerator():
    """"∙ 100 %" sits halfway down the bar and overlaps the numerator's last
    line by more than half its height - on its own baseline."""
    chars = (_row("jednostka dominująca", 100.0, top=200.0, size=10.0)
             + _row("∙ 100 %.", 420.0, top=205.6, size=10.0))
    texts = _texts(_cluster_chars_into_lines(chars))
    assert "jednostka dominująca" in texts


def test_a_percentage_set_in_body_type_beside_a_math_numerator_is_a_line_of_its_own():
    """Art. 15 ust. 2 of the global minimum tax act: the numerator is 8.5 pt
    CambriaMath and "∙ 100 %." is 12 pt Times level with the bar, to its right.
    It overlapped the numerator's last line by more than half its height, was
    clustered into it, and the formula read with the percentage inside the
    numerator."""
    chars = (_row("posiadanym przez właścicieli", 120.0, top=731.0, size=8.5, width=4.0,
                  font="BCDNEE+CambriaMath")
             + _row("∙ 100 %.", 388.0, top=734.0, size=12.0, width=5.0,
                    font="BCDLEE+TimesNewRomanPSMT"))
    texts = _texts(_cluster_chars_into_lines(chars))
    assert texts == ["posiadanym przez właścicieli", "∙ 100 %."]


def test_a_footnote_mark_after_math_type_is_not_taken_for_a_formula_tail():
    """Small after large, or on the line's own baseline, is not a tail."""
    chars = (_row("wzór", 120.0, top=731.0, size=8.5, width=4.0, font="CambriaMath")
             + _row("1)", 140.0, top=731.0, size=6.0, width=3.0, font="Times"))
    assert len(_cluster_chars_into_lines(chars)) == 1


def test_a_print_date_at_the_edge_is_furniture_even_on_a_minority_of_pages():
    """The 2017 ryczałt stamps `03.12.2018` on 43 of 152 pages - 28%, under the
    page share - and it stayed in the text of whichever provision was open.  A
    line that is only a date, set in the zone at a page's edge, is the stamp
    whatever repetition says."""
    from polish_law_toolkit.pdf.layout import PdfLine

    width, height = 595.0, 842.0
    raw = [(PdfLine(page=p, top=798.0, x0=423.0, x1=480.0, size=12.0, bold=False,
                    text="03.12.2018"), width, height) for p in (5, 90)]
    raw.append((PdfLine(page=7, top=400.0, x0=71.0, x1=480.0, size=12.0, bold=False,
                        text="03.12.2018"), width, height))
    assert find_page_furniture(raw) == {0, 1}, "mid-page it is text, not furniture"


# ------------------------------------ a margin note at the page's edge (K16.2)


def note_line(top, text, *, x0=493.0):
    return PdfLine(page=1, top=top, x0=x0, x1=x0 + 90, size=8.5, bold=False, text=text)


def test_a_margin_note_that_runs_to_the_foot_of_the_page_is_still_a_note():
    """VAT 2023: the note `dn. 1.07.2024 r.` ends at the very bottom of the
    margin column and was classified as a page footer by position, so the
    words of the note never reached it - 110 of the 335 findings of `edge_text`."""
    for top, text in [(30.0, "poz. 1598)."), (810.0, "dn. 1.07.2024 r."),
                      (812.0, "(Dz. U. z 2023 r.")]:
        assert _classify(note_line(top, text), body_size=12.0, page_width=595.0,
                         page_height=841.9) == "margin", text


@pytest.mark.parametrize("text", ["12", "– 3 –", "3/50"])
def test_a_bare_page_number_in_the_same_column_is_still_furniture(text):
    kind = _classify(note_line(812.0, text), body_size=12.0, page_width=595.0,
                     page_height=841.9)
    assert kind == "footer"


def test_a_left_running_head_at_the_edge_is_still_a_header():
    kind = _classify(note_line(30.0, "Dziennik Ustaw", x0=57.0), body_size=12.0,
                     page_width=595.0, page_height=841.9)
    assert kind == "header"


def test_a_soft_hyphen_ending_a_line_joins_the_word_and_leaves_no_invisible_character():
    from polish_law_toolkit.pdf.notes import join_wrapped

    joined = join_wrapped(["prowadzi księ\u00ad", "gi przychodów", "i rozcho\u00addów"])
    assert joined == "prowadzi księgi przychodów i rozchodów"
    assert "\u00ad" not in joined


def test_column_numbers_repeated_at_the_top_of_pages_are_a_certain_case_not_a_doubt():
    """K20.1: "1 2 3 4" over a table is certainly not a running head, so the note it
    leaves is the explained kind and not one more thing for a person to judge."""
    raw = a_long_act()
    for page in (32, 71, 124):
        raw.append(edge_line(page, "1 2 3 4 5", top=91.0, x0=243.5))
    find_page_furniture(raw)
    kept = [ln for ln, _w, _h in raw if ln.text == "1 2 3 4 5"]
    assert all([k for k, _ in ln.parser_notes] == ["kept_column_numbers"] for ln in kept)


def test_a_raised_footnote_mark_over_a_larger_heading_stays_on_the_headings_line():
    """`Podatnicy, płatnicy i przedstawiciele podatkowi` carries `34)` raised
    above its last letter.  The mark sorts first, being higher, and was judged
    against its own 6.5 pt body: the heading's letters, centred 3.8 pt lower,
    fell outside the tolerance and the mark stood alone as a line - read as the
    label of point 34, which swallowed the articles after it."""
    from polish_law_toolkit.pdf.lines import _cluster_chars_into_lines

    def char(text, x0, top, size):
        return {"text": text, "x0": x0, "x1": x0 + size / 2, "top": top,
                "bottom": top + size, "doctop": top, "size": size}

    sup = [char("3", 395.0, 626.0, 6.5), char("4", 398.0, 626.0, 6.5),
           char(")", 401.0, 626.0, 6.5)]
    heading = [char(letter, 191.0 + 5 * i, 628.0, 10.0)
               for i, letter in enumerate("Podatnicy")]
    lines = _cluster_chars_into_lines(sup + heading)

    assert len(lines) == 1


# ------------------------------------------- raised marks and stamped rows in a note


def _with_idx(chars, start=0):
    return [dict(c, idx=start + i) for i, c in enumerate(chars)]


def test_an_index_drawn_after_its_line_is_not_cut_off_as_an_overprinted_note():
    """The pen writes "art. 406 wejdzie", jumps back and stands a small "1" beside the 406.
    That jump looks like a second text drawn over the first; the index went off as a line of
    its own, the note named art. 406 and the provision it was about, art. 406¹, had no note."""
    from polish_law_toolkit.pdf.lines import _split_overprinted

    text = _row("art. 406 wejdzie", 473.0, top=100.0)
    mark = _row("1", 473.0 + 5 * 8, top=98.0, size=6.5)
    row = _with_idx(text + mark)
    assert _split_overprinted(row) == [row]


def test_two_notes_drawn_over_each_other_are_still_split():
    from polish_law_toolkit.pdf.lines import _split_overprinted

    first = _row("Zmiana w ust. 1", 473.0, top=100.0)
    second = _row("poz. 1098).", 473.0, top=100.0)
    parts = _split_overprinted(_with_idx(first + second))
    assert len(parts) == 2


def test_a_notes_index_standing_on_the_body_line_above_goes_back_to_its_note():
    """"dodany art. 270" + a raised "1": the index sorted first and joined the 12-point body
    line above; the note's own letters were clustered with the body line below.  The index
    became a margin note of its own - the text "1" - and art. 270¹ lost its note."""
    from polish_law_toolkit.pdf.lines import _return_raised_marks_of_notes

    mark = _row("1", 540.4, top=660.4, size=6.5)
    above = _row("§ 1. Jeżeli", 62.0, top=662.0, size=12.0, width=6.0) + mark
    below = (_row("faktów lub", 85.0, top=648.0, size=12.0, width=6.0)
             + _row("dodany art. 270", 473.0, top=655.0))
    collected = [(1, above, 500.0, 12.0), (1, below, 500.0, 12.0)]
    moved = _return_raised_marks_of_notes(collected, margin_x=470.0)
    assert mark[0] not in moved[0][1] and mark[0] in moved[1][1]


def test_a_small_glyph_a_whole_line_away_is_not_taken_for_the_index_of_a_note():
    from polish_law_toolkit.pdf.lines import _return_raised_marks_of_notes

    stray = _row("3", 500.0, top=700.0, size=6.5)
    above = _row("Dział", 62.0, top=697.0, size=12.0, width=6.0) + stray
    note = _row("Dodany art. 5", 473.0, top=655.0) + _row("faktów", 85.0, top=648.0, size=12.0)
    moved = _return_raised_marks_of_notes([(1, above, 500.0, 12.0), (1, note, 500.0, 12.0)],
                                          margin_x=470.0)
    assert stray[0] in moved[0][1] and stray[0] not in moved[1][1]


def test_the_print_date_stamped_in_a_notes_first_row_does_not_split_the_note():
    """"2026-11-26 Zmiana w ust. 1," stands further left than the rest of its note, so it
    fell into another column bucket: the note came out in two halves, neither one readable."""
    stamp = PdfLine(page=17, top=100.0, x0=426.1, x1=560.0, size=10.0, bold=False,
                    text="2026-11-26 Zmiana w ust. 1,", kind="margin")
    rest = [PdfLine(page=17, top=112.0 + 12.0 * i, x0=492.7, x1=560.0, size=10.0, bold=False,
                    text=text, kind="margin")
            for i, text in enumerate(["nowe brzmienie", "pkt 2 i cz.", "wspólnej w ust. 2"])]
    notes, _ = _collect_margin_notes([stamp, *rest])
    assert notes == ["Zmiana w ust. 1, nowe brzmienie pkt 2 i cz. wspólnej w ust. 2"]
