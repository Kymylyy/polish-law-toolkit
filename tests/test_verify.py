"""Checking a stored act against the PDF it came from.

The fixture runs the real path - a synthetic PDF document through `build_tree`,
into the database, provenance and all - so a defect can be introduced
deliberately afterwards. That is the only way to know a check would catch one.
"""

import json

import pytest

from conftest import LADDER, build, line as _line
from polish_law_toolkit.db import Database
from polish_law_toolkit.diffing import assignments_to_lines
from polish_law_toolkit.parsing import build_tree
from polish_law_toolkit.pdf.layout import PdfDocument, PdfLine
from polish_law_toolkit.verify import stored_text, verify_identity, verify_text
from polish_law_toolkit.identity.assign import assign_nodes
from polish_law_toolkit.web.app import pdf_fragment
from helpers.acts import META

#: The act as the PDF prints it: left edge and text, exactly as typeset.
SOURCE_SPEC = [
    (97, "Art. 1. 1. Ustawa reguluje opodatkowanie dochodów osób prawnych."),
    (97, "2. Zwalnia się od podatku:"),
    (71, "1) dochody z gospodarki leśnej;"),
    (71, "2) dochody rolnicze:"),
    (97, "a) z uprawy zbóż,"),
    (97, "b) z hodowli;"),
    (71, "– w zakresie określonym w odrębnych przepisach."),
]


def document(spec=SOURCE_SPEC, page_count=1) -> PdfDocument:
    lines = [
        PdfLine(page=1, top=100.0 + 20 * i, x0=x0, x1=x0 + 380, size=12.0,
                bold=False, text=text, kind="body")
        for i, (x0, text) in enumerate(spec)
    ]
    return PdfDocument(page_count=page_count, body_size=12.0, lines=lines,
                       indent_ladder=list(LADDER))


def _store(tmp_path, doc):
    """Parse, store and record provenance for one document, as an import does."""
    parsed = build_tree(doc)
    with Database(tmp_path / "acts.sqlite3") as db:
        act_id = db.upsert_act(META)
        text_id = db.replace_text(
            act_id, text_type="U", text_type_label="tekst ujednolicony",
            file_name="f.pdf", source_url="", source_format="pdf",
            sha256="x" * 64, byte_size=1, page_count=1, basis_note=None,
            stats=parsed.stats, warnings=[])
        unit_ids = db.insert_units(act_id, text_id, parsed.root)
        lines = assignments_to_lines(doc.lines, parsed.assignments, unit_ids)
        db.replace_source_lines(act_id, text_id, lines)
        db.conn.commit()
        yield db, [dict(r) for r in db.get_units(text_id)], lines, doc


@pytest.fixture
def stored(tmp_path):
    """The act parsed, stored, and its provenance recorded - as an import does."""
    yield from _store(tmp_path, document())


def report_for(stored, rows=None, lines=None, doc=None, **kwargs):
    _db, default_rows, default_lines, default_doc = stored
    return verify_text(
        doc or default_doc,
        rows if rows is not None else default_rows,
        stats=kwargs.pop("stats", {}),
        source_lines=default_lines if lines is None else lines,
        **kwargs,
    )


# --------------------------------------------------------------- happy path


def test_a_faithful_import_passes_every_check(stored):
    report = report_for(stored, footnote_numbers=[])
    assert report.passed, [c.detail for c in report.failures]
    assert {c.name for c in report.checks} == {
        "unit_match", "orphan_lines", "line_order", "coverage", "coverage_independent",
        "foreign_chars", "bracket_closure", "article_order",
        "article_recount", "unit_text", "footnote_refs", "footnote_text",
        "unique_paths", "page_ranges", "reattached", "reading_order",
        "unit_ending", "split_tail", "swallowed_marker", "numbering_gap", "section_sequence",
        "sibling_order", "chapter_opening", "line_accounting", "atypical_content",
        # Asked of every document, and passing here because this one closes
        # the quotations it opens.  A „…” left open suppresses every article
        # header after it, so "nothing to report" is worth recording rather
        # than left to be inferred from the check's absence.
        "unclosed_citation",
        # Recorded, but inapplicable: this text is not placed as a tekst
        # pierwotny, and a tekst jednolity is *supposed* to name the acts it
        # consolidates.
        "basis_note",
        # Found by the audit against an independent reading of the PDFs: a
        # margin note or heading spliced into a provision, act text dropped
        # as page furniture, and the second reading itself - recorded as not
        # asked here, since this document has no file behind it.
        "foreign_text", "edge_text", "independent_reading", "blank_page",
    }


def test_a_faithful_import_has_nothing_to_review(stored):
    """Every difference here is explained; none needs a human."""
    assert [d for d in report_for(stored).differences if d.needs_attention] == []


def test_every_line_reaches_a_unit(stored):
    _db, _rows, lines, _doc = stored
    assert all(ln.unit_id is not None for ln in lines)
    assert report_for(stored).get("orphan_lines").passed


def test_coverage_is_near_total(stored):
    assert report_for(stored).get("coverage").value > 0.99


def test_stored_text_puts_the_common_part_after_the_enumeration(stored):
    """Emitting it inline would place it before the items it applies to."""
    _db, rows, _lines, _doc = stored
    text = stored_text(rows)
    assert text.index("z hodowli;") < text.index("w zakresie określonym")


def test_stored_text_rebuilds_the_markers(stored):
    """Markers live in `unit_type`/`number`, so they must be put back."""
    _db, rows, _lines, _doc = stored
    text = stored_text(rows)
    for marker in ("Art. 1.", "2.", "1)", "a)", "–"):
        assert marker in text


# ------------------------------------------------------------ real defects


def test_text_moved_to_the_wrong_unit_is_caught(stored):
    """A whole-act diff cannot see this: the text is present and still matches."""
    _db, rows, lines, _doc = stored
    victim = next(ln for ln in lines if ln.text.startswith("a) z uprawy"))
    other = next(r for r in rows if r["citation"] == "art. 1 ust. 2 pkt 1")
    victim.unit_id = other["id"]

    report = report_for(stored, lines=lines)
    assert not report.get("unit_match").passed
    assert any(d.needs_attention for d in report.differences)


