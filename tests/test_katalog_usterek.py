"""The catalogue of defects the review found, as a test of the checks (B7).

Every class of defect named in `docs/zadania-poprawki-kontroli.md` is put into
a fixture here, and the test asks one thing: does at least one check that does
*not* share the mechanism which caused the defect say so, and does the finding
land among the things that need a person rather than among the ones the
program explained away?  That is the rule `docs/proces-importu.md` §13 states:
a check has to be able to fail for a reason its own mechanism does not know.

Two ways of putting a defect in.  Where the defect is something the parser
does, the document handed to the parser is the injection (`document`).  Where
it is the result of one - a line cut as furniture, a footnote overwritten - the
stored rows or lines are changed after a faithful parse, the way
`test_verify.py` does it, because what the checks see is the result.

A class waiting on a task is `xfail(strict=True)` with the task's identifier in
the reason.  Strict on purpose: when the task lands the test starts passing,
strict makes that a failure, and the mark has to come off in the same commit
that fixes the defect.
"""

from __future__ import annotations

import copy
import json

import pytest

from conftest import FIXTURES
from helpers.acts import META
from polish_law_toolkit.db import Database
from polish_law_toolkit.parsing import build_tree
from polish_law_toolkit.pdf import extract_document
from polish_law_toolkit.verify import verify_text
from polish_law_toolkit.verify.independent import independent_reading
from test_verify import document, _store

BASE = [
    (97, "Art. 1. 1. Ustawa reguluje opodatkowanie dochodów osób prawnych."),
    (97, "2. Zwalnia się od podatku:"),
    (71, "1) dochody z gospodarki leśnej;"),
    (71, "2) dochody rolnicze;"),
    (71, "3) dochody z pracy."),
]


def imported(tmp_path, spec=BASE, inject=None, **kwargs):
    """The report for `spec` read by the real parser, then `inject`-ed."""
    doc = document(spec)
    db, rows, lines, doc = next(_store(tmp_path, doc))
    if inject is not None:
        rows, lines = inject(rows, lines) or (rows, lines)
    return verify_text(doc, rows, stats={}, source_lines=lines, **kwargs)


def row(rows, citation):
    return next(r for r in rows if r["citation"] == citation)


def line(lines, prefix):
    return next(ln for ln in lines if ln.text.startswith(prefix))


def caught_by(report, *checks):
    """The named checks that failed, which is what 'caught' means here."""
    failing = {c.name for c in report.checks if c.applicable and not c.passed}
    return failing & set(checks)


def needs_a_person(report, *kinds):
    """The finding is among those awaiting a person, not among the explained."""
    return any(d.needs_attention for d in report.differences if d.kind in kinds)


# ------------------------------------------------------------ the text itself


def test_a_content_line_cut_as_page_furniture_is_caught(tmp_path):
    """K1, K16: 155 lines of the KKS and GloBE went this way with every check green."""
    def inject(rows, lines):
        cut = line(lines, "2) dochody")
        cut.unit_id, cut.role, cut.kind = None, "running_head", "header"
        row(rows, "art. 1 ust. 2 pkt 2")["text"] = ""

    report = imported(tmp_path, inject=inject, page_count=100)
    assert caught_by(report, "edge_text")
    assert needs_a_person(report, "edge_text")


def test_a_lost_negation_is_caught(tmp_path):
    """K2: the rule that explained 'a marker' also explained a vanished 'nie'."""
    spec = BASE[:3] + [(71, "2) dochody nie dotyczą podatników.")]

    def inject(rows, lines):
        unit = row(rows, "art. 1 ust. 2 pkt 2")
        unit["text"] = unit["text"].replace("nie ", "")

    report = imported(tmp_path, spec, inject)
    assert caught_by(report, "unit_match")
    assert needs_a_person(report, "unexplained")


def test_an_added_paragraph_is_caught(tmp_path):
    def inject(rows, lines):
        row(rows, "art. 1 ust. 2 pkt 3")["text"] += " Dopisany akapit, którego plik nie drukuje."

    report = imported(tmp_path, inject=inject)
    assert caught_by(report, "unit_match")
    assert needs_a_person(report, "unexplained")


def test_an_annex_table_taken_for_unnumbered_footnotes_is_caught(tmp_path):
    """K3: the annex header sat in a bracket, so 388 lines of a table became notes."""
    def inject(rows, lines):
        for table_line in lines[-2:]:
            table_line.unit_id, table_line.role, table_line.note_number = None, "footnote", None

    report = imported(tmp_path, inject=inject)
    assert caught_by(report, "orphan_lines", "atypical_content")


def test_a_footnote_overwritten_by_another_is_caught(tmp_path):
    """K3.3, K7: footnote 5 was read as 3, so the reference [5] points at nothing."""
    def inject(rows, lines):
        rows[0]["footnote_refs"] = json.dumps([1, 5])

    report = imported(tmp_path, inject=inject, footnote_numbers=[1, 3])
    assert caught_by(report, "footnote_refs")


