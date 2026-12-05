"""Footnote and margin-note defects are named one by one (K7.2, K7.4)."""

from __future__ import annotations

from polish_law_toolkit.diffing import EXPLAINED_BY_DEFAULT, SourceLine, group_of
from polish_law_toolkit.verify.notes_classes import footnote_findings, margin_note_findings


def fn_line(ordinal, page, number, text="przypis"):
    return SourceLine(ordinal=ordinal, page=page, text=text, role="footnote", note_number=number)


def unit(page, refs):
    return {"footnote_refs": refs, "page_from": page}


def kinds(found):
    return sorted(d.kind for d in found)


def test_a_missing_number_between_the_first_and_the_last_is_one_finding():
    found = footnote_findings([{"number": 1}, {"number": 3}], [unit(1, "[1]"), unit(1, "[3]")],
                              [fn_line(1, 1, 1), fn_line(2, 1, 3)])
    assert kinds(found) == ["footnote_gap"] and "nr 2" in found[0].stored_text


def test_lines_of_one_number_on_pages_that_do_not_follow_each_other_are_reported_once_with_both_pages():
    found = footnote_findings([{"number": 1}], [unit(1, "[1]")], [fn_line(1, 1, 1), fn_line(2, 5, 1)])
    assert kinds(found) == ["footnote_split"] and "1–5" in found[0].stored_text.replace("-", "–")


def test_a_note_printed_far_from_its_first_reference_is_reported_but_the_next_page_is_fine():
    assert kinds(footnote_findings([{"number": 1}], [unit(1, "[1]")], [fn_line(1, 2, 1)])) == []
    assert kinds(footnote_findings([{"number": 1}], [unit(1, "[1]")], [fn_line(1, 4, 1)])) == ["footnote_far"]


def test_a_note_with_no_reference_is_a_defect_unless_it_belongs_to_the_title():
    found = footnote_findings([{"number": 1}, {"number": 2}], [unit(1, "[2]")],
                              [fn_line(1, 1, 1), fn_line(2, 1, 2)], title_refs=[1])
    assert kinds(found) == ["footnote_title"]
    again = footnote_findings([{"number": 1}], [], [fn_line(1, 1, 1)])
    assert kinds(again) == ["footnote_no_ref"]
    assert "footnote_title" in EXPLAINED_BY_DEFAULT and "footnote_no_ref" not in EXPLAINED_BY_DEFAULT
    assert group_of("footnote_gap")[1] == "przypisy" and group_of("footnote_title")[1] == "przypisy-wyjasnione"


def margin(ordinal, number, text):
    return SourceLine(ordinal=ordinal, page=2, text=text, role="margin", note_number=number)


def test_a_margin_note_that_differs_from_its_lines_and_a_line_no_note_took_are_reported():
    lines = [margin(1, 1, "Nowe brzmienie ust. 1"), margin(2, 1, "wejdzie w życie"), margin(3, None, "luźny wiersz")]
    found = margin_note_findings(["Nowe brzmienie ust. 1 wejdzie w życie"], lines)
    assert kinds(found) == ["margin_unplaced"]
    found = margin_note_findings(["Zupełnie inna nota"], lines[:2])
    assert kinds(found) == ["margin_mismatch"]


def test_a_repeated_designation_is_a_finding_and_a_second_set_of_annexes_is_explained():
    from polish_law_toolkit.diffing import EXPLAINED_BY_DEFAULT
    from polish_law_toolkit.verify.notes_classes import repeated_designations
    rows = [{"id": 1, "path": "art_1", "unit_type": "article", "citation": "art. 1", "page_from": 1},
            {"id": 2, "path": "art_1~2", "unit_type": "article", "citation": "art. 1", "page_from": 3},
            {"id": 3, "path": "zal_1~2", "unit_type": "annex", "citation": "zał. 1", "page_from": 9}]
    found = repeated_designations(rows)
    assert sorted(d.kind for d in found) == ["repeated_annex", "repeated_designation"]
    assert "repeated_annex" in EXPLAINED_BY_DEFAULT and "repeated_designation" not in EXPLAINED_BY_DEFAULT