def test_a_lost_line_is_caught_as_an_orphan(stored):
    _db, _rows, lines, _doc = stored
    lines[3].unit_id = None
    lines[3].role = "text"
    check = report_for(stored, lines=lines).get("orphan_lines")
    assert not check.passed
    assert "dochody rolnicze" in check.detail


def test_a_missing_line_is_caught_by_line_order(stored):
    _db, _rows, lines, _doc = stored
    check = report_for(stored, lines=lines[:-1]).get("line_order")
    assert not check.passed
    assert "6 wierszy zapisanych, 7 w dokumencie" in check.detail


def test_duplicated_lines_are_caught_by_line_order(stored):
    _db, _rows, lines, _doc = stored
    check = report_for(stored, lines=lines + [lines[-1]]).get("line_order")
    assert not check.passed


def test_truncated_text_is_caught(stored):
    _db, rows, _lines, _doc = stored
    for row in rows:
        if row["text"]:
            row["text"] = row["text"][:5]
    report = report_for(stored, rows=rows)
    assert not report.get("coverage").passed
    assert any(d.needs_attention for d in report.differences)


def test_dangling_footnote_reference_is_caught(stored):
    _db, rows, _lines, _doc = stored
    rows[0]["footnote_refs"] = json.dumps([1, 7])
    check = report_for(stored, rows=rows, footnote_numbers=[1]).get("footnote_refs")
    assert not check.passed and "7" in check.detail


def test_duplicate_path_is_caught(stored):
    _db, rows, _lines, _doc = stored
    rows[1]["path"] = rows[2]["path"]
    check = report_for(stored, rows=rows).get("unique_paths")
    assert not check.passed and rows[2]["path"] in check.detail


def test_a_line_with_no_home_at_all_fails_line_accounting(stored):
    """Not merely unattached to a unit (`orphan_lines`) - never recorded at all.

    This is the failure mode a future change to the classifier could reproduce:
    a `kind` no role mapping recognises drops the line before it ever reaches
    `source_lines`, which `orphan_lines` cannot see because it only judges
    lines that are already there.
    """
    from polish_law_toolkit.pdf.layout import PdfLine

    _db, _rows, lines, doc = stored
    doc.lines = list(doc.lines) + [
        PdfLine(page=1, top=999.0, x0=71, x1=400, size=12.0, bold=False,
               text="wiersz bez rozliczenia", kind="body")
    ]
    check = report_for(stored, lines=lines, doc=doc).get("line_accounting")
    assert not check.passed
    assert "wiersz bez rozliczenia" in check.detail


def test_footnote_contaminated_by_a_foreign_line_fails_footnote_text(stored):
    """`footnote_refs` only asks whether a reference has an addressee.

    This catches the note itself being wrong - a line from somewhere else
    glued on by a sticky assembler, exactly how a formula's numerator used to
    end up inside whatever footnote was last open.
    """
    from polish_law_toolkit.diffing import SourceLine

    _db, _rows, lines, _doc = stored
    footnotes = [{"number": 1, "text": "właściwa treść przypisu.", "page": 1}]
    own_lines = [
        SourceLine(ordinal=100, page=1, text="właściwa treść przypisu.",
                  role="footnote", note_number=1),
        SourceLine(ordinal=101, page=1, text="doklejony wiersz wzoru",
                  role="footnote", note_number=1),
    ]
    check = report_for(stored, lines=list(lines) + own_lines,
                       footnotes=footnotes).get("footnote_text")
    assert not check.passed
    assert check.items == ["1"]


def test_footnote_number_split_onto_its_own_row_does_not_fail_footnote_text(stored):
    """The bare `N)` row `_assemble_footnotes` opens a split note with is
    provenance, not wording - it must not count against the note's own text.

    Mirrors `test_a_footnote_number_split_onto_its_own_row_still_opens_the_note`
    in `test_consolidated_gaps.py`, one layer up: that one checks the note is
    read at all; this one checks the check built to read it back does not then
    fail it for carrying its own opening number twice.
    """
    from polish_law_toolkit.diffing import SourceLine

    _db, _rows, lines, _doc = stored
    footnotes = [{"number": 1, "text": "właściwa treść przypisu.", "page": 1}]
    own_lines = [
        SourceLine(ordinal=100, page=1, text="1)", role="footnote", note_number=1),
        SourceLine(ordinal=101, page=1, text="właściwa treść przypisu.",
                  role="footnote", note_number=1),
    ]
    check = report_for(stored, lines=list(lines) + own_lines,
                       footnotes=footnotes).get("footnote_text")
    assert check.passed


def test_a_raised_index_in_a_footnote_is_the_same_text_as_the_bracketed_one(stored):
    """KPC, notes 16 and 20: the PDF line reads `398[4]`, the stored note `398⁴`.
    Squashing alone dropped the superscript and called the two different."""
    from polish_law_toolkit.diffing import SourceLine

    _db, _rows, lines, _doc = stored
    footnotes = [{"number": 1, "text": "dodany art. 398⁴ w brzmieniu", "page": 1}]
    own_lines = [SourceLine(ordinal=100, page=1, text="dodany art. 398[4] w brzmieniu",
                            role="footnote", note_number=1)]
    check = report_for(stored, lines=list(lines) + own_lines,
                       footnotes=footnotes).get("footnote_text")
    assert check.passed


def test_notice_becomes_an_atypical_finding_on_the_owning_unit(stored):
    """A `Notice` the PDF layer could not turn into prose reaches the review page."""
    from polish_law_toolkit.pdf.layout import Notice

    _db, rows, lines, doc = stored
    unit = next(r for r in rows if r["citation"] == "art. 1 ust. 2 pkt 1")
    owning_line = next(ln for ln in lines if ln.unit_id == unit["id"])
    doc.notices = [
        Notice(kind="graphic_in_text", page=1, line_index=owning_line.ordinal,
              bbox=(1.0, 2.0, 3.0, 4.0), detail="grafika w treści przepisu")
    ]
    report = report_for(stored, lines=lines, doc=doc)
    finding = next(d for d in report.differences if d.kind == "atypical")
    assert finding.unit_id == unit["id"]
    assert finding.line_x0 == 1.0
    assert not report.get("atypical_content").passed