def test_provisions_absorbed_into_the_one_before_are_caught(tmp_path):
    """K6: a marker the numbering guard turned down leaves its text in a
    neighbour and the provision it announced never created."""
    def inject(rows, lines):
        swallowed = line(lines, "3) dochody")
        swallowed.unit_id = row(rows, "art. 1 ust. 2 pkt 2")["id"]
        swallowed.opened_ids, swallowed.role = (), "swallowed"
        return [r for r in rows if r["citation"] != "art. 1 ust. 2 pkt 3"], lines

    report = imported(tmp_path, inject=inject)
    assert caught_by(report, "swallowed_marker")
    assert needs_a_person(report, "swallowed_marker")


def test_a_new_wording_swallowed_by_the_old_one_is_caught(tmp_path):
    """K13: `<2. …>` printed after `[2. …]` is dropped into the old provision.
    Rewrite this test when N1 stores both wordings: the defect then no longer
    exists to be caught."""
    spec = [(97, "Art. 1. 1. Ustawa reguluje."), (97, "2. [Stawka wynosi 20%:]"),
            (97, "<2. Stawka wynosi 19%:>"), (97, "3. Trzeci.")]
    report = imported(tmp_path, spec)
    assert caught_by(report, "swallowed_marker")
    assert needs_a_person(report, "swallowed_marker")


def test_a_cited_quotation_left_open_is_caught(tmp_path):
    """K10: an unclosed „ in a bracket silences every heading after it."""
    spec = [(97, "Art. 1. 1. Ustawa „reguluje opodatkowanie [x."),
            (97, "Art. 2. 1. Drugi artykuł."), (97, "Art. 3. 1. Trzeci artykuł.")]
    assert caught_by(imported(tmp_path, spec), "unclosed_citation")


def test_a_numeral_taken_for_a_paragraph_number_is_caught(tmp_path):
    """K11: the 18 of 'w terminie do końca 18. miesiąca' opens ust. 18."""
    def inject(rows, lines):
        row(rows, "art. 1 ust. 1")["number"] = "18"
        row(rows, "art. 1 ust. 1")["number_raw"] = "18"

    assert caught_by(imported(tmp_path, inject=inject), "section_sequence", "numbering_gap")


def test_the_tail_of_a_reference_taken_for_a_marker_is_caught(tmp_path):
    """K12, K14: `poz. 1646);` opens a line and 1646) becomes a point."""
    def inject(rows, lines):
        row(rows, "art. 1 ust. 2 pkt 3")["number"] = "1646"
        row(rows, "art. 1 ust. 2 pkt 3")["number_raw"] = "1646"

    assert caught_by(imported(tmp_path, inject=inject), "numbering_gap", "sibling_order")


def test_an_article_whose_header_sits_in_a_bracket_is_caught(tmp_path):
    """K9: Ordynacja podatkowa lost art. 86a-86o with every check green."""
    spec = [(97, "Art. 1. 1. Ustawa reguluje opodatkowanie."), (97, "2. Przepis drugi."),
            (97, "[Art. 2. 1. Pierwszy ustęp nowy."), (97, "2. Drugi ustęp.]"),
            (97, "Art. 3. 1. Trzeci.")]

    def inject(rows, lines):
        gone = {r["id"] for r in rows if r["citation"].startswith("art. 2")}
        target = row(rows, "art. 1 ust. 2")
        for ln in lines:
            if ln.unit_id in gone:
                ln.unit_id, ln.opened_ids = target["id"], ()
        target["text"] += " [Art. 2. 1. Pierwszy ustęp nowy. 2. Drugi ustęp.]"
        return [r for r in rows if r["id"] not in gone], lines

    assert caught_by(imported(tmp_path, spec, inject), "article_recount", "article_order")


# ----------------------------------------- what only a second reading can see


@pytest.fixture(scope="module")
def excerpt(tmp_path_factory):
    pdf = (FIXTURES / "gloge_excerpt.pdf").read_bytes()
    doc = extract_document(pdf)
    parsed = build_tree(doc)
    with Database(tmp_path_factory.mktemp("katalog") / "acts.sqlite3") as db:
        act_id = db.upsert_act(META)
        text_id = db.replace_text(
            act_id, text_type="U", text_type_label="tekst ujednolicony",
            file_name="f.pdf", source_url="", source_format="pdf", sha256="x" * 64,
            byte_size=len(pdf), page_count=doc.page_count, basis_note=None,
            stats=parsed.stats, warnings=[])
        db.insert_units(act_id, text_id, parsed.root)
        db.conn.commit()
        rows = [dict(r) for r in db.get_units(text_id)]
    footnotes = [{"number": f.number, "text": f.text} for f in doc.footnotes]
    margin = [getattr(m, "text", m) for m in doc.margin_notes]
    return pdf, rows, footnotes, margin


