"""The entry point that runs the checks of a version read from a PDF.

Everything above is a check; this is the running of them.  A text a module
built has no file to compare against; that module runs the structural checks
it can (`Module.fileless_checks`) and records the ones that need a file as
inapplicable rather than quietly dropping them, because a version showing a
handful of checks where another shows the lot should say why.
"""

from __future__ import annotations

from typing import Any, Collection, Iterable, Mapping, Sequence

from .. import PARSER_VERSION
from ..diffing import (EXPLAINED_BY_DEFAULT, PARSER_CORRECTIONS, Difference, SourceLine, chapter_opening, compare, detached_tails,
                       edge_text, foreign_insertions,
                       interventions, numbering_gaps, reading_order_problems,
                       section_sequence, sibling_order, swallowed_markers,
                       unterminated_units)
from ..pdf.layout import PdfDocument
from .content import (_check_article_order, _check_article_recount,
                      _check_basis_note, _check_coverage, _check_footnote_refs,
                      _check_footnote_text, _check_line_accounting,
                      _check_line_order, _check_orphan_lines,
                      _check_page_ranges,
                      _check_parser_freshness, _check_coverage_independent,
                      _check_foreign_chars, _check_bracket_closure,
                      _check_unclosed_citation, _check_unique_paths,
                      _check_unit_match, _check_unit_text,
                      _notice_differences)
from .gaps import read_gaps_in_the_file
from .independent import independent_reading
from .content import article_findings, unaccounted_lines
from .notes_classes import (consolidate_swallowed, footnote_findings, margin_note_findings,
                            repeated_designations)
from .repairs import parser_corrections
from .labels import CHECK_LABELS, NEEDS_A_PDF
from .model import Check, Report, _source, stored_text
from .structural import _check_reattached, _structural


def _blank_pages(doc: PdfDocument) -> list[Difference]:
    """Pages of the file with not one character on them - a scan with no text
    layer - within the act's pages or beside them.

    What such a page prints does not exist for any reading of the program's,
    the independent one included: the first page of the ryczałt act as
    published in 1998 is one, and its art. 1 and 2 were missing from the
    stored text with every check green.  A page with anything at all on it,
    even furniture, has a text layer and is not reported.
    """
    printed = {line.page for line in doc.lines}
    if doc.act_pages:
        reach = range(max(1, min(doc.act_pages) - 1), max(doc.act_pages) + 2)
    else:
        reach = range(1, doc.page_count + 1)
    return [Difference(unit_id=None, page=page, kind="blank_page", source_text="",
                       stored_text=f"strona {page} pliku nie ma warstwy tekstowej - "
                                   "nic z niej nie zostało odczytane")
            for page in reach if page <= doc.page_count and page not in printed]


def _independent_coverage(stats: dict | None, error: str | None) -> Check:
    """The second completeness check, or why it could not be asked."""
    if error is not None:
        return Check(name="coverage_independent", label=CHECK_LABELS["coverage_independent"],
                     passed=False, applicable=True,
                     detail=f"PDFium nie odczytał pliku: {error}")
    return _check_coverage_independent(stats)


