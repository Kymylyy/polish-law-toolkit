"""Where the visual check keeps what it saw - and that keeping it is additive."""

from __future__ import annotations

from pathlib import Path

from polish_law_toolkit.db import Database
from polish_law_toolkit.pdf.extract import extract_document
from helpers.acts import store

FIXTURES = Path(__file__).parent / "fixtures"


def page(n, **kw):
    return {"page": n, "ink_ratio": 0.0, "blobs": [], **kw}


def test_a_stored_page_comes_back_with_its_json_parsed(tmp_path):
    with Database(tmp_path / "acts.sqlite3") as db:
        _, text_id, _ = store(db)
        blob = {"x0": 1.0, "top": 2.0, "x1": 30.0, "bottom": 12.0, "area": 40}
        db.replace_page_visual(text_id, "r1", "1.0.0", [
            page(1, ink_ratio=0.02, blobs=[blob], ocr_status="ok",
                 numbers_missing=["1 250,00"])])
        (row,) = db.get_page_visual(text_id)
    assert row["blobs"] == [blob]
    assert row["numbers_missing"] == ["1 250,00"]
    assert row["ocr_missing"] == []
    assert row["visual_version"] == "1.0.0"


def test_a_new_run_replaces_the_pages_of_the_one_before(tmp_path):
    with Database(tmp_path / "acts.sqlite3") as db:
        _, text_id, _ = store(db)
        db.replace_page_visual(text_id, "r1", "1.0.0", [page(1), page(2), page(3)])
        db.replace_page_visual(text_id, "r2", "1.0.0", [page(1)])
        assert [row["page"] for row in db.get_page_visual(text_id)] == [1]
        assert db.has_page_visual(text_id)


def test_a_version_nobody_looked_at_has_no_pages(tmp_path):
    with Database(tmp_path / "acts.sqlite3") as db:
        _, text_id, _ = store(db)
        assert db.get_page_visual(text_id) == []
        assert not db.has_page_visual(text_id)


def test_the_reader_keeps_each_page_size_for_the_renderer():
    doc = extract_document((FIXTURES / "cit_excerpt.pdf").read_bytes())
    assert doc.page_sizes
    assert set(doc.page_sizes) <= set(range(1, doc.page_count + 1))
    width, height = next(iter(doc.page_sizes.values()))
    assert 400 < width < 700 and 600 < height < 900


def test_a_recorded_run_stores_every_page_of_the_pdf(tmp_path):
    from polish_law_toolkit.visual.run import record

    pdf = (FIXTURES / "vat_excerpt.pdf").read_bytes()
    doc = extract_document(pdf)
    with Database(tmp_path / "acts.sqlite3") as db:
        _, text_id, _ = store(db)
        assert record(db, text_id, pdf, doc) is None
        assert [r["page"] for r in db.get_page_visual(text_id)] == \
            list(range(1, doc.page_count + 1))


def test_a_file_the_renderer_chokes_on_costs_only_its_own_visual_check(tmp_path):
    from polish_law_toolkit.visual.run import record

    doc = extract_document((FIXTURES / "vat_excerpt.pdf").read_bytes())
    with Database(tmp_path / "acts.sqlite3") as db:
        _, text_id, _ = store(db)
        failure = record(db, text_id, b"%PDF-1.4 not really", doc)
        assert failure and "BETA" in failure
        assert db.get_page_visual(text_id) == []


def test_what_the_check_found_against_the_stored_lines_comes_back_parsed(tmp_path):
    finding = {"kind": "word_missing", "level": "mocne", "ordinal": 12,
               "unit_id": 7, "box": [10.0, 20.0, 80.0, 31.0], "ocr": "nie",
               "stored": "Podatnik może", "words": ["nie"], "confidence": 93}
    with Database(tmp_path / "acts.sqlite3") as db:
        _, text_id, _ = store(db)
        db.replace_page_visual(text_id, "r1", "0.2.0", [
            page(1, ocr_status="ok", findings=[finding], ocr_method="wiersze",
                 chars={"seen": {"ó": 4}, "swapped": {}})])
        (row,) = db.get_page_visual(text_id)
    assert row["findings"] == [finding]
    assert row["chars"] == {"seen": {"ó": 4}, "swapped": {}}
    assert row["ocr_method"] == "wiersze"