def test_a_footnote_line_is_explained_only_when_its_words_are_in_the_note_it_was_filed_under():
    """K3.3 (DU/2016/1947): note 3 overwritten by note 5 left page 6's lines numbered and homeless."""
    from polish_law_toolkit.diffing import orphans
    ok = SourceLine(ordinal=1, page=6, text="Zmiany rozporządzenia ogłoszono w Dz. Urz. UE", role="footnote", note_number=3)
    lost = SourceLine(ordinal=2, page=19, text="Inny przypis o zupełnie czymś innym", role="footnote", note_number=3)
    held = {3: "Zmiany rozporządzenia ogłoszono w Dz. Urz. UE L 246."}
    assert [l.ordinal for l in orphans([ok, lost], held, {})] == [2]
    assert orphans([ok, lost]) == []                      # nothing to check against: as before


def test_part_titles_under_a_division_heading_are_a_certain_reading():
    from polish_law_toolkit.diffing import EXPLAINED_BY_DEFAULT, SourceLine
    from polish_law_toolkit.verify.repairs import parser_corrections
    from types import SimpleNamespace
    line = SourceLine(ordinal=1, page=1, text="Część ogólna", role="heading_title", unit_id=1)
    found = parser_corrections(SimpleNamespace(lines=[]), [line])
    assert [d.kind for d in found] == ["heading_part_title"] and "heading_part_title" in EXPLAINED_BY_DEFAULT


def test_a_provision_that_swallowed_many_markers_is_one_finding_with_the_markers_listed():
    """K6.2: the PIT's art. 25a, 109 lines, used to be 109 cards."""
    from polish_law_toolkit.diffing import Difference
    from polish_law_toolkit.verify.notes_classes import consolidate_swallowed
    rows = [{"id": 7, "parent_id": None, "citation": "art. 25a ust. 1 pkt 6"}]
    group = [Difference(unit_id=7, page=23 + i // 40, kind="swallowed_marker", source_text=f"{n})", stored_text="x")
             for i, n in enumerate(["1a.", "2", "3", "4", "5"])]
    other = Difference(unit_id=8, page=1, kind="swallowed_marker", source_text="9)", stored_text="y")
    found = consolidate_swallowed(group + [other], rows, [])
    assert sorted(d.kind for d in found) == ["absorbed_markers", "swallowed_marker"]
    one = next(d for d in found if d.kind == "absorbed_markers")
    assert "5 wierszy" in one.stored_text and "1a.)" in one.source_text.replace(" | ", "")


def test_a_second_reference_to_a_note_does_not_count_as_a_far_first_reference():
    """K7.8: the note stands beside the first reference; a later page may refer to it again."""
    found = footnote_findings([{"number": 1}], [unit(1, "[1]"), unit(9, "[1]")], [fn_line(1, 2, 1)])
    assert kinds(found) == []


def test_a_note_line_with_no_number_and_a_short_preamble_are_orphans():
    """K3.6: small type nobody could place, and a preamble too short to be one."""
    from polish_law_toolkit.diffing import orphans
    from helpers.pdf import built, line, numbered
    unplaced = [SourceLine(ordinal=1, page=1, text="drobny druk bez numeru", role="footnote", note_number=None),
                SourceLine(ordinal=2, page=1, text="luźna nota", role="margin", note_number=None)]
    assert [l.ordinal for l in orphans(unplaced)] == [1, 2]
    _, builder = built(numbered([line(97.0, "Krótko."), line(97.0, "Art. 1. Treść.")]))
    assert "orphan" in {a.role for a in builder.assignments}


def test_every_pdf_line_with_no_record_is_a_finding_with_its_place():
    """K4.1 / K4.5: the missing line with its page and box, to open the file on."""
    from types import SimpleNamespace
    from polish_law_toolkit.verify.content import unaccounted_lines
    doc = SimpleNamespace(lines=[
        SimpleNamespace(text="zapisany", page=1, x0=1.0, bbox_y0=2.0, x1=3.0, bbox_y1=4.0),
        SimpleNamespace(text="zgubiony wiersz", page=7, x0=10.0, bbox_y0=20.0, x1=30.0, bbox_y1=40.0)])
    found = unaccounted_lines(doc, [SourceLine(ordinal=0, page=1, text="zapisany", role="text")])
    assert [(d.page, d.source_text, d.line_x0) for d in found] == [(7, "zgubiony wiersz", 10.0)]
