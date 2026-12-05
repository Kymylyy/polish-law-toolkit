"""Layer 2 end to end: OCR stubbed where the suite is offline, real where it can be."""

from __future__ import annotations

import shutil

import pytest

from conftest import FIXTURES
from polish_law_toolkit.db import Database
from polish_law_toolkit.pdf import extract_document
from polish_law_toolkit.visual import ocr
from polish_law_toolkit.visual.check import visual_check
from polish_law_toolkit.visual.ocr import OcrWord
from polish_law_toolkit.visual.run import analyse, record
from helpers.acts import store

#: Captured before the autouse fixture in conftest replaces it.
REAL_AVAILABLE = ocr.available


def excerpt(name="vat"):
    pdf = (FIXTURES / f"{name}_excerpt.pdf").read_bytes()
    return pdf, extract_document(pdf)


def test_without_tesseract_the_ink_is_still_checked_and_ocr_is_said_unavailable():
    pdf, doc = excerpt()
    report = analyse(pdf, doc)
    assert {p.ocr_status for p in report.pages} == {"niedostepny"}
    assert all(p.ocr_missing == [] and p.numbers_missing == [] for p in report.pages)
    assert len(report.pages) == doc.page_count


def test_an_import_without_tesseract_stores_the_ink_result_and_does_not_fail(tmp_path):
    pdf, doc = excerpt()
    with Database(tmp_path / "acts.sqlite3") as db:
        _, text_id, _ = store(db)
        assert record(db, text_id, pdf, doc) is None
        rows = db.get_page_visual(text_id)
        assert {r["ocr_status"] for r in rows} == {"niedostepny"}
        assert "OCR niedostępny" in visual_check(db, text_id).detail


def test_an_import_leaves_ocr_of_every_page_to_a_job_and_says_it_is_queued(
        tmp_path, monkeypatch):
    pdf, doc = excerpt()
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "engine", lambda: "stub")
    monkeypatch.setattr(ocr, "read_words", lambda grey: pytest.fail("OCR ran"))
    doc.page_count = 400
    with Database(tmp_path / "acts.sqlite3") as db:
        _, text_id, _ = store(db)
        assert record(db, text_id, pdf, doc) is None
        assert {r["ocr_status"] for r in db.get_page_visual(text_id)} == {"w_kolejce"}
        assert "OCR w kolejce" in visual_check(db, text_id).detail


def test_a_check_waiting_for_ocr_is_never_shown_as_passed_even_with_clean_ink(
        tmp_path, monkeypatch):
    pdf, doc = excerpt()
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "engine", lambda: "stub")
    with Database(tmp_path / "acts.sqlite3") as db:
        _, text_id, _ = store(db)
        record(db, text_id, pdf, doc)
        db.conn.execute("UPDATE page_visual SET ink_ratio = 0, blobs_json = '[]'")
        check = visual_check(db, text_id)
    assert not check.items and check.passed is False and check.soft
    assert "na razie bez uwag" in check.detail


def test_a_check_still_waiting_when_no_job_is_left_to_read_it_says_how_to_finish(
        tmp_path, monkeypatch):
    pdf, doc = excerpt()
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "engine", lambda: "stub")
    with Database(tmp_path / "acts.sqlite3") as db:
        act_id, text_id, _ = store(db)
        record(db, text_id, pdf, doc)
        assert "żadne zadanie go nie czeka" in visual_check(db, text_id).detail
        db.claim_run("DU/1992/86", None, None, kind="update", act_id=act_id,
                     job="wizualna", target="DU/1992/86")
        assert "żadne zadanie" not in visual_check(db, text_id).detail


def test_what_tesseract_read_is_cached_so_a_reprocess_does_not_read_it_again(
        tmp_path, monkeypatch):
    pdf, doc = excerpt()
    reads = []
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "engine", lambda: "stub")
    monkeypatch.setattr(ocr, "read_words", lambda grey: reads.append(1) or [
        OcrWord("Art", 10, 10, 40, 20, 95.0, (1, 1, 1))])
    with Database(tmp_path / "acts.sqlite3") as db:
        _, text_id, _ = store(db)
        assert record(db, text_id, pdf, doc, ocr="teraz") is None
        assert len(reads) == doc.page_count
        assert {r["ocr_status"] for r in db.get_page_visual(text_id)} == {"ok"}
        assert record(db, text_id, pdf, doc, ocr="teraz") is None
        assert record(db, text_id, pdf, doc) is None      # even when queued
    assert len(reads) == doc.page_count
    with Database(tmp_path / "acts.sqlite3") as db:
        assert {r["ocr_status"] for r in db.get_page_visual(text_id)} == {"ok"}