def test_a_page_stored_before_findings_existed_reads_as_having_none(tmp_path):
    with Database(tmp_path / "acts.sqlite3") as db:
        _, text_id, _ = store(db)
        db.conn.execute(
            "INSERT INTO page_visual (text_id, run_id, page, visual_version, "
            "created_at) VALUES (%s, 'old', 1, '0.1.0', 'x')", (text_id,))
        (row,) = db.get_page_visual(text_id)
    assert row["findings"] == [] and row["chars"] == {}
    assert row["ocr_method"] is None


def test_the_pages_waiting_to_be_read_are_listed_per_text_and_per_library(tmp_path):
    with Database(tmp_path / "acts.sqlite3") as db:
        act_id, text_id, _ = store(db)
        db.replace_page_visual(text_id, "r1", "0.2.0", [
            page(1, ocr_status="ok"), page(2, ocr_status="w_kolejce"),
            page(3, ocr_status="w_kolejce")])
        assert db.pending_ocr_pages(text_id) == [2, 3]
        assert db.acts_with_pending_ocr() == [act_id]
        (summary,) = db.visual_summary(act_id)
        assert summary["ocr_pending"] == 2 and summary["ocr_ok"] == 1


def test_giving_up_on_waiting_pages_leaves_the_ones_already_read(tmp_path):
    with Database(tmp_path / "acts.sqlite3") as db:
        _, text_id, _ = store(db)
        db.replace_page_visual(text_id, "r1", "0.2.0", [
            page(1, ocr_status="ok"), page(2, ocr_status="w_kolejce")])
        assert db.settle_pending_ocr(text_id, "blad") == 1
        assert db.pending_ocr_pages(text_id) == []
        assert [r["ocr_status"] for r in db.get_page_visual(text_id)] == ["ok", "blad"]
        assert db.acts_with_pending_ocr() == []


def test_a_queued_visual_job_for_the_act_or_for_the_backlog_counts_as_waiting(tmp_path):
    with Database(tmp_path / "acts.sqlite3") as db:
        act_id, _, _ = store(db)
        assert not db.visual_run_waiting(act_id)
        claim = db.claim_run("DU/1/1", None, None, kind="update", act_id=act_id,
                             job="wizualna", target="DU/1/1")
        assert db.visual_run_waiting(act_id)
        db.finish_run(claim.run_id, "ok")
        assert not db.visual_run_waiting(act_id)
        db.claim_run("zaległości", None, None, kind="update", job="wizualna",
                     target="wizualna:zalegle")
        assert db.visual_run_waiting(act_id)


def test_what_tesseract_read_survives_a_reimport_because_it_is_keyed_by_the_file(tmp_path):
    words = [["Art.", 10.0, 20.0, 30.0, 31.0, 96, 1, 1, 1]]
    with Database(tmp_path / "acts.sqlite3") as db:
        _, text_id, _ = store(db)
        db.put_page_ocr("abc", 3, 150, "tesseract 5/pol/psm3", words)
        db.replace_page_visual(text_id, "r1", "0.2.0", [page(3)])
        db.replace_page_visual(text_id, "r2", "0.2.0", [page(3)])
        assert db.get_page_ocr("abc", 3, 150, "tesseract 5/pol/psm3") == words


def test_words_read_by_another_engine_or_at_another_dpi_are_not_reused(tmp_path):
    with Database(tmp_path / "acts.sqlite3") as db:
        db.put_page_ocr("abc", 1, 150, "tesseract 5/pol/psm3", [["a"]])
        assert db.get_page_ocr("abc", 1, 150, "tesseract 4/pol/psm3") is None
        assert db.get_page_ocr("abc", 1, 200, "tesseract 5/pol/psm3") is None
        assert db.get_page_ocr("def", 1, 150, "tesseract 5/pol/psm3") is None