def test_a_stray_line_of_small_print_is_left_to_orphan_lines_and_not_reported_twice(stored):
    """K21.3: one defect, one check."""
    from polish_law_toolkit.pdf.layout import Notice

    _db, rows, lines, doc = stored
    owning_line = next(ln for ln in lines if ln.unit_id is not None)
    doc.notices = [Notice(kind="stray_small_type", page=1, line_index=owning_line.ordinal,
                          bbox=(1.0, 2.0, 3.0, 4.0), detail="drobny druk bez numeru przypisu")]
    report = report_for(stored, lines=lines, doc=doc)
    assert [d for d in report.differences if d.kind == "atypical"] == []
    assert report.get("atypical_content").passed


def test_page_out_of_range_is_caught(stored):
    _db, rows, _lines, _doc = stored
    rows[0]["page_to"] = 999
    check = report_for(stored, rows=rows, page_count=405).get("page_ranges")
    assert not check.passed and rows[0]["citation"] in check.detail


def test_article_numbering_going_backwards_is_caught(stored):
    _db, rows, _lines, _doc = stored
    article = next(r for r in rows if r["unit_type"] == "article")
    extra = dict(article, id=9999, number_raw="0", label="Art. 0")
    check = report_for(stored, rows=rows + [extra]).get("article_order")
    assert not check.passed and "Art. 0" in check.detail
    assert any("Art. 0" in item for item in check.items)


def test_a_dropped_article_header_is_caught_independently_of_the_tree(stored):
    """`article_order`/`unit_match` only ever look at what the tree builder
    produced - a header it never opened a unit for is invisible to them,
    because the line is still there and its words still match wherever it
    landed. Re-matching the marker regex against the raw PDF lines is the
    one count that does not depend on the builder having got it right."""
    _db, rows, _lines, doc = stored
    extra_line = PdfLine(
        page=1, top=1000.0, x0=97, x1=97 + 380, size=12.0, bold=False,
        text="Art. 2. Przepisy stosuje się odpowiednio.", kind="body")
    doc_with_dropped_article = PdfDocument(
        page_count=doc.page_count, body_size=doc.body_size,
        lines=list(doc.lines) + [extra_line], indent_ladder=doc.indent_ladder)

    check = report_for(stored, doc=doc_with_dropped_article).get("article_recount")
    assert not check.passed
    assert "2" in check.detail
    assert check.items == ["2"]


def test_an_article_quoted_inside_an_amendment_is_not_a_missing_article(stored):
    """A nowelizacja quotes new wording for *another* act, and the builder
    deliberately opens no unit for it. Counting those headers reported the
    ustawa o opodatkowaniu wyrównawczym as missing 43 articles it never had -
    `14t…14zw`, every one of them an article it inserts into the Ordynacja
    podatkowa - which was enough to keep its tekst pierwotny off the dated versions
    altogether."""
    _db, _rows, _lines, doc = stored
    quoted = [
        (71, "w ustawie – Ordynacja podatkowa wprowadza się następujące zmiany:"),
        (97, "1) po art. 14s dodaje się art. 14t–14u w brzmieniu:"),
        (97, "„Art. 14t. § 1. Dyrektor Krajowej Informacji Skarbowej wydaje opinię."),
        (97, "Art. 14u. § 1. Opinia zawiera ocenę stanowiska wnioskodawcy.”;"),
    ]
    with_quotes = PdfDocument(
        page_count=doc.page_count, body_size=doc.body_size,
        lines=list(doc.lines) + [
            PdfLine(page=1, top=1000.0 + 20 * i, x0=x0, x1=x0 + 380, size=12.0,
                    bold=False, text=text, kind="body")
            for i, (x0, text) in enumerate(quoted)
        ],
        indent_ladder=doc.indent_ladder)

    check = report_for(stored, doc=with_quotes).get("article_recount")
    assert check.passed, check.detail


def test_a_unit_with_no_text_is_caught(stored):
    _db, rows, _lines, _doc = stored
    for row in rows:
        if row["citation"] == "art. 1 ust. 2 pkt 1":
            row["text"] = None
    check = report_for(stored, rows=rows).get("unit_text")
    assert not check.passed and "art. 1 ust. 2 pkt 1" in check.detail


# ----------------------------------------------------------------- storage


def test_report_round_trips_through_the_database(stored):
    db, _rows, _lines, _doc = stored
    act = db.get_act("DU/1992/86")
    text = db.primary_text(act["id"])
    report = report_for(stored)

    db.replace_checks(act["id"], text["id"], report)
    db.replace_diffs(act["id"], text["id"], report.differences)
    db.conn.commit()

    rows = db.get_checks(text["id"])
    assert [r["name"] for r in rows] == [c.name for c in report.checks]
    assert all(r["passed"] == 1 for r in rows), \
        [r["detail"] for r in rows if not r["passed"]]

    # Re-verifying replaces rather than accumulates.
    db.replace_checks(act["id"], text["id"], report)
    db.conn.commit()
    assert len(db.get_checks(text["id"])) == len(report.checks)

    summary = db.list_acts()[0]
    assert summary["checks_total"] == len(report.checks)
    assert summary["checks_failed"] == 0


def test_an_unverified_act_is_not_reported_as_passing(tmp_path):
    with Database(tmp_path / "acts.sqlite3") as db:
        db.upsert_act(META)
        db.conn.commit()
        assert db.list_acts()[0]["checks_total"] == 0


