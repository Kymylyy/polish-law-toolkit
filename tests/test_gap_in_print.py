"""A missing number is looked for in the file itself (K11.1).

KAS art. 82 ust. 5 runs pkt 1, pkt 2a and KKS art. 137 § 2 runs pkt 2, pkt 4
because the Kancelaria left a repealed provision out of the printed text.  The
numbering checks flagged every one of them and nobody could tell which were
losses.  The file says: a marker that is printed is a loss, one that is not is a
gap in the print.
"""

from __future__ import annotations

from polish_law_toolkit.diffing import numbering_gaps
from polish_law_toolkit.diffing.model import EXPLAINED_BY_DEFAULT, NEEDS_ATTENTION
from polish_law_toolkit.verify.gaps import read_gaps_in_the_file


def point(uid, number, parent=1, page=1):
    return {"id": uid, "parent_id": parent, "unit_type": "point", "number": number,
            "number_raw": number, "label": f"pkt {number}", "citation": f"art. 82 ust. 5 pkt {number}",
            "heading": None, "intro_text": None, "text": "treść", "outro_text": None,
            "page_from": page, "ordinal": uid}


def gap_between(first, second, **kw):
    rows = [{"id": 1, "parent_id": None, "unit_type": "section", "number": "5", "number_raw": "5",
             "label": "ust. 5", "citation": "art. 82 ust. 5", "heading": None, "intro_text": None,
             "text": None, "outro_text": None, "page_from": 1, "ordinal": 1},
            point(2, first), point(3, second, **kw)]
    return rows, numbering_gaps(rows)


def test_a_point_the_file_never_printed_is_a_gap_in_the_print_not_a_loss():
    rows, findings = gap_between("1", "2a")
    assert [f.kind for f in findings] == ["numbering_gap"]
    pdf = [(1, "1) pierwszy punkt;"), (1, "2a) punkt wstawiony nowelizacją.")]
    (read,) = read_gaps_in_the_file(findings, rows, pdf)
    assert read.kind == "gap_in_print" and "nie ma w samym PDF-ie" in read.stored_text
    assert read.kind in EXPLAINED_BY_DEFAULT and read.kind not in NEEDS_ATTENTION


def test_a_marker_the_file_does_print_makes_the_gap_a_loss_with_its_page():
    rows, findings = gap_between("1", "3", page=2)
    pdf = [(1, "1) pierwszy;"), (1, "2) drugi punkt, którego program nie zapisał;"), (2, "3) trzeci;")]
    (read,) = read_gaps_in_the_file(findings, rows, pdf)
    assert read.kind == "numbering_gap" and "oznaczenie 2 stoi na s. 1" in read.stored_text
    assert read.kind in NEEDS_ATTENTION


def test_a_marker_behind_a_bracket_counts_as_printed():
    rows, findings = gap_between("1", "3")
    pdf = [(1, "<2) nowe brzmienie punktu;")]
    (read,) = read_gaps_in_the_file(findings, rows, pdf)
    assert read.kind == "numbering_gap"


def test_a_marker_on_a_page_outside_the_stretch_is_not_evidence():
    rows, findings = gap_between("1", "3", page=1)
    pdf = [(40, "2) punkt tego samego numeru w zupełnie innym przepisie;")]
    (read,) = read_gaps_in_the_file(findings, rows, pdf)
    assert read.kind == "gap_in_print"


def test_a_finding_about_something_else_passes_through_untouched():
    rows, findings = gap_between("1", "2")
    assert read_gaps_in_the_file(findings, rows, []) == findings == []