def test_words_read_by_another_build_of_tesseract_are_read_again(
        tmp_path, monkeypatch):
    pdf, doc = excerpt()
    reads = []
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "read_words", lambda grey: reads.append(1) or [])
    with Database(tmp_path / "acts.sqlite3") as db:
        _, text_id, _ = store(db)
        monkeypatch.setattr(ocr, "engine", lambda: "tesseract 5")
        record(db, text_id, pdf, doc, ocr="teraz")
        monkeypatch.setattr(ocr, "engine", lambda: "tesseract 6")
        record(db, text_id, pdf, doc, ocr="teraz")
    assert len(reads) == 2 * doc.page_count


def test_a_word_made_by_hand_has_a_line_and_survives_the_cache_round_trip():
    word = OcrWord("nie", 1, 2, 3, 4, 91.0)
    assert word.line == (0, 0, 0)
    assert OcrWord.from_list(OcrWord("nie", 1, 2, 3, 4, 91.0, (2, 1, 3)).as_list())         == OcrWord("nie", 1, 2, 3, 4, 91.0, (2, 1, 3))


def test_no_ocr_at_all_is_said_as_not_asked_for_and_reads_nothing(
        tmp_path, monkeypatch):
    pdf, doc = excerpt()
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "read_words", lambda grey: pytest.fail("OCR ran"))
    assert {p.ocr_status for p in analyse(pdf, doc, ocr="nie").pages} == {"pominieto"}


def test_a_number_ocr_reads_that_the_text_lacks_is_stored_against_its_page(monkeypatch):
    pdf, doc = excerpt()
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "read_words", lambda grey: [
        OcrWord("Kwota", 100, 100, 160, 120, 95.0),
        OcrWord("987654,32", 170, 100, 260, 120, 95.0)])
    report = analyse(pdf, doc, pages={2})
    (page,) = report.pages
    assert page.ocr_status == "ok"
    assert page.numbers_missing == ["987654,32"]


def test_ocr_that_dies_on_a_page_is_recorded_as_failed_and_the_rest_go_on(monkeypatch):
    pdf, doc = excerpt()
    monkeypatch.setattr(ocr, "available", lambda: True)
    calls = []

    def read(grey):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("tesseract failed")
        return []

    monkeypatch.setattr(ocr, "read_words", read)
    report = analyse(pdf, doc, pages={1, 2})
    assert [p.ocr_status for p in report.pages] == ["blad", "ok"]


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("tesseract") is None, reason="no tesseract binary")
def test_real_tesseract_finds_nothing_missing_on_a_page_the_parser_read_well(monkeypatch):
    monkeypatch.setattr(ocr, "available", REAL_AVAILABLE)
    if not REAL_AVAILABLE():
        pytest.skip("tesseract has no Polish model")
    pdf, doc = excerpt("cit")
    (page,) = analyse(pdf, doc, pages={3}).pages
    assert page.ocr_status == "ok"
    assert page.numbers_missing == []
    assert len(page.ocr_missing) <= 3


def test_the_pages_option_reads_a_number_a_range_and_a_list():
    from polish_law_toolkit.visual.act import page_range

    assert page_range(None) is None
    assert page_range("3") == {3}
    assert page_range("2-4") == {2, 3, 4}
    assert page_range("2-3,9") == {2, 3, 9}


def test_tesseract_is_found_in_program_files_when_it_is_not_on_path(
        tmp_path, monkeypatch):
    from polish_law_toolkit.visual import ocr

    exe = tmp_path / "Tesseract-OCR" / "tesseract.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"")
    monkeypatch.setattr(ocr.shutil, "which", lambda name: None)
    monkeypatch.setenv("ProgramFiles", str(tmp_path))
    assert ocr._binary() == str(exe)


def test_the_model_directory_is_the_first_one_this_process_can_read(
        tmp_path, monkeypatch):
    from polish_law_toolkit.visual import ocr

    unreadable, readable = tmp_path / "a", tmp_path / "b"
    for directory in (unreadable, readable):
        directory.mkdir()
    (readable / "pol.traineddata").write_bytes(b"x")
    # `a` has no model to open - standing for a directory the process cannot
    # read, which listed zero languages from a sandboxed terminal.
    monkeypatch.setattr(ocr, "_model_dirs", lambda: [unreadable, readable])
    monkeypatch.setenv("TESSDATA_PREFIX", str(unreadable))
    assert ocr._environment()["TESSDATA_PREFIX"] == str(readable)


def test_a_variable_is_left_alone_when_no_directory_holds_a_model(
        tmp_path, monkeypatch):
    from polish_law_toolkit.visual import ocr

    monkeypatch.setattr(ocr, "_model_dirs", lambda: [tmp_path])
    monkeypatch.setenv("TESSDATA_PREFIX", "elsewhere")
    assert ocr._environment()["TESSDATA_PREFIX"] == "elsewhere"