# ------------------------------------------------- the shape, not just the words
#
# A misfiled line is compared against the field it was misfiled into, so the
# per-unit text diff finds nothing and the coverage still reads 100%.  These
# checks ask the other question: whether the shape of what was stored can be
# right at all.


#: pkt 1's last line set flush left, exactly as the PCC act's page 10 prints it.
SLIPPED_SPEC = [
    (97, "9. Od podstawy opodatkowania odlicza się:"),
    (71, "1) kwotę wynagrodzenia pobraną przez notariusza za sporządzenie aktu"),
    (97, "notarialnego, jeżeli powoduje ona podwyższenie kapitału."),
    (71, "Zakładowego;"),
    (71, "2) opłatę sądową związaną z wpisem spółki."),
]


@pytest.fixture
def slipped(tmp_path):
    yield from _store(tmp_path, document(SLIPPED_SPEC))


def test_a_repair_that_only_continues_the_sentence_above_is_explained_not_raised(tmp_path):
    """K20.1: the same slip as the PCC's page 10 with the sentence still open and
    the word in lower case - the reading nobody disputes."""
    spec = [row if row[1] != "Zakładowego;" else (71, "zakładowego;")
            for row in SLIPPED_SPEC]
    spec[2] = (97, "notarialnego, jeżeli powoduje ona podwyższenie kapitału")
    stored = next(_store(tmp_path, document(spec)))
    report = report_for(stored)
    assert [d.kind for d in report.differences if d.kind.startswith("reattached")] == [
        "reattached_sentence"]
    assert report.get("reattached").passed


def test_a_parser_repair_is_raised_for_review(slipped):
    """The parser puts the word back, and says so rather than saying nothing."""
    report = report_for(slipped)
    repairs = [d for d in report.differences if d.kind == "reattached"]
    assert [d.source_text for d in repairs] == ["Zakładowego;"]
    assert repairs[0].needs_attention
    assert "ust. 9 pkt 1" in repairs[0].stored_text
    # Where the repair landed it, and what its indentation said before the
    # repair - a reviewer needs both to judge the reading.
    assert "wskazywało na ust. 9)" in repairs[0].stored_text
    assert repairs[0].related_unit_id is not None

    check = report.get("reattached")
    assert not check.passed and "do przeglądu" in check.detail


def test_a_repair_carries_the_line_it_was_made_on(slipped):
    """So the review page can open the PDF where the slip actually is."""
    repair = next(d for d in report_for(slipped).differences if d.kind == "reattached")
    assert repair.line_x0 is not None and repair.line_y1 is not None
    assert pdf_fragment({
        "page": repair.page, "line_y1": repair.line_y1,
        "line_x0": repair.line_x0, "source_text": repair.source_text,
    }).startswith("#page=1&zoom=")


def test_an_approved_repair_stops_failing_the_report(slipped):
    """Confirming a reading is a one-time act, not a permanent red mark."""
    repair = next(d for d in report_for(slipped).differences if d.kind == "reattached")
    assert report_for(slipped, approved={repair.fingerprint}).get("reattached").passed


def test_the_repaired_act_is_otherwise_clean(slipped):
    """The word is back in pkt 1, so nothing reads as truncated or out of order."""
    _db, rows, _lines, _doc = slipped
    pkt = next(r for r in rows if r["citation"].endswith("pkt 1"))
    assert pkt["text"].endswith("podwyższenie kapitału. Zakładowego;")
    report = report_for(slipped)
    # `section_sequence` joins it, and is right to: the fixture is art. 6 ust. 9
    # on its own, so the ustępy of that article do begin at 9.
    assert {c.name for c in report.failures} == {"reattached", "section_sequence"}


# ------------------------------------------------------------ the four detectors


def test_a_common_part_inside_its_own_enumeration_is_caught(stored):
    """Text renders after the children, so it cannot have come from between them."""
    _db, rows, lines, _doc = stored
    victim = next(ln for ln in lines if ln.text.startswith("a) z uprawy"))
    victim.unit_id = next(r for r in rows if r["citation"] == "art. 1 ust. 2")["id"]

    check = report_for(stored, lines=lines).get("reading_order")
    assert not check.passed and "art. 1 ust. 2" in check.detail


def test_a_provision_that_stops_mid_sentence_is_caught(stored):
    _db, rows, _lines, _doc = stored
    for row in rows:
        if row["citation"] == "art. 1 ust. 2 pkt 1":
            row["text"] = "dochody z gospodarki leśnej"
    check = report_for(stored, rows=rows).get("unit_ending")
    assert not check.passed and "art. 1 ust. 2 pkt 1" in check.detail


def test_an_item_hanging_on_a_conjunction_is_not_a_truncation(stored):
    """Polish drafting runs one item into the next; that is not a lost word."""
    _db, rows, _lines, _doc = stored
    for row in rows:
        if row["citation"] == "art. 1 ust. 2 pkt 1":
            row["text"] = "dochody z gospodarki leśnej albo"
    assert report_for(stored, rows=rows).get("unit_ending").passed


def test_the_last_item_of_an_enumeration_may_run_on(stored):
    """It leads into the common part, so it ends without punctuation of its own."""
    _db, rows, _lines, _doc = stored
    for row in rows:
        if row["citation"] == "art. 1 ust. 2 pkt 2 lit. b":
            row["text"] = "z hodowli"
    assert report_for(stored, rows=rows).get("unit_ending").passed


def test_a_marker_stored_as_running_text_is_caught(stored):
    """What the builder's guards do when they turn a marker down."""
    _db, _rows, lines, _doc = stored
    victim = next(ln for ln in lines if ln.text.startswith("2) dochody rolnicze"))
    victim.role = "text"
    check = report_for(stored, lines=lines).get("swallowed_marker")
    assert not check.passed and "2) dochody rolnicze" in check.detail


def test_a_wrapped_citation_is_not_a_swallowed_marker(stored):
    """A provision only starts where the one before it finished.

    "b) z hodowli;" follows a line ending in a comma, so whatever it is, it is
    not a litera that went missing - it is a sentence still running.
    """
    _db, _rows, lines, _doc = stored
    victim = next(ln for ln in lines if ln.text.startswith("b) z hodowli"))
    victim.role = "text"
    assert report_for(stored, lines=lines).get("swallowed_marker").passed


