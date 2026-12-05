"""The visual check (BETA) driven from the panel, not only from the command line.

What is worth pinning is what a person reading `/stan` would otherwise be
misled about: that an act nobody looked at says so rather than showing
nothing, that a stamp older than today's reader is called older, and that the
button starts the same work `polish_law_toolkit wizualna` does without downloading
anything.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from helpers.acts import store
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.eli_client import EliClient
from polish_law_toolkit.jobs.acts.visual import visual_body
from polish_law_toolkit.visual import VISUAL_VERSION
from polish_law_toolkit.visual.act import page_range, state_of
from polish_law_toolkit.web.app import create_app

FIXTURES = Path(__file__).parent / "fixtures"
STAN = "/act/DU/1992/86/wizualna"


def page(n):
    return {"page": n, "ink_ratio": 0.0, "blobs": []}


@pytest.fixture
def settings(tmp_path):
    s = Settings(root=tmp_path)
    s.ensure_dirs()
    return s


@pytest.fixture
def held_pdf(monkeypatch):
    """The stored PDF is in the cache, and is the vat excerpt."""
    pdf = (FIXTURES / "vat_excerpt.pdf").read_bytes()
    monkeypatch.setattr(EliClient, "cached",
                        lambda self, act, rendition: (pdf, Path("x.pdf")))
    return pdf


# ------------------------------------------------------------------- the state

@pytest.mark.parametrize("given, state", [
    ({"pages": 0, "versions": []}, "brak"),
    ({"pages": 3, "versions": [VISUAL_VERSION]}, "aktualna"),
    ({"pages": 3, "versions": ["0.0.1"]}, "starsza"),
    ({"pages": 3, "versions": ["0.0.1", VISUAL_VERSION]}, "mieszana"),
])
def test_a_version_is_named_by_which_reader_looked_at_its_pages(given, state):
    assert state_of(given) == state


def test_a_partial_run_leaves_a_text_with_two_readers_versions(settings):
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db)
        db.replace_page_visual(text_id, "r1", "0.0.1", [page(1), page(2)])
        db.merge_page_visual(text_id, "r2", VISUAL_VERSION, [page(2)])
        (row,) = db.visual_summary(act_id)
    assert row["pages"] == 2
    assert row["versions"] == sorted(["0.0.1", VISUAL_VERSION])
    assert state_of(row) == "mieszana"


def test_a_version_nobody_looked_at_is_still_listed_in_the_summary(settings):
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db)
        (row,) = db.visual_summary(act_id)
    assert (row["text_id"], row["pages"], row["versions"]) == (text_id, 0, [])


def test_a_derived_version_has_no_pdf_and_is_left_out_of_the_summary(settings):
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db)
        db.conn.execute("UPDATE act_texts SET source_format = 'derived' "
                        "WHERE id = %s", (text_id,))
        assert db.visual_summary(act_id) == []


@pytest.mark.parametrize("text, pages", [
    ("", None), ("  ", None), ("3", {3}), ("2-4", {2, 3, 4}),
    ("2-3, 9", {2, 3, 9}),
])
def test_a_page_range_is_read_as_the_command_line_reads_it(text, pages):
    assert page_range(text) == pages


@pytest.mark.parametrize("text", ["abc", "0", "5-2", "1,,2", "2-"])
def test_a_page_range_that_is_not_one_is_refused_rather_than_read_as_all(text):
    with pytest.raises(ValueError):
        page_range(text)


# ------------------------------------------------------------------------- job

def test_the_job_records_every_page_and_reports_the_versions_it_checked(
        settings, held_pdf):
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db)
        run_id = db.start_run("DU/1992/86", "DU/1992/86", None, kind="update",
                              act_id=act_id, job="wizualna")
        visual_body(settings, run_id, "DU/1992/86", ocr=False)(
            db, EliClient(settings))
        assert {r["visual_version"] for r in db.get_page_visual(text_id)} == \
            {VISUAL_VERSION}
        run = db.conn.execute("SELECT status, stats_json FROM import_runs "
                              "WHERE id = %s", (run_id,)).fetchone()
    assert run["status"] == "ok"
    assert '"wersji sprawdzonych": 1' in run["stats_json"]


def test_a_job_whose_pdf_is_not_in_the_cache_fails_with_a_sentence_and_downloads_nothing(
        settings, monkeypatch):
    monkeypatch.setattr(EliClient, "cached", lambda self, act, rendition: None)
    monkeypatch.setattr(EliClient, "download",
                        lambda *a, **k: pytest.fail("fetched"))
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db)
        run_id = db.start_run("DU/1992/86", "DU/1992/86", None, kind="update",
                              act_id=act_id, job="wizualna")
        visual_body(settings, run_id, "DU/1992/86")(db, EliClient(settings))
        run = db.conn.execute("SELECT status, error FROM import_runs "
                              "WHERE id = %s", (run_id,)).fetchone()
        assert not db.get_page_visual(text_id)
    assert run["status"] == "error"
    assert "pamięci podręcznej" in run["error"]


# ------------------------------------------------------------------------- web

@pytest.fixture
def web(settings):
    with Database(settings.database_url) as db:
        store(db)
    return TestClient(create_app(settings))




def test_the_results_come_before_the_panel_that_starts_the_check_and_it_says_the_files_are_this_acts(web):
    body = web.get(STAN).text
    assert body.index("Wyniki — ") < body.index("Kontrola obrazem")
    assert "należą do <strong>tego jednego aktu</strong>" in body


def test_the_panel_calls_a_check_made_by_an_older_reader_older_and_names_both(
        settings, web):
    with Database(settings.database_url) as db:
        db.replace_page_visual(1, "r1", "0.0.1", [page(1)])
        db.conn.commit()
    body = web.get(STAN).text
    assert "zrobiona starszą wersją kontroli" in body
    assert "0.0.1" in body and VISUAL_VERSION in body


def test_a_current_check_is_called_current(settings, web):
    with Database(settings.database_url) as db:
        db.replace_page_visual(1, "r1", VISUAL_VERSION, [page(1)])
        db.conn.commit()
    assert "aktualna" in web.get(STAN).text.split('id="wizualna"')[1]


def test_the_kontrola_summary_says_nothing_of_the_visual_check_for_a_version_nobody_looked_at(web):
    body = web.get("/act/DU/1992/86/kontrola").text
    assert "kontroli wizualnej" not in body
    assert "OCR" not in body.split("<main", 1)[-1].split("</main>")[0]


def test_pressing_the_button_runs_the_check_and_the_panel_then_shows_its_version(
        settings, web, held_pdf):
    response = web.post("/act/DU/1992/86/wizualna",
                        data={"ocr": "0", "strony": ""}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/importy/")
    for _ in range(50):                       # the in-process job is on a thread
        with Database(settings.database_url) as db:
            if db.get_page_visual(1):
                break
        time.sleep(0.1)
    section = web.get(STAN).text.split('id="wizualna"')[1]
    assert "aktualna" in section and VISUAL_VERSION in section


def test_a_page_range_that_is_not_one_is_refused_before_a_run_is_claimed(
        settings, web):
    response = web.post("/act/DU/1992/86/wizualna",
                        data={"ocr": "1", "strony": "5-2"},
                        follow_redirects=False)
    assert response.status_code == 400
    with Database(settings.database_url) as db:
        assert db.conn.execute(
            "SELECT COUNT(*) FROM import_runs").fetchone()[0] == 0


def test_an_act_that_is_not_stored_cannot_be_checked(web):
    assert web.post("/act/DU/2000/1/wizualna", data={}).status_code == 404


def test_a_job_for_one_text_leaves_the_other_versions_of_the_act_alone(
        settings, held_pdf):
    with Database(settings.database_url) as db:
        act_id, first, _ = store(db)
        second = db.replace_text(
            act_id, text_type="O", text_type_label="ogłoszony",
            file_name="D19920086.pdf", source_url="https://example/y.pdf",
            source_format="pdf", sha256="def456", byte_size=10, page_count=3, basis_note=None,
            stats={}, warnings=[])
        db.conn.commit()
        run_id = db.start_run("DU/1992/86", "DU/1992/86", None, kind="update",
                              act_id=act_id, job="wizualna")
        visual_body(settings, run_id, "DU/1992/86", ocr=False, text_id=second)(
            db, EliClient(settings))
        assert db.get_page_visual(second)
        assert db.get_page_visual(first) == []






def test_a_version_the_act_does_not_have_is_refused(web):
    response = web.post("/act/DU/1992/86/wizualna",
                        data={"ocr": "0", "tekst": "999"})
    assert response.status_code == 404


# -------------------------------------------------------------------- progress

def test_the_analysis_reports_how_many_pages_it_has_looked_at(held_pdf):
    from polish_law_toolkit.pdf.extract import extract_document
    from polish_law_toolkit.visual.run import analyse

    doc = extract_document(held_pdf)
    seen = []
    analyse(held_pdf, doc, ocr=False, on_page=lambda done, total: seen.append((done, total)))
    assert seen == [(n, doc.page_count) for n in range(1, doc.page_count + 1)]


def test_a_page_range_counts_only_the_pages_it_asks_for(held_pdf):
    from polish_law_toolkit.pdf.extract import extract_document
    from polish_law_toolkit.visual.run import analyse

    doc = extract_document(held_pdf)
    seen = []
    analyse(held_pdf, doc, pages={1, 2, 999}, ocr=False,
            on_page=lambda done, total: seen.append((done, total)))
    assert seen == [(1, 2), (2, 2)]


def test_the_job_writes_a_page_count_the_queue_can_read_back(settings, held_pdf):
    from polish_law_toolkit.web.status import progress_of

    with Database(settings.database_url) as db:
        act_id, _, _ = store(db)
        run_id = db.start_run("DU/1992/86", "DU/1992/86", None, kind="update",
                              act_id=act_id, job="wizualna")
        seen = []
        original = db.merge_run_stats
        db.merge_run_stats = lambda rid, stats: (seen.append(stats), original(rid, stats))[1]
        visual_body(settings, run_id, "DU/1992/86", ocr=False)(
            db, EliClient(settings))
    given = [s["postęp"] for s in seen if "postęp" in s]
    assert given and given[-1]["zrobione"] == given[-1]["razem"] > 0
    assert progress_of({"stats_json": '{"postęp": {"zrobione": 3, "razem": 12, '
                                      '"jednostka": "stron"}}'}) == {
        "done": 3, "total": 12, "percent": 25, "unit": "stron"}


@pytest.mark.parametrize("stats", [None, "", "{}", '{"postęp": 3}',
                                   '{"postęp": {"zrobione": 1, "razem": 0}}',
                                   '{"postęp": {"zrobione": "x", "razem": 4}}'])
def test_a_run_that_cannot_count_its_work_gets_no_bar(stats):
    from polish_law_toolkit.web.status import progress_of

    assert progress_of({"stats_json": stats}) is None