def verify_text(
    doc: PdfDocument,
    rows: Sequence[Mapping[str, Any]],
    *,
    stats: Mapping[str, Any],
    source_lines: Sequence[SourceLine] = (),
    footnote_numbers: Iterable[int] = (),
    footnotes: Sequence[Mapping[str, Any]] = (),
    margin_notes: Sequence[str] = (),
    page_count: int | None = None,
    approved: Collection[str] = (),
    parser_version: str | None = None,
    basis_note: str | None = None,
    own_eli: str | None = None,
    as_original: bool = False,
    pdf_bytes: bytes | None = None,
    title: str | None = None,
    rejected: Collection[str] = (),
) -> Report:
    """Check the stored units of one rendition against the PDF they came from.

    `approved` holds the fingerprints a reviewer has already signed off, so a
    repair confirmed once does not keep failing the report on every re-import.

    `parser_version` is this version's own `act_texts.parser_version` - the
    parser that actually produced the stored units, as opposed to
    `polish_law_toolkit.PARSER_VERSION`, the one running right now.  `None` (the
    default, and what every caller that predates this passes implicitly)
    skips the freshness check entirely rather than reading a mismatch into a
    version nobody said anything about.

    `basis_note` / `own_eli` / `as_original` are this rendition's
    "Opracowano na podstawie: …" note, the address of the act it is a version
    of, and whether it is placed as the act as first published.  Only the last of
    those makes `basis_note` applicable - see `_check_basis_note`.

    `pdf_bytes` is the file itself, for `independent_reading` to read a
    second time with another engine, and `title` the act's title, which that
    reading finds printed above the first provision.  Without the file the
    check is recorded as inapplicable rather than left out, so a report says
    it was not asked rather than looking as if it had passed.

    `rejected` holds the fingerprints of the program's own explanations a
    reviewer has unticked (`Database.rejected_fingerprints`).  The rest of
    those explanations count as approved here, as `replace_diffs` will
    record them - or the check would be stored failing over findings that
    are ticked on the page beside it.
    """
    source, _src_words, _src_pages = _source(doc, stats)
    stored = " ".join([stored_text(rows), *(f["text"] for f in footnotes), *margin_notes])
    pages = page_count or doc.page_count
    # Every line of the document, not a recount using the same classification
    # this very check is meant to be checking - the bug that let seven dropped
    # formulas still show a clean sequence.
    expected = len(doc.lines)
    citations = {row["id"]: row["citation"] for row in rows}

    # The textual diff stays on its own: `unit_match` counts what it found, and
    # folding structural findings into that count would say the words disagree
    # when what disagrees is where they were put.
    differences = compare(rows, source_lines) if source_lines else []
    # Every correction the program made on its own - a line taken back off
    # the provision its indentation named, and every other decision the reader
    # and the parser take unprompted - is one check's findings: `reattached`,
    # "Poprawki parsera".  None of them is applied in silence.
    repairs = interventions(rows, source_lines) + parser_corrections(doc, source_lines)
    order = reading_order_problems(rows, source_lines)
    endings = unterminated_units(rows, source_lines)
    tails = detached_tails(rows, source_lines)
    swallowed = consolidate_swallowed(swallowed_markers(rows, source_lines), rows, source_lines)
    gaps = numbering_gaps(rows, source_lines)
    sections = section_sequence(rows, source_lines)
    order_of_siblings = sibling_order(rows, source_lines)
    chapters = chapter_opening(rows, source_lines)
    notice_findings = _notice_differences(doc.notices, source_lines)
    foreign = foreign_insertions(rows, source_lines, notes=list(margin_notes))
    edges = edge_text(source_lines, pages)
    blank = _blank_pages(doc)
    unaccounted = unaccounted_lines(doc, source_lines) if source_lines else []
    article_defects = article_findings(doc, rows) + repeated_designations(rows, source_lines)
    note_findings = (footnote_findings(footnotes, rows, source_lines,
                                       stats.get("title_footnote_refs") or ())
                     + margin_note_findings(list(margin_notes), source_lines))
    stale = parser_version is not None and parser_version != PARSER_VERSION
    read_again: list = []
    independent_reading_error: str | None = None
    reading_stats: dict[str, Any] | None = None
    if pdf_bytes:
        reading_stats = {}
        try:
            read_again = independent_reading(
                pdf_bytes, rows, footnotes=footnotes, margin_notes=margin_notes,
                title=title, source_lines=source_lines, stats=reading_stats,
                # A whole issue of the journal carries other acts too; the pages
                # carrying this one's position are the only thing this reading
                # takes from `extract`, and a page missing from them shows up
                # anyway, in `numbering_gap`, as a text not opening at art. 1.
                pages=doc.act_pages)
        except Exception as exc:  # noqa: BLE001 - reported as a failed check, not swallowed
            # PDFium refusing the file (`pypdfium2`) used to take the whole
            # `verify_text` call down with it, two calls out of three
            # unprotected - `graph.py`'s own try/except was the only thing
            # standing between that and every other check in this report
            # never running. Failed, not skipped: a file PDFium cannot read
            # is worth knowing about, not a reason to say nothing.
            independent_reading_error = f"{type(exc).__name__}: {exc}"

    # A number missing between two neighbours is searched for in the file's own
    # text (K11.1): printed there, it is a loss; not printed, Kancelaria left the
    # provision out and the gap is explained.
    if reading_stats and reading_stats.get("pdf_lines"):
        gaps = read_gaps_in_the_file(gaps, rows, reading_stats["pdf_lines"])
        sections = read_gaps_in_the_file(sections, rows, reading_stats["pdf_lines"])

    if independent_reading_error is not None:
        independent_reading_check = Check(
            name="independent_reading", label=CHECK_LABELS["independent_reading"],
            passed=False, applicable=True,
            detail=f"PDFium nie odczytał pliku: {independent_reading_error}")
    elif pdf_bytes:
        independent_reading_check = _structural(
            "independent_reading", CHECK_LABELS["independent_reading"], read_again,
            citations, "zgodny z zapisanym tekstem",
            set(approved) | {d.fingerprint for d in read_again
                            if d.kind in EXPLAINED_BY_DEFAULT and d.fingerprint not in rejected})
    else:
        independent_reading_check = Check(
            name="independent_reading", label=CHECK_LABELS["independent_reading"],
            # Recorded like an inapplicable `basis_note`: not a failure of
            # this version, and `applicable=False` keeps it from counting as
            # a pass anywhere a verdict is read.
            passed=True, applicable=False,
            detail="nie przekazano pliku PDF, więc nie było czego odczytać ponownie")

    checks = [
        _check_unit_match(differences, len(rows), approved),
        _check_orphan_lines(
            source_lines,
            {int(f["number"]): f["text"] for f in footnotes},
            {i: t for i, t in enumerate(margin_notes, start=1)}),
        _check_line_order(source_lines, expected, stale=stale),
        _check_coverage(source, stored),
        _independent_coverage(reading_stats, independent_reading_error),
        _check_foreign_chars(rows),
        _check_bracket_closure(rows, list(margin_notes)),
        _check_article_order(rows),
        _check_article_recount(doc, rows),
        _check_unclosed_citation(doc),
        _check_unit_text(rows),
        _check_footnote_refs(rows, set(footnote_numbers)),
        _check_footnote_text(footnotes, source_lines),
        _check_unique_paths(rows),
        _check_page_ranges(rows, pages, source_lines),
        _check_reattached([d for d in repairs if d.kind in PARSER_CORRECTIONS], citations, approved),
        _structural("reading_order", CHECK_LABELS["reading_order"], order,
                    citations, "zgodna z PDF", approved),
        _structural("unit_ending", CHECK_LABELS["unit_ending"],
                    [d for d in endings if d.kind == "unit_ending"],
                    citations, "brak", approved),
        _structural("split_tail", CHECK_LABELS["split_tail"], tails,
                    citations, "brak", approved),
        _structural("swallowed_marker", CHECK_LABELS["swallowed_marker"],
                    [d for d in swallowed if d.kind in ("swallowed_marker", "absorbed_markers")],
                    citations, "brak", approved),
        _structural("numbering_gap", CHECK_LABELS["numbering_gap"],
                    [d for d in gaps if d.kind == "numbering_gap"],
                    citations, "bez przerw", approved),
        _structural("section_sequence", CHECK_LABELS["section_sequence"],
                    [d for d in sections if d.kind == "section_sequence"],
                    citations, "kolejne", approved),
        _structural("sibling_order", CHECK_LABELS["sibling_order"],
                    order_of_siblings, citations, "rosnąca", approved),
        _structural("chapter_opening", CHECK_LABELS["chapter_opening"],
                    chapters, citations, "brak", approved),
        _check_line_accounting(doc, source_lines, stale=stale),
        _structural("atypical_content", CHECK_LABELS["atypical_content"],
                    [d for d in notice_findings if d.kind == "atypical"], citations, "brak", approved),
        _check_basis_note(basis_note, own_eli, as_original),
        _structural("foreign_text", CHECK_LABELS["foreign_text"], foreign,
                    citations, "brak", approved),
        _structural("edge_text", CHECK_LABELS["edge_text"], edges,
                    citations, "brak", approved),
        _structural("blank_page", CHECK_LABELS["blank_page"], blank,
                    citations, "brak", approved),
        independent_reading_check,
    ]
    if parser_version is not None:
        checks.append(_check_parser_freshness(parser_version))

    return Report(
        differences=sorted(
            differences + repairs + order + endings + tails + swallowed + gaps + sections
            + order_of_siblings + chapters + notice_findings + note_findings + article_defects + unaccounted + foreign + edges + blank + read_again,
            key=lambda d: (d.page, str(d.unit_id)),
        ),
        checks=checks,
    )