def test_a_gap_in_an_enumeration_is_caught(stored):
    """A repealed punkt keeps its number and prints "(uchylony)", so 1) 4) is a loss."""
    _db, rows, _lines, _doc = stored
    for row in rows:
        if row["citation"] == "art. 1 ust. 2 pkt 2":
            row["number"] = "4"
    report = report_for(stored, rows=rows)
    assert not report.get("numbering_gap").passed
    gap = next(d for d in report.differences if d.kind == "numbering_gap")
    assert gap.stored_text.startswith("po art. 1 ust. 2 pkt 1 następuje")


def test_a_gap_between_ustepy_reaches_the_review_page(stored):
    """The finding itself, not only the count on its card.

    A check that fails while its findings never reach `differences` links to a
    drilldown with nothing in it, cannot be approved, and comes back passing
    the moment `checks_from_diffs` recomputes it from what was stored.
    """
    _db, rows, _lines, _doc = stored
    for row in rows:
        if row["citation"] == "art. 1 ust. 2":
            row["number"] = "18"
            row["citation"] = "art. 1 ust. 18"
    report = report_for(stored, rows=rows)
    assert not report.get("section_sequence").passed
    finding = next(d for d in report.differences if d.kind == "section_sequence")
    assert finding.stored_text == "po art. 1 ust. 1 następuje art. 1 ust. 18"


# ---------------------------------------------------------------- identity
#
# `verify_identity` is a different question from every check above: not
# whether a version's wording matches its PDF, but whether its provisions are
# who the matcher says they are.  It reads `act_texts` and `version_links`
# back rather than a PDF, so these tests build a database directly instead of
# using the `stored` fixture.


def _identity_version(db, act_id, file_name, lines, valid_from):
    text_id = db.replace_text(
        act_id, text_type="U", text_type_label=f"t.j. {valid_from}",
        file_name=file_name, source_url="", source_format="pdf",
        sha256=file_name * 4, byte_size=1, page_count=1, basis_note=None,
        stats={}, warnings=[], make_primary=False,
    )
    db.insert_units(act_id, text_id, build(lines))
    db.place_version(text_id, kind="official", valid_from=valid_from)
    return text_id


def test_identity_is_inapplicable_for_a_first_version(tmp_path):
    with Database(tmp_path / "acts.sqlite3") as db:
        act_id = db.upsert_act(META)
        text_id = _identity_version(
            db, act_id, "a.pdf",
            [_line(97, "Art. 1. Ustawa reguluje opodatkowanie.")], "2010-01-01")
        assign_nodes(db, act_id, text_id, db.get_units(text_id))
        db.conn.commit()

        checks = verify_identity(db, act_id, text_id)
        identity = next(c for c in checks if c.name == "identity")
        assert not identity.applicable
        assert not identity.passed          # inapplicable, never a silent pass


def test_identity_fails_on_an_unconfirmed_pairing_and_passes_once_approved(tmp_path):
    with Database(tmp_path / "acts.sqlite3") as db:
        act_id = db.upsert_act(META)
        text_a = _identity_version(
            db, act_id, "a.pdf",
            [_line(97, "Art. 7. Zwalnia się od podatku dochody z gospodarki leśnej.")],
            "2010-01-01")
        assign_nodes(db, act_id, text_a, db.get_units(text_a))
        text_b = _identity_version(
            db, act_id, "b.pdf",
            [_line(97, "Art. 7. Minister właściwy do spraw finansów określi wzór.")],
            "2020-01-01")
        assign_nodes(db, act_id, text_b, db.get_units(text_b),
                     db.get_units(text_a), text_a)
        db.conn.commit()

        checks = verify_identity(db, act_id, text_b)
        identity = next(c for c in checks if c.name == "identity")
        assert identity.applicable
        assert not identity.passed

        fingerprint = db.get_version_links(text_b)[0]["fingerprint"]
        db.resolve_link(act_id, fingerprint, "confirmed")
        db.conn.commit()

        checks = verify_identity(db, act_id, text_b)
        assert next(c for c in checks if c.name == "identity").passed


# -------------------------------------------------------------- the basis note


def test_the_basis_note_is_only_asked_of_a_tekst_pierwotny(stored):
    """Every tekst jednolity is *supposed* to name the acts it consolidates;
    flagging that would be flagging the document for being what it is."""
    check = report_for(
        stored, basis_note="Opracowano na podstawie: t.j. Dz. U. z 2026 r. poz. 554.",
        own_eli="DU/1992/86").get("basis_note")

    assert not check.applicable
    assert check.items == []


def test_a_tekst_pierwotny_whose_note_names_later_acts_is_reported(stored):
    check = report_for(
        stored, basis_note="Opracowano na podstawie: t.j. Dz. U. z 2026 r. poz. 554.",
        own_eli="DU/1992/86", as_original=True).get("basis_note")

    assert check.applicable and not check.passed
    assert check.items == ["DU/2026/554"]
    assert "554" in check.detail


def test_a_note_naming_only_the_acts_own_address_passes(stored):
    check = report_for(
        stored, basis_note="Opracowano na podstawie: Dz.U. 1992 nr 21 poz. 86.",
        own_eli="DU/1992/86", as_original=True).get("basis_note")

    assert check.passed and check.items == []


def test_no_note_at_all_passes(stored):
    """An `O`/`I` rendition carries none - there being nothing yet to have
    based it on is exactly what a genuine tekst pierwotny looks like."""
    check = report_for(stored, own_eli="DU/1992/86", as_original=True).get("basis_note")

    assert check.passed


# ------------------------------------------------------ how a detail reads