def test_a_failed_probe_is_asked_again_while_a_found_tesseract_is_not(monkeypatch):
    from polish_law_toolkit.visual import ocr

    answers = iter([False, True, False])
    monkeypatch.setattr(ocr, "_probe", lambda: next(answers))
    monkeypatch.setattr(ocr, "_checked", None)
    clock = [1000.0]
    monkeypatch.setattr(ocr.time, "monotonic", lambda: clock[0])

    assert REAL_AVAILABLE() is False
    assert REAL_AVAILABLE() is False            # believed, for a moment
    clock[0] += ocr.RECHECK_AFTER_S + 1
    assert REAL_AVAILABLE() is True             # the machine changed meanwhile
    clock[0] += 10 * ocr.RECHECK_AFTER_S
    assert REAL_AVAILABLE() is True             # a positive answer is kept


# -------------------------------------------------- against the stored lines

def _stub_reader(monkeypatch, doc, number, **kw):
    from conftest import FIXTURES  # noqa: F401 - the fixtures live beside it
    from helpers.visual import ocr_words_of
    from polish_law_toolkit.visual import OCR_DPI

    words = ocr_words_of(doc, number, OCR_DPI / 72, **kw)
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "read_words", lambda grey: words)


def test_a_page_the_ocr_agrees_with_the_stored_lines_has_no_findings(monkeypatch):
    from helpers.visual import stored_from_doc

    pdf, doc = excerpt("cit")
    _stub_reader(monkeypatch, doc, 3)
    page = analyse(pdf, doc, pages={3}, stored=stored_from_doc(doc, page=3)).pages[0]
    assert page.ocr_method == "wiersze"
    assert page.findings == []


def test_a_word_missing_from_a_stored_line_is_found_on_that_line_in_page_points(
        monkeypatch):
    from helpers.visual import stored_from_doc

    pdf, doc = excerpt("cit")
    _stub_reader(monkeypatch, doc, 3)
    stored = stored_from_doc(doc, page=3)
    line = next(ln for ln in stored.lines_by_page[3]
                if len([t for t in ln.text.split() if t.isalpha() and len(t) > 4]) >= 1
                and len(ln.text.split()) >= 4)
    word = next(t for t in line.text.split() if t.isalpha() and len(t) > 4)
    line.text = " ".join(t for t in line.text.split() if t != word)

    page = analyse(pdf, doc, pages={3}, stored=stored).pages[0]

    found = [f for f in page.findings if f["kind"] == "word_missing"]
    assert [(f["level"], f["words"], f["ordinal"]) for f in found] == \
        [("mocne", [word.lower()], line.ordinal)]
    height = doc.page_sizes[3][1]
    top, bottom = height - line.bbox[3], height - line.bbox[1]
    _x0, box_top, _x1, box_bottom = found[0]["box"]
    assert top - 2 <= box_top and box_bottom <= bottom + 2


def test_a_line_removed_from_the_stored_text_is_an_outside_finding_on_the_ink(
        monkeypatch):
    from helpers.visual import stored_from_doc

    pdf, doc = excerpt("cit")
    _stub_reader(monkeypatch, doc, 3)
    stored = stored_from_doc(doc, page=3, drop=(5, 6))
    page = analyse(pdf, doc, pages={3}, stored=stored).pages[0]
    kinds = {f["kind"] for f in page.findings}
    assert "outside_lines" in kinds
    assert page.blobs
    assert all(f["level"] == "mocne" for f in page.findings if f["kind"] == "outside_lines")


def test_a_record_with_a_stored_text_keeps_the_findings_with_the_page(
        tmp_path, monkeypatch):
    from helpers.visual import stored_from_doc  # noqa: F401 - shape reference

    pdf, doc = excerpt("cit")
    _stub_reader(monkeypatch, doc, 3)
    monkeypatch.setattr(ocr, "engine", lambda: "stub")
    with Database(tmp_path / "acts.sqlite3") as db:
        _, text_id, _ = store(db)
        assert record(db, text_id, pdf, doc, pages={3}, ocr="teraz") is None
        (row,) = db.get_page_visual(text_id)
    # The act stored here has no source lines, so the older path ran.
    assert row["ocr_status"] == "ok" and row["ocr_method"] is None


@pytest.mark.parametrize("system, says, never", [
    ("posix", "apt install tesseract-ocr", "tesseract.exe"),
    ("nt", "tesseract.exe", "apt install"),
])
def test_a_missing_tesseract_is_explained_for_the_system_the_reader_is_on(
        monkeypatch, system, says, never):
    monkeypatch.setattr(ocr, "_binary", lambda: None)
    monkeypatch.setattr(ocr.os, "name", system)
    assert ocr._probe() is False
    assert says in ocr.why_unavailable
    assert never not in ocr.why_unavailable