TITLE = ("Ustawa z dnia 6 listopada 2024 r. o opodatkowaniu wyrównawczym jednostek "
         "składowych grup międzynarodowych i krajowych")


def second_reading(excerpt, change):
    pdf, rows, footnotes, margin = excerpt
    rows = copy.deepcopy(rows)
    change(rows)
    return independent_reading(pdf, rows, footnotes=footnotes, margin_notes=margin, title=TITLE)


def test_a_sentence_cut_out_of_a_provision_is_found_by_the_second_reading(excerpt):
    def change(rows):
        row(rows, "art. 1 ust. 1 pkt 3")["text"] = "podatkiem."

    findings = second_reading(excerpt, change)
    assert any(f.kind == "pdf_only" and f.needs_attention for f in findings)


def test_a_margin_note_pasted_into_a_provision_is_found_by_the_second_reading(excerpt):
    """K17."""
    def change(rows):
        row(rows, "art. 1 ust. 1 pkt 1")["text"] = (
            "globalnym podatkiem Nowe brzmienie art. 82 wejdą wyrównawczym;")

    findings = second_reading(excerpt, change)
    assert any(f.kind == "program_only" and f.needs_attention for f in findings)


def test_a_print_date_left_in_a_provision_is_found_by_the_second_reading(excerpt):
    """K20: the run date at a page's edge is not part of the act."""
    def change(rows):
        row(rows, "art. 1 ust. 1 pkt 1")["text"] += " 2026-07-20"

    findings = second_reading(excerpt, change)
    assert any(f.kind == "furniture_in_text" and f.needs_attention for f in findings)


def test_a_wrongly_decoded_letter_is_found_by_the_second_reading(excerpt):
    """K15, K18: `dzia∏alnoÊci` for `działalności`, here `à` for `ą` as the 2004 VAT act has it.  The importer's own reading
    holds the wrong glyph; PDFium holds the right one and is the one that gets
    overruled, so today nothing is reported."""
    def change(rows):
        for victim in rows:
            for name in ("heading", "intro_text", "text", "outro_text"):
                if victim[name]:
                    victim[name] = victim[name].replace("ą", "à")

    findings = second_reading(excerpt, change)
    assert any(f.kind == "encoding_error" and f.needs_attention for f in findings)


# ------------------------------------------- classes added with the named defects


def test_a_footnote_torn_between_pages_is_caught_and_needs_a_person(tmp_path):
    """K7: two notes under one number - or one note torn in two - are one finding."""
    from polish_law_toolkit.diffing import SourceLine

    def inject(rows, lines):
        lines.append(SourceLine(ordinal=900, page=2, text="treść przypisu", role="footnote", note_number=1))
        lines.append(SourceLine(ordinal=901, page=9, text="inny przypis pod tym numerem", role="footnote", note_number=1))

    report = imported(tmp_path, inject=inject, footnotes=[{"number": 1, "text": "treść przypisu inny przypis pod tym numerem"}])
    assert needs_a_person(report, "footnote_split", "footnote_no_ref")


def test_a_margin_note_that_does_not_say_what_its_lines_say_is_caught(tmp_path):
    """K7.4: the stored note is somebody else's."""
    from polish_law_toolkit.diffing import SourceLine

    def inject(rows, lines):
        lines.append(SourceLine(ordinal=900, page=1, text="Nowe brzmienie ust. 1 wejdzie w życie", role="margin", note_number=1))

    report = imported(tmp_path, inject=inject, margin_notes=["Zupełnie inna nota marginesowa"])
    assert needs_a_person(report, "margin_mismatch")


def test_an_article_header_the_tree_never_opened_is_named_by_class(tmp_path):
    """K9: a header in the file with no article behind it is a finding of its own kind."""
    spec = BASE + [(97, "Zdanie konczy sie kropka.Art. 2. Drugi przepis ustawy.")]

    def inject(rows, lines):
        return [r for r in rows if r["citation"] != "art. 2"], lines

    report = imported(tmp_path, spec, inject)
    assert caught_by(report, "article_recount")
    assert needs_a_person(report, "article_missing")


def test_a_provision_that_swallowed_a_run_of_markers_is_one_finding(tmp_path):
    """K6: 109 lines of one provision - one card, with the list of what they hold."""
    from polish_law_toolkit.diffing import SourceLine

    def inject(rows, lines):
        unit = row(rows, "art. 1 ust. 2 pkt 3")
        for n in range(4):
            lines.append(SourceLine(ordinal=900 + n, page=1, text=f"{n + 4}) cudze oznaczenie", role="swallowed",
                                    unit_id=unit["id"]))
        return rows, lines

    report = imported(tmp_path, inject=inject)
    assert needs_a_person(report, "absorbed_markers")