def test_two_drops_in_article_numbering_are_counted_in_the_plural():
    """"2 spadek numeracji" was one fixed form interpolated after any count."""
    from polish_law_toolkit.verify.content import _check_article_order

    rows = [{"unit_type": "article", "number_raw": n, "label": f"Art. {n}."}
            for n in ("5", "3", "9", "2")]
    check = _check_article_order(rows)
    assert check.detail.startswith("2 spadki numeracji")


def test_coverage_is_written_with_a_decimal_comma():
    from polish_law_toolkit.verify.content import _check_coverage

    check = _check_coverage("a" * 10000, "a" * 9998)
    assert check.detail.startswith("99,98% znaków PDF-u")


def test_no_check_explanation_sends_the_reader_to_a_terminal():
    from polish_law_toolkit.verify.labels import CHECK_HELP

    for name, text in CHECK_HELP.items():
        assert "polish_law_toolkit" not in text and "`" not in text, name
    assert "provenienzja" not in CHECK_HELP["page_ranges"]


def test_a_last_item_with_no_common_part_to_run_into_is_caught(stored):
    """The last child of a parent used to be excused whatever it was, on the
    theory that it runs on into a część wspólna - even where there was none.
    The KKS lost the sanction of paragraph after paragraph to the
    page-furniture rule, each one the last of its article, and none was
    reported.  Now only an enumeration item is excused, and only when a
    common part actually follows it."""
    _db, rows, _lines, _doc = stored
    for row in rows:
        if row["citation"] == "art. 1 ust. 2":
            row["outro_text"] = None
        if row["citation"] == "art. 1 ust. 2 pkt 2 lit. b":
            row["text"] = "z hodowli"
    check = report_for(stored, rows=rows).get("unit_ending")
    assert not check.passed and "lit. b" in check.detail


def _with_common_part(rows, last_item, outro):
    """The fixture's art. 1 ust. 2, with its last item and its część wspólna set."""
    for row in rows:
        if row["citation"] == "art. 1 ust. 2 pkt 2 lit. b":
            row["text"] = last_item
        if row["citation"] == "art. 1 ust. 2":
            row["outro_text"] = outro
    return rows


def test_a_sentence_cut_between_the_last_item_and_the_common_part_is_caught(stored):
    """Art. 86a § 1 pkt 3 lit. f of the Ordynacja: the wrapped line of the last
    tiret fell back to the parent's column and was filed as its część wspólna.
    `unit_ending` excuses exactly that item, so this is the check that sees it."""
    _db, rows, _lines, _doc = stored
    rows = _with_common_part(rows, "z hodowli oraz",
                             "z handlu produktami rolnymi, o których mowa w przepisach.")
    assert report_for(stored, rows=rows).get("unit_ending").passed
    check = report_for(stored, rows=rows).get("split_tail")
    assert not check.passed and "art. 1 ust. 2 pkt 2 lit. b" in check.detail


def test_a_common_part_opening_with_a_dash_is_not_taken_for_a_cut_sentence(stored):
    _db, rows, _lines, _doc = stored
    rows = _with_common_part(rows, "z hodowli", "– w zakresie określonym w odrębnych przepisach.")
    assert report_for(stored, rows=rows).get("split_tail").passed


def test_a_common_part_following_a_finished_item_is_not_taken_for_a_cut_sentence(stored):
    """"…, podlega karze grzywny" is how a real część wspólna reads."""
    _db, rows, _lines, _doc = stored
    rows = _with_common_part(rows, "z hodowli,", "podlega zwolnieniu w całości.")
    assert report_for(stored, rows=rows).get("split_tail").passed


def test_a_faithful_import_has_no_cut_sentences(stored):
    assert report_for(stored).get("split_tail").passed


# ------------------------------------------- the parser's own corrections


def test_every_correction_the_parser_made_waits_for_a_person(stored):
    """Human in the loop: a decision the reader or the parser took on its own
    - here a repeated edge line kept, and a signature left out - is a finding
    of "Poprawki parsera", with the PDF line it was taken on, until somebody
    confirms it.  Confirming it settles the check."""
    from polish_law_toolkit.diffing import SourceLine
    from polish_law_toolkit.verify import checks_from_diffs

    _db, rows, lines, doc = stored
    doc.lines[2].parser_notes.append(("kept_at_edge", "wiersz powtarza się…"))
    signed = list(lines) + [SourceLine(ordinal=len(doc.lines), page=1,
                                       text="Prezydent Rzeczypospolitej Polskiej: A. Duda",
                                       role="signature")]
    report = report_for(stored, lines=signed)
    corrections = [d for d in report.differences
                   if d.kind in ("kept_at_edge", "signature")]
    assert sorted(d.kind for d in corrections) == ["kept_at_edge", "signature"]
    assert all(d.needs_attention for d in corrections)
    check = report.get("reattached")
    assert not check.passed and "do przeglądu" in check.detail

    as_stored = [{"unit_id": d.unit_id, "page": d.page, "kind": d.kind,
                  "source_text": d.source_text, "stored_text": d.stored_text,
                  "citation": None, "fingerprint": d.fingerprint,
                  "approved_at": "2026-09-27"} for d in corrections]
    settled = {c.name: c for c in checks_from_diffs(as_stored, len(rows))}
    assert settled["reattached"].passed
    assert "unit_match" not in settled


def test_approving_the_second_reading_does_not_touch_unit_match():
    """Its findings are the file against the text, not two wordings of one
    provision: recounted as `unit_match` they would have failed or settled
    the wrong check."""
    from polish_law_toolkit.verify import checks_from_diffs
    stored_rows = [{"unit_id": 1, "page": 1, "kind": "pdf_only",
                    "source_text": "⟦Rozdział 2⟧", "stored_text": "", "citation": "art. 1",
                    "fingerprint": "x", "approved_at": None}]
    checks = {c.name: c for c in checks_from_diffs(stored_rows, 10)}
    assert set(checks) == {"independent_reading"}
    assert not checks["independent_reading"].passed


