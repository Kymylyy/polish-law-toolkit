"""A difference card says which side holds the passage and marks the right line.

Reported from the review page: for a passage the program left out, the lines
that stayed in the provision were the ones that stood out, and the omitted
line - the subject of the card - looked like a leftover.  These pin the card
to its subject: one marked line, chosen by position on the page, a diagnosis
that names the direction, and neighbours only where they mean something.
"""

from __future__ import annotations

import re

from fastapi.testclient import TestClient

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.diffing import Difference, SourceLine
from polish_law_toolkit.verify import Check, Report
from polish_law_toolkit.web.app import create_app
from helpers.acts import store

OMITTED = "Zdanie, którego program nie zapisał."


def _act(tmp_path, kind, source=OMITTED, stored="", second_copy=False, pick=0):
    """Lines of one page, one of which is the omitted text (twice if asked)."""
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db)
        unit = db.get_unit_by_path(text_id, "art_1/ust_2/pkt_1")
        other = db.get_unit_by_path(text_id, "art_1/ust_2/pkt_2")
        box = lambda top: dict(x0=50.0, y0=top - 10, x1=300.0, y1=top)  # noqa: E731
        lines = [
            SourceLine(1, 3, "1) dochody z gospodarki", "marker", unit["id"], **box(700)),
            SourceLine(2, 3, source, "running_head", None, **box(650)),
            SourceLine(3, 3, "leśnej;", "text", unit["id"], **box(600)),
        ]
        if second_copy:
            lines.append(SourceLine(4, 3, source, "running_head", None, **box(550)))
            lines.append(SourceLine(5, 3, "2) dochody rolnicze:", "marker", other["id"], **box(500)))
        else:
            lines.append(SourceLine(4, 3, "2) dochody rolnicze:", "marker", other["id"], **box(550)))
        db.replace_source_lines(act_id, text_id, lines)
        top = 550 if pick else 650
        db.replace_diffs(act_id, text_id, [Difference(
            unit["id"], 3, kind, source, stored,
            line_x0=50.0, line_y0=top - 10, line_x1=300.0, line_y1=top)])
        db.replace_checks(act_id, text_id, Report(checks=[
            Check("line_order", "Kolejność i kompletność", True, "sekwencja odtworzona")]))
        db.conn.commit()
    return settings


def _card(settings) -> str:
    client = TestClient(create_app(settings))
    pages = [client.get("/act/DU/1992/86/roznice", params={"karta": karta})
             for karta in ("uwaga", "zatwierdzone", "wyjasnione")]
    assert all(r.status_code == 200 for r in pages)
    return "\n".join(r.text for r in pages)


def _marked_rows(page: str) -> list[str]:
    rows = re.findall(r'<tr class="([^"]*)">(.*?)</tr>', page, flags=re.S)
    return [body for cls, body in rows if re.search(r"\bhere\b", cls)]


def test_the_omitted_line_is_the_only_one_marked_and_says_why_it_was_left_out(tmp_path):
    page = _card(_act(tmp_path, "edge_text", stored="wiersz pominięty jako nagłówek lub stopka strony"))
    marked = _marked_rows(page)
    assert len(marked) == 1 and OMITTED in marked[0]
    assert "pominięty: nagłówek lub stopka strony" in marked[0]


def test_a_repeated_line_is_marked_only_where_the_card_is_about_it(tmp_path):
    page = _card(_act(tmp_path, "edge_text", stored="x", second_copy=True, pick=1))
    marked = _marked_rows(page)
    assert len(marked) == 1
    # The second copy (ordinal 4, shown as #5); the first reads the same and is not marked.
    assert ">5<" in marked[0].replace(" ", "").replace("\n", "")


def test_a_passage_missing_from_the_program_is_said_so_and_its_place_is_named(tmp_path):
    page = _card(_act(tmp_path, "pdf_only"))
    assert "W PDF-ie na s. 3 stoi" in page and "W programie tego tekstu nie ma" in page
    assert "Tu brakuje tekstu z PDF-u" in page


def test_a_passage_only_the_program_holds_is_said_so(tmp_path):
    page = _card(_act(tmp_path, "program_only", source="", stored="dopisane przez program"))
    assert "W programie stoi" in page and "dopisane przez program" in page
    assert "tego nie ma" in page


def test_a_reworded_passage_comes_with_a_legend_for_its_marks(tmp_path):
    page = _card(_act(tmp_path, "unexplained", source="gospodar- ki", stored="gospodarki"))
    assert "Przekreślone na czerwono" in page and "<del>" in page and "<ins>" in page


def test_neighbouring_provisions_appear_only_where_the_question_is_what_stands_between(tmp_path):
    assert "Sąsiednie przepisy w tekście" not in _card(_act(tmp_path / "a", "edge_text", stored="x"))
    assert "Sąsiednie przepisy w tekście" in _card(
        _act(tmp_path / "b", "numbering_gap", stored="po pkt 1 jest od razu pkt 3"))


def test_what_a_kind_is_and_where_it_comes_from_is_printed_not_only_a_tooltip(tmp_path):
    page = _card(_act(tmp_path, "edge_text", stored="x"))
    assert "Skąd to się bierze" in page
    assert "Wiersz przy górnej lub dolnej krawędzi strony" in page


def _card_texts(html: str) -> dict[str, str]:
    """The words of each difference card, without forms, the framed PDF and tags."""
    out = {}
    for fingerprint, body in re.findall(
            r'<div class="panel diff-card" id="d-([0-9a-f]+)">(.*?)(?=<div class="panel diff-card"|<div class="pager"|</main)',
            html, flags=re.S):
        body = re.sub(r"<form.*?</form>", "", body, flags=re.S)
        # The correction editor is a page of the server, so its link goes with the forms.
        body = re.sub(r"<p class=\"small\" style=\"margin-top:.4rem\">\s*<a href=\"[^\"]*poprawka.*?</p>", "", body, flags=re.S)
        body = re.sub(r"<details class=\"ctx pdf-box\".*?</details>", "", body, flags=re.S)
        body = re.sub(r"<[^>]+>", " ", body)
        out[fingerprint] = " ".join(body.split())
    return out


def test_a_card_reads_the_same_in_the_export_as_in_the_program(tmp_path, monkeypatch):
    """The Kontrola pages are meant to look the same in the program and in the
    exported files; what an export cannot carry (forms, the framed PDF) is the
    only thing allowed to differ."""
    from polish_law_toolkit.web import export as export_mod
    from polish_law_toolkit.web.export import export_act

    monkeypatch.setattr(export_mod.EliClient, "download", lambda self, act, rend: (b"%PDF", None))
    settings = _act(tmp_path / "s", "edge_text", stored="wiersz pominięty jako nagłówek lub stopka strony")
    served = _card_texts(TestClient(create_app(settings)).get(
        "/act/DU/1992/86/roznice", params={"karta": "uwaga"}).text)
    exported = _card_texts((export_act(settings, "DU/1992/86", tmp_path / "out")
                            / "kontrola" / "roznice.html").read_text(encoding="utf-8"))
    assert served and served == {k: v for k, v in exported.items() if k in served}
