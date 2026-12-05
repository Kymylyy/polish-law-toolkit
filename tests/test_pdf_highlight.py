"""The source PDF with a box on every omitted line."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from helpers.acts import store
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.eli_client import EliClient
from polish_law_toolkit.pdf.highlight import annotate_omitted
from polish_law_toolkit.web.app import create_app

PDF = (Path(__file__).parent / "fixtures" / "vat_excerpt.pdf").read_bytes()
BASE = "/act/DU/1992/86"


def line(page, box, role="running_head", text="Dziennik Ustaw"):
    x0, y0, x1, y1 = box if box else (None,) * 4
    return {"page": page, "bbox_x0": x0, "bbox_y0": y0, "bbox_x1": x1, "bbox_y1": y1,
            "role": role, "text": text}


def boxes(pdf: bytes, page_no: int):
    page = PdfReader(io.BytesIO(pdf)).pages[page_no - 1]
    # The excerpt has links of its own; only the boxes are ours.
    return [a for a in (x.get_object() for x in page.get("/Annots", []))
            if a.get("/Subtype") == "/Square"]


def test_every_omitted_line_gets_a_box_on_its_own_page_carrying_its_reason():
    marked, skipped = annotate_omitted(
        PDF, [line(1, (40, 800, 200, 812)), line(1, (40, 20, 200, 30), "orphan", "nic")],
        label_of=lambda l: "powód " + l["role"])
    found = boxes(marked, 1)
    assert skipped == 0 and len(found) == 2
    assert [float(v) for v in found[0]["/Rect"]] == [38.5, 798.5, 201.5, 813.5]
    assert "powód orphan" in found[1]["/Contents"] and "nic" in found[1]["/Contents"]
    assert list(found[0]["/C"]) != list(found[1]["/C"])


def test_a_line_with_no_box_or_no_such_page_is_counted_not_drawn():
    marked, skipped = annotate_omitted(PDF, [line(1, None), line(999, (1, 1, 2, 2)), line(None, (1, 1, 2, 2))])
    assert skipped == 3 and boxes(marked, 1) == []


@pytest.fixture
def settings(tmp_path):
    s = Settings(root=tmp_path)
    s.ensure_dirs()
    return s


def put_line(settings, box=(40, 800, 200, 812)):
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db)
        db.conn.execute(
            "INSERT INTO source_lines (act_id, text_id, ordinal, page, kind, text, role, set_aside_by, "
            "bbox_x0, bbox_y0, bbox_x1, bbox_y1) VALUES (%s, %s, 900, 1, 'body', 'Poz. 86', "
            "'running_head', 'running_head', %s, %s, %s, %s)", (act_id, text_id, *box))
        db.conn.commit()


def test_the_pominiete_pdf_is_the_saved_file_with_boxes_and_is_built_once(settings, monkeypatch):
    calls = []
    monkeypatch.setattr(EliClient, "cached", lambda self, act, rendition: (PDF, Path("x.pdf")))
    put_line(settings)
    client = TestClient(create_app(settings))
    import polish_law_toolkit.web.routes.review as review
    real = review.annotate_omitted
    monkeypatch.setattr(review, "annotate_omitted", lambda *a, **k: calls.append(1) or real(*a, **k))
    first = client.get(f"{BASE}/pominiete/pdf")
    second = client.get(f"{BASE}/pominiete/pdf")
    assert first.status_code == 200 and first.headers["content-type"] == "application/pdf"
    assert len(boxes(first.content, 1)) == 1 and second.content == first.content
    assert len(calls) == 1


def test_without_the_saved_file_the_marked_pdf_is_a_404(settings, monkeypatch):
    monkeypatch.setattr(EliClient, "cached", lambda self, act, rendition: None)
    put_line(settings)
    assert TestClient(create_app(settings)).get(f"{BASE}/pominiete/pdf").status_code == 404