def test_the_parsers_heading_decisions_are_read_back_from_the_line_roles():
    """Stored with the source lines, so a check run without parsing again
    still lists them."""
    from polish_law_toolkit.diffing import SourceLine
    from polish_law_toolkit.pdf.layout import PdfDocument
    from polish_law_toolkit.verify.repairs import parser_corrections

    lines = [
        SourceLine(ordinal=0, page=1, text="<Rozdział 1ca", role="heading", unit_id=7),
        SourceLine(ordinal=1, page=1, text="Część ogólna", role="heading_title", unit_id=8),
        SourceLine(ordinal=2, page=1, text="Przepisy ogólne", role="heading_title", unit_id=8),
    ]
    found = parser_corrections(PdfDocument(page_count=1, body_size=12.0), lines)
    # "Część ogólna" is a certain reading since K20.1; the numberless heading still waits.
    assert [(d.kind, d.unit_id) for d in found] == [
        ("heading_bracket", 7), ("heading_part_title", 8)]


def test_the_review_of_parser_corrections_shows_and_settles_every_kind(stored):
    """`/kontrola?kind=poprawki` - the check's drilldown - and its "zatwierdź
    wszystkie" reach every kind the check is a verdict on, not only the lines
    the parser moved; a group (`grupa:…`) reaches its own kinds."""
    from polish_law_toolkit.diffing import Difference
    db, rows, _lines, _doc = stored
    act = db.get_act("DU/1992/86")
    text = db.primary_text(act["id"])
    unit_id = rows[0]["id"]
    db.replace_diffs(act["id"], text["id"], [
        Difference(unit_id, 1, "reattached", "zakładowego;", "przeniesione"),
        Difference(unit_id, 1, "kept_at_edge", "Rozdział 2", "wiersz powtarza się…"),
        Difference(unit_id, 1, "unit_ending", "leśnej", "urwana"),
    ])
    db.conn.commit()
    shown = {r["kind"] for r in db.get_diffs(text["id"], kind="poprawki")}
    assert shown == {"reattached", "kept_at_edge"}
    # The kind "reattached" on its own is still just the lines moved: its own
    # row's "zatwierdź wszystkie" must not settle the rest of the group.
    assert {r["kind"] for r in db.get_diffs(text["id"], kind="reattached")} == {"reattached"}
    group = {r["kind"] for r in db.get_diffs(text["id"], kind="grupa:granice")}
    assert group == {"kept_at_edge"}
    db.approve_kind(act["id"], text["id"], "poprawki")
    db.conn.commit()
    settled = {r["kind"]: r["approved_at"] is not None for r in db.get_diffs(text["id"])}
    assert settled == {"reattached": True, "kept_at_edge": True, "unit_ending": False}


def test_a_printed_range_opened_as_several_units_is_listed():
    """`4h)–4j) (uchylone)` becomes three units the PDF never prints one by
    one - a reading, listed like every other."""
    from polish_law_toolkit.diffing import SourceLine
    from polish_law_toolkit.pdf.layout import PdfDocument
    from polish_law_toolkit.verify.repairs import parser_corrections

    lines = [SourceLine(ordinal=0, page=3, text="4h)–4j) (uchylone),", role="marker",
                        unit_id=11, opened_ids=(11, 12, 13))]
    found = parser_corrections(PdfDocument(page_count=3, body_size=12.0), lines)
    assert [d.kind for d in found] == ["range_expanded"]
    assert "3 osobne jednostki" in found[0].stored_text


def test_what_the_program_explains_itself_is_stored_ticked(stored):
    """Text of the PDF kept among the notes, at a page's edge or by a
    correction the parser made is shown - in its own group - already
    approved, so the review opens on what needs a person."""
    from polish_law_toolkit.diffing import Difference
    db, rows, _lines, _doc = stored
    act = db.get_act("DU/1992/86")
    text = db.primary_text(act["id"])
    unit_id = rows[0]["id"]
    db.replace_diffs(act["id"], text["id"], [
        Difference(unit_id, 1, "in_notes", "⟦wejdzie w życie z dn. 1.07.2021 r.⟧", ""),
        Difference(unit_id, 1, "furniture_in_text", "", "⟦4475 Dziennik Ustaw Nr 83⟧"),
    ])
    db.conn.commit()
    by_kind = {r["kind"]: r for r in db.get_diffs(text["id"])}
    assert by_kind["in_notes"]["approved_at"] is not None
    assert by_kind["in_notes"]["note"] == "wyjaśnione przez program"
    assert by_kind["furniture_in_text"]["approved_at"] is None


def test_an_explanation_unticked_stays_unticked_after_the_next_check(stored):
    """Unticking removes the approval; without remembering it, the next
    verification would have ticked it again and the objection been lost."""
    from polish_law_toolkit.diffing import Difference
    db, rows, _lines, _doc = stored
    act = db.get_act("DU/1992/86")
    text = db.primary_text(act["id"])
    finding = Difference(rows[0]["id"], 1, "at_page_edge", "⟦170 to BL⟧", "")
    db.replace_diffs(act["id"], text["id"], [finding])
    db.conn.commit()
    db.unapprove_diff(act["id"], finding.fingerprint)

    db.replace_diffs(act["id"], text["id"], [finding])
    db.conn.commit()
    assert db.get_diffs(text["id"])[0]["approved_at"] is None
    assert finding.fingerprint in db.rejected_fingerprints(act["id"])

    db.approve_diffs(act["id"], [finding.fingerprint], "at_page_edge")
    assert db.rejected_fingerprints(act["id"]) == set()


def test_an_explained_finding_is_not_one_waiting_for_a_person():
    """Not in `NEEDS_ATTENTION`: no "do przeglądu" badge, while the labels
    that only describe a shape keep theirs."""
    from polish_law_toolkit.diffing import EXPLAINED_BY_DEFAULT, NEEDS_ATTENTION, Difference
    explained = Difference(1, 1, "in_notes", "⟦wejdzie w życie⟧", "")
    open_one = Difference(1, 1, "table_order", "", "⟦0 324 324⟧")
    assert "in_notes" in EXPLAINED_BY_DEFAULT and "in_notes" not in NEEDS_ATTENTION
    assert "table_order" in NEEDS_ATTENTION
    assert explained.needs_attention is False and open_one.needs_attention is True


