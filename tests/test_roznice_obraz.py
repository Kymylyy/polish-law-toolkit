"""The page as a JPEG, with the line a card is about framed.

A reviewer comparing the program's text with the print needs the page in front
of them; the whole PDF in a frame is one click and a scroll too many, and an
exported file carries no PDF at all.  The picture is a strip of the page - a
few lines either side of the framed one - and the whole page, each with the
frame drawn into the pixels.
"""

from __future__ import annotations

import io
import re

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from conftest import FIXTURES
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.diffing import Difference
from polish_law_toolkit.eli_client import EliClient, TextRendition
from polish_law_toolkit.ids import parse_act_id
from polish_law_toolkit.visual.render import page_size, render_jpeg
from polish_law_toolkit.web import export as export_mod
from polish_law_toolkit.web.app import create_app
from polish_law_toolkit.web.export import export_act
from helpers.acts import store

PDF = (FIXTURES / "cit_excerpt.pdf").read_bytes()
RED = (200, 30, 30)


def _red_pixels(jpeg: bytes) -> int:
    image = Image.open(io.BytesIO(jpeg)).convert("RGB")
    return sum(1 for r, g, b in image.get_flattened_data() if r > 150 and g < 90 and b < 90)


def _box(page=1):
    width, height = page_size(PDF, page)
    return (60.0, height - 300.0, width - 60.0, height - 288.0)


def test_a_page_is_rendered_as_a_jpeg_with_the_frame_drawn_into_it():
    plain = render_jpeg(PDF, 1)
    framed = render_jpeg(PDF, 1, _box())
    assert framed[:2] == b"\xff\xd8" and plain[:2] == b"\xff\xd8"
    assert _red_pixels(plain) == 0
    assert _red_pixels(framed) > 200


def test_a_crop_is_a_strip_of_the_page_around_the_frame():
    whole = Image.open(io.BytesIO(render_jpeg(PDF, 1, _box()))).size
    strip = Image.open(io.BytesIO(render_jpeg(PDF, 1, _box(), crop=True))).size
    assert strip[0] == whole[0] and strip[1] < whole[1] / 3


def test_a_page_the_file_does_not_have_raises():
    with pytest.raises(LookupError):
        render_jpeg(PDF, 999)


@pytest.fixture
def settings(tmp_path):
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db, source_lines=True)
        text = db.get_text(text_id)
        unit = db.get_unit_by_path(text_id, "art_1/ust_2/pkt_1")
        x0, y0, x1, y1 = _box()
        db.replace_diffs(act_id, text_id, [Difference(
            unit["id"], 1, "unexplained", "gospodar- ki", "gospodarki",
            line_x0=x0, line_y0=y0, line_x1=x1, line_y1=y1)])
        path = EliClient(settings)._cache_file_for(
            parse_act_id("DU/1992/86"),
            TextRendition(text["text_type"], text["file_name"], text["source_url"]))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(PDF)
        db.conn.commit()
    return settings


def test_the_route_serves_a_framed_strip_or_the_whole_page(settings):
    client = TestClient(create_app(settings))
    ramka = ",".join(f"{v:.1f}" for v in _box())
    strip = client.get(f"/act/DU/1992/86/strona/1/obraz.jpg?ramka={ramka}&wycinek=1")
    whole = client.get(f"/act/DU/1992/86/strona/1/obraz.jpg?ramka={ramka}")
    assert strip.status_code == whole.status_code == 200
    assert strip.headers["content-type"] == "image/jpeg"
    assert Image.open(io.BytesIO(strip.content)).height < Image.open(io.BytesIO(whole.content)).height / 3


def test_the_route_refuses_a_frame_that_is_not_four_numbers_and_a_page_that_is_not_there(settings):
    client = TestClient(create_app(settings))
    assert client.get("/act/DU/1992/86/strona/1/obraz.jpg?ramka=1,2,3").status_code == 400
    assert client.get("/act/DU/1992/86/strona/1/obraz.jpg?ramka=a,b,c,d").status_code == 400
    assert client.get("/act/DU/1992/86/strona/99/obraz.jpg").status_code == 404


def test_a_card_offers_the_strip_and_the_whole_page_beside_the_pdf(settings):
    page = TestClient(create_app(settings)).get(
        "/act/DU/1992/86/roznice", params={"karta": "uwaga"}).text
    assert "wycinek z ramką (JPG)" in page and "cała strona z ramką (JPG)" in page
    assert "obraz.jpg?ramka=" in page and "wycinek=1" in page


def test_the_export_carries_the_pictures_as_files_its_cards_link_to(settings, tmp_path, monkeypatch):
    monkeypatch.setattr(export_mod.EliClient, "download", lambda self, act, rend: (PDF, None))
    out_dir = export_act(settings, "DU/1992/86", tmp_path / "out")

    html = (out_dir / "kontrola" / "roznice.html").read_text(encoding="utf-8")
    names = set(re.findall(r'(?:href|src)="obrazy/(strona-1-[0-9a-f]{12}\.jpg)"', html))
    assert len(names) == 2          # the strip and the whole page
    for name in names:
        assert (out_dir / "kontrola" / "obrazy" / name).read_bytes()[:2] == b"\xff\xd8"
    assert "obraz.jpg" not in html
