"""Reading the pages an import left for later: queued after it, as a job of its own.

The import measures ink and leaves each page's OCR to a `wizualna` run, so that
a 400-page code does not hold `import_lock` for ten minutes.  What has to hold
is the bookkeeping around that: a run is queued exactly when something waits,
never twice, never by the check itself, and a page whose file has gone stops
claiming to be queued.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from helpers.acts import store
from polish_law_toolkit import jobs
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.eli_client import EliClient
from polish_law_toolkit.ids import parse_act_id
from polish_law_toolkit.jobs import runner
from polish_law_toolkit.jobs.acts import visual as job_visual
from polish_law_toolkit.visual import ocr
from polish_law_toolkit.visual.ocr import OcrWord
from polish_law_toolkit.web.app import create_app

FIXTURES = Path(__file__).parent / "fixtures"


def page(n, status="w_kolejce"):
    return {"page": n, "ink_ratio": 0.0, "blobs": [], "ocr_status": status}


@pytest.fixture
def settings(tmp_path):
    s = Settings(root=tmp_path)
    s.ensure_dirs()
    return s


@pytest.fixture
def started(monkeypatch):
    """Every visual job the follow-up asked for, without starting one."""
    seen: list[dict] = []
    monkeypatch.setattr(
        job_visual, "start_visual_job",
        lambda settings, run_id, reference, **kw: seen.append(
            {"run_id": run_id, "reference": reference, **kw}))
    return seen


@pytest.fixture
def waiting(settings):
    """An act with one version whose pages 1-3 wait to be read."""
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db)
        db.replace_page_visual(text_id, "r1", "0.2.0", [page(1), page(2), page(3)])
        db.conn.commit()
    return settings, act_id, text_id


@pytest.fixture
def held_pdf(monkeypatch):
    pdf = (FIXTURES / "vat_excerpt.pdf").read_bytes()
    monkeypatch.setattr(EliClient, "cached",
                        lambda self, act, rendition: (pdf, Path("x.pdf")))
    return pdf


@pytest.fixture
def reader(monkeypatch):
    """Tesseract present, reading one word a page, and counting how often."""
    reads: list[int] = []
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "engine", lambda: "stub")
    monkeypatch.setattr(ocr, "read_words", lambda grey: reads.append(1) or [
        OcrWord("Art", 10, 10, 40, 20, 95.0, (1, 1, 1))])
    return reads


def runs(settings):
    with Database(settings.database_url) as db:
        return [dict(r) for r in db.conn.execute(
            "SELECT * FROM import_runs WHERE job = 'wizualna' ORDER BY id")]


# ------------------------------------------------------------------ follow-up

def test_a_finished_import_queues_a_run_that_reads_the_pages_it_left(
        waiting, started):
    settings, act_id, _ = waiting
    jobs.visual_follow_up(settings, "DU/1992/86")()
    (run,) = runs(settings)
    assert run["status"] == "running" and run["act_id"] == act_id
    assert run["target"] == jobs.target_of("DU/1992/86")
    assert started[0]["pending"] is True and started[0]["reference"] == "DU/1992/86"


def test_an_import_that_left_nothing_waiting_queues_no_run(settings, started):
    with Database(settings.database_url) as db:
        _, text_id, _ = store(db)
        db.replace_page_visual(text_id, "r1", "0.2.0", [page(1, "ok")])
        db.conn.commit()
    jobs.visual_follow_up(settings, "DU/1992/86")()
    assert runs(settings) == [] and started == []


def test_a_run_already_queued_for_the_act_is_not_queued_a_second_time(
        waiting, started):
    settings, *_ = waiting
    follow_up = jobs.visual_follow_up(settings, "DU/1992/86")
    follow_up()
    follow_up()
    assert len(runs(settings)) == 1 and len(started) == 1


def test_a_job_about_the_whole_library_queues_one_backlog_run_for_all_of_it(
        waiting, started):
    settings, *_ = waiting
    for reference in (jobs.WHOLE_LIBRARY, jobs.RELOAD_LIBRARY):
        jobs.visual_follow_up(settings, reference)()
    (run,) = runs(settings)
    assert run["act_id"] is None and run["target"] == "wizualna:zalegle"
    assert started[0]["reference"] == "" and started[0]["pending"] is True


def test_the_check_does_not_queue_a_follow_up_of_its_own(monkeypatch, settings):
    asked: list[str] = []
    monkeypatch.setattr(job_visual, "visual_follow_up",
                        lambda settings, reference: asked.append(reference) or (lambda: None))
    monkeypatch.setattr(runner, "IN_PROCESS", True)
    monkeypatch.setattr("polish_law_toolkit.jobs.worker.build_body",
                        lambda settings, describe: (lambda db, client: None))
    seen: list = []
    monkeypatch.setattr(runner, "_then", lambda work, after: seen.append(after))

    runner.start(settings, 1, "wizualna", "DU/1992/86")
    runner.start(settings, 2, "eksport_aktu", "DU/1992/86")
    assert asked == [] and seen == [None, None]
    runner.start(settings, 3, "przetworz", "DU/1992/86")
    assert asked == ["DU/1992/86"] and seen[2] is not None


def test_a_follow_up_the_caller_passed_runs_before_the_one_for_the_pages(
        monkeypatch, settings):
    order: list[str] = []
    monkeypatch.setattr(job_visual, "visual_follow_up",
                        lambda settings, reference: lambda: order.append("ocr"))
    monkeypatch.setattr(runner, "IN_PROCESS", True)
    monkeypatch.setattr("polish_law_toolkit.jobs.worker.build_body",
                        lambda settings, describe: (lambda db, client: None))
    seen: list = []
    monkeypatch.setattr(runner, "_then", lambda work, after: seen.append(after))
    runner.start(settings, 1, "przetworz", "DU/1992/86",
                 after=lambda: order.append("audit"))
    seen[0]()
    assert order == ["audit", "ocr"]


def test_an_import_from_the_form_queues_the_reading_too(waiting, monkeypatch):
    settings, *_ = waiting
    from polish_law_toolkit.web.routes import imports as routes

    monkeypatch.setattr(routes, "import_act", lambda reference, client, db, **kw: {
        "act": parse_act_id("DU/1992/86"), "unit_count": 1})
    asked: list = []
    monkeypatch.setattr(jobs, "visual_follow_up",
                        lambda settings, reference: lambda: asked.append(reference))
    response = TestClient(create_app(settings)).post(
        "/import", data={"reference": "DU/1992/86", "zakres": "tylko-tekst"},
        follow_redirects=False)
    assert response.status_code == 303
    assert asked == ["DU/1992/86"]


# ------------------------------------------------------------------------ job

def test_the_job_reads_only_the_pages_that_were_left_waiting(
        waiting, held_pdf, reader):
    settings, act_id, text_id = waiting
    with Database(settings.database_url) as db:
        db.merge_page_visual(text_id, "keep", "0.2.0", [page(2, "ok")])
        db.conn.commit()
        run_id = db.start_run("DU/1992/86", "DU/1992/86", None, kind="update",
                              act_id=act_id, job="wizualna")
        job_visual.visual_body(settings, run_id, "DU/1992/86", pending=True)(
            db, EliClient(settings))
        rows = {r["page"]: r for r in db.get_page_visual(text_id)}
    assert len(reader) == 2
    assert rows[1]["ocr_status"] == rows[3]["ocr_status"] == "ok"
    assert rows[2]["run_id"] == "keep"


def test_the_job_reads_every_page_a_queued_import_left_whatever_the_file_length(
        settings, held_pdf, reader):
    from polish_law_toolkit.pdf.extract import extract_document
    from polish_law_toolkit.visual.run import record

    doc = extract_document(held_pdf)
    assert doc.page_count > 5
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db)
        assert record(db, text_id, held_pdf, doc) is None
        assert db.pending_ocr_pages(text_id) == list(range(1, doc.page_count + 1))
        assert reader == []
        run_id = db.start_run("DU/1992/86", "DU/1992/86", None, kind="update",
                              act_id=act_id, job="wizualna")
        job_visual.visual_body(settings, run_id, "DU/1992/86", pending=True)(
            db, EliClient(settings))
        assert db.pending_ocr_pages(text_id) == []
        assert {r["ocr_status"] for r in db.get_page_visual(text_id)} == {"ok"}
    assert len(reader) == doc.page_count


def test_a_file_that_has_gone_from_the_cache_stops_being_called_queued(
        waiting, monkeypatch):
    settings, act_id, text_id = waiting
    monkeypatch.setattr(EliClient, "cached", lambda self, act, rendition: None)
    with Database(settings.database_url) as db:
        run_id = db.start_run("DU/1992/86", "DU/1992/86", None, kind="update",
                              act_id=act_id, job="wizualna")
        job_visual.visual_body(settings, run_id, "DU/1992/86", pending=True)(
            db, EliClient(settings))
        assert db.pending_ocr_pages(text_id) == []
        assert {r["ocr_status"] for r in db.get_page_visual(text_id)} == {"blad"}


def test_the_backlog_run_reads_the_waiting_pages_of_every_act(
        waiting, held_pdf, reader):
    settings, act_id, text_id = waiting
    with Database(settings.database_url) as db:
        run_id = db.claim_run("zaległości", None, None, kind="update",
                              job="wizualna", target="wizualna:zalegle").run_id
        job_visual.visual_body(settings, run_id, "", pending=True)(
            db, EliClient(settings))
        run = db.get_run(run_id)
        assert db.acts_with_pending_ocr() == []
        assert {r["ocr_status"] for r in db.get_page_visual(text_id)} == {"ok"}
    assert run["status"] == "ok"


def test_a_backlog_with_nothing_waiting_says_so_and_finishes(settings):
    with Database(settings.database_url) as db:
        run_id = db.claim_run("zaległości", None, None, kind="update",
                              job="wizualna", target="wizualna:zalegle").run_id
        job_visual.visual_body(settings, run_id, "", pending=True)(
            db, EliClient(settings))
        assert db.get_run(run_id)["status"] == "ok"


# ---------------------------------------------------------------- the panel

def test_the_panel_offers_to_finish_the_ocr_when_no_job_is_going_to(waiting):
    settings, *_ = waiting
    body = TestClient(create_app(settings)).get("/act/DU/1992/86/wizualna").text
    assert "Dokończ OCR" in body
    assert 'name="zalegle" value="1"' in body
    assert "w kolejce: 3" in body
    assert "30 stron" not in body


def test_the_button_starts_a_run_that_reads_only_what_waits(waiting, monkeypatch):
    settings, *_ = waiting
    seen: list[dict] = []
    monkeypatch.setattr(jobs, "start_visual_job",
                        lambda *a, **kw: seen.append(kw))
    response = TestClient(create_app(settings)).post(
        "/act/DU/1992/86/wizualna", data={"ocr": "1", "zalegle": "1"},
        follow_redirects=False)
    assert response.status_code == 303
    assert seen[0]["pending"] is True


def test_the_page_view_says_a_queued_page_is_queued_and_a_failed_one_failed(
        waiting, held_pdf):
    settings, _, text_id = waiting
    with Database(settings.database_url) as db:
        db.merge_page_visual(text_id, "r2", "0.2.0", [page(3, "blad")])
        db.conn.commit()
    client = TestClient(create_app(settings))
    assert "w kolejce" in client.get("/act/DU/1992/86/strona/1").text
    assert "zawiódł" in client.get("/act/DU/1992/86/strona/3").text


def test_the_page_view_lists_every_second_reader_difference_on_that_page(waiting, held_pdf):
    """K15.5: the page of a badly read scan is one list, not forty cards elsewhere."""
    settings, act_id, text_id = waiting if len(waiting) >= 3 else (*waiting, None)
    with Database(settings.database_url) as db:
        act_id = db.conn.execute("SELECT act_id FROM act_texts WHERE id = %s", (text_id,)).fetchone()[0]
        for ordinal in range(3):
            db.conn.execute("INSERT INTO import_diffs (act_id, text_id, ordinal, page, kind, source_text, fingerprint) "
                            "VALUES (%s, %s, %s, 1, 'pdf_only', %s, %s)", (act_id, text_id, ordinal, f"słowo {ordinal}", f"fx{ordinal}"))
        db.conn.commit()
    body = TestClient(create_app(settings)).get("/act/DU/1992/86/strona/1").text
    assert "Rozbieżności z drugim czytnikiem na tej stronie (3)" in body