def test_a_page_of_the_act_with_no_text_layer_is_reported():
    """The first page of the ryczałt act as published in 1998 is an image
    with no text on it: its art. 1 and 2 existed for no reading at all."""
    from polish_law_toolkit.pdf.layout import PdfDocument
    from polish_law_toolkit.pdf.model import PdfLine
    from polish_law_toolkit.verify.run import _blank_pages
    lines = [PdfLine(page=p, top=100.0, x0=71.0, x1=400.0, size=10.0, bold=False,
                     text="Art. 3. Treść", kind="body") for p in (2, 3, 5)]
    doc = PdfDocument(page_count=6, body_size=10.0, lines=lines)
    doc.act_pages = {2, 3, 4}
    assert [d.page for d in _blank_pages(doc)] == [1, 4]


@pytest.mark.parametrize("header", ["[Art. 5. 1. Treść.", "<Art. 5. 1. Treść.", "< Art. 5. 1. Treść."])
def test_an_article_header_behind_a_bracket_is_counted_from_the_pdf(header):
    """The Ordynacja's art. 86a-86o stood behind `<` and `[`, and the count
    that exists to catch a header the builder lost could not see them either."""
    from polish_law_toolkit.verify.content import _check_article_recount

    doc = document([(97, "Art. 1. 1. Pierwszy."), (97, header)])
    rows = [{"unit_type": "article", "number_raw": "1"}]
    check = _check_article_recount(doc, rows)
    assert not check.passed and check.items == ["5"]


# ---------------------------------------- the guardian checks name what they found (K4, K8)


def test_every_line_with_no_home_is_listed_with_its_page_not_five_of_them(stored):
    from polish_law_toolkit.pdf.layout import PdfLine

    _db, _rows, lines, doc = stored
    doc.lines = list(doc.lines) + [
        PdfLine(page=1, top=900.0 + n, x0=71, x1=400, size=12.0, bold=False,
               text=f"wiersz bez rozliczenia numer {n}", kind="body") for n in range(8)]
    check = report_for(stored, lines=lines, doc=doc).get("line_accounting")
    assert not check.passed and len(check.items) == 8
    assert check.items[0].startswith("s. 1:") and "numer 0" in check.items[0]


def test_a_line_stored_differently_from_how_the_file_reads_today_is_named(stored):
    _db, _rows, lines, doc = stored
    lines[1].text = "2. Zwalnia się od starego podatku:"
    check = report_for(stored, lines=lines, doc=doc).get("line_accounting")
    assert not check.passed
    assert any("zapisany inaczej" in item and "starego podatku" in item for item in check.items)


def test_a_provision_whose_range_misses_a_page_of_its_own_lines_is_reported(stored):
    _db, rows, lines, _doc = stored
    unit = next(r for r in rows if r["citation"] == "art. 1 ust. 2 pkt 1")
    unit["page_from"] = unit["page_to"] = 2
    check = report_for(stored, rows=rows, lines=lines, page_count=3).get("page_ranges")
    assert not check.passed and "art. 1 ust. 2 pkt 1" in check.items


def test_a_parent_whose_range_does_not_take_in_its_children_is_reported(stored):
    _db, rows, lines, _doc = stored
    parent = next(r for r in rows if r["citation"] == "art. 1 ust. 2")
    child = next(r for r in rows if r["citation"] == "art. 1 ust. 2 pkt 1")
    child["page_from"], child["page_to"] = 1, 3
    parent["page_from"], parent["page_to"] = 1, 1
    check = report_for(stored, rows=rows, lines=lines, page_count=3).get("page_ranges")
    assert not check.passed and "art. 1 ust. 2" in check.items


def test_formulas_and_annex_tables_are_listed_for_a_look_and_do_not_fail_the_check(stored):
    """K21.4: what the importer wrote down is shown, explained, and not charged."""
    from polish_law_toolkit.diffing import EXPLAINED_BY_DEFAULT, group_of
    from polish_law_toolkit.pdf.layout import Notice

    _db, rows, lines, doc = stored
    owning_line = next(ln for ln in lines if ln.unit_id is not None)
    doc.notices = [Notice(kind="formula_block", page=1, line_index=owning_line.ordinal,
                          bbox=(1.0, 2.0, 3.0, 4.0), detail="ułamek, zwinięty do jednego wiersza: a / b"),
                   Notice(kind="annex_table", page=2, line_index=owning_line.ordinal,
                          bbox=(1.0, 2.0, 3.0, 4.0), detail="załącznik zapisany dosłownie")]
    report = report_for(stored, lines=lines, doc=doc)
    listed = [d for d in report.differences if d.kind == "atypical_listed"]
    assert len(listed) == 2 and "atypical_listed" in EXPLAINED_BY_DEFAULT
    assert group_of("atypical_listed")[1] == "do-wgladu"
    assert report.get("atypical_content").passed


def test_a_picture_in_the_body_with_no_text_over_it_does_not_pass_unnoticed():
    """K21.4: a formula set as an image has no words for any reader, so it must be named."""
    from types import SimpleNamespace
    from polish_law_toolkit.pdf.extract import _image_notices
    from polish_law_toolkit.pdf.model import Graphic

    lines = [SimpleNamespace(kind="body", page=3, top=100.0, x0=72.0, x1=500.0, ordinal=4),
             SimpleNamespace(kind="body", page=3, top=400.0, x0=72.0, x1=500.0, ordinal=5)]
    picture = Graphic("image", 3, 100.0, 300.0, 200.0, 280.0)
    speck = Graphic("image", 3, 100.0, 110.0, 200.0, 208.0)
    scan = Graphic("image", 3, 72.0, 500.0, 90.0, 120.0)           # text level with it
    found = _image_notices(lines, [picture, speck, scan])
    assert [(n.kind, n.page) for n in found] == [("graphic_without_text", 3)]
