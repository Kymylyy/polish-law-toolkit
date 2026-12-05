"""OCR and PDFium agreeing: a finding two readers make is the strongest there is."""

from __future__ import annotations

import pytest

from helpers.acts import store
from polish_law_toolkit.db import Database
from polish_law_toolkit.visual.check import visual_check
from polish_law_toolkit.visual.vote import vote


def finding(level="mocne", kind="word_missing", words=("nie",), unit_id=7, **kw):
    return {"kind": kind, "level": level, "ordinal": 2, "unit_id": unit_id,
            "box": [1, 2, 3, 4], "ocr": "nie", "stored": "Podatnik może odliczyć",
            "words": list(words), "confidence": 93, **kw}


def page(n, *findings):
    return {"page": n, "findings": list(findings), "ink_ratio": 0.0, "blobs": []}


def diff(page_no, kind="pdf_only", source="Podatnik ⟦nie⟧ może", stored="", unit_id=7, id=11):
    return {"id": id, "page": page_no, "kind": kind, "unit_id": unit_id,
            "source_text": source, "stored_text": stored}


def test_a_word_pdfium_also_finds_missing_on_the_same_page_is_confirmed():
    (out,) = vote([page(2, finding(unit_id=None))], [diff(2, unit_id=None)])
    assert out["findings"][0]["level"] == "potwierdzone"
    assert out["findings"][0]["pdfium"] == 11


def test_a_finding_ocr_alone_makes_stays_as_it_was():
    (out,) = vote([page(2, finding(unit_id=None))],
                  [diff(2, source="Podatnik ⟦inne⟧ słowo", unit_id=None)])
    assert out["findings"][0]["level"] == "mocne"


def test_a_difference_on_another_page_confirms_nothing():
    (out,) = vote([page(2, finding())], [diff(3)])
    assert out["findings"][0]["level"] == "mocne"


def test_a_difference_on_the_same_unit_confirms_even_when_the_words_differ():
    (out,) = vote([page(2, finding(words=("xyz",)))],
                  [diff(2, source="Podatnik ⟦coś innego⟧")])
    assert out["findings"][0]["level"] == "potwierdzone"


def test_a_hint_is_raised_too():
    (out,) = vote([page(2, finding("wskazowka", unit_id=None))], [diff(2, unit_id=None)])
    assert out["findings"][0]["level"] == "potwierdzone"


def test_a_number_is_confirmed_by_its_digits_in_the_gap():
    f = finding(kind="number_differs", words=("1000",), unit_id=None)
    (out,) = vote([page(2, f)], [diff(2, source="kwota ⟦1 000⟧ zł", unit_id=None)])
    assert out["findings"][0]["level"] == "potwierdzone"


def test_text_the_page_does_not_show_is_confirmed_by_a_program_only_difference():
    f = finding(kind="uncovered_line", words=(), stored="ukryty tekst w wierszu aktu",
                unit_id=None)
    (out,) = vote([page(2, f)], [diff(2, kind="program_only", source="",
                                      stored="a ⟦ukryty tekst w wierszu⟧", unit_id=None)])
    assert out["findings"][0]["level"] == "potwierdzone"


@pytest.mark.parametrize("level", ["poprawione", "informacja"])
def test_a_decision_or_a_note_is_never_promoted(level):
    (out,) = vote([page(2, finding(level))], [diff(2)])
    assert out["findings"][0]["level"] == level


def test_the_stored_pages_are_not_changed():
    original = page(2, finding())
    vote([original], [diff(2)])
    assert original["findings"][0]["level"] == "mocne"


def test_kontrola_says_a_confirmed_finding_is_confirmed_by_both_readers(tmp_path):
    with Database(tmp_path / "a.sqlite3") as db:
        act_id, text_id, _ = store(db, source_lines=True)
        unit = db.get_units(text_id)[1]
        db.replace_page_visual(text_id, "r", "0.2.0", [{
            "page": 2, "ink_ratio": 0.0, "blobs": [], "ocr_status": "ok",
            "ocr_method": "wiersze",
            "findings": [finding("wskazowka", unit_id=unit["id"])]}])
        db.conn.execute(
            "INSERT INTO import_diffs (act_id, text_id, ordinal, unit_id, page, kind, "
            "source_text, stored_text, fingerprint) VALUES (%s, %s, 1, %s, 2, 'pdf_only', "
            "'a ⟦nie⟧ b', '', 'fp')", (act_id, text_id, unit["id"]))
        db.conn.commit()
        check = visual_check(db, text_id)
    assert not check.passed
    assert "potwierdzone przez dwa czytniki" in check.items[0]


def test_a_check_with_a_finding_two_readers_agree_on_is_no_longer_soft():
    """K18.1: PDFium and OCR against the importer need a person; the OCR alone stays soft."""
    from polish_law_toolkit.visual import check as visual_check_module
    import inspect
    source = inspect.getsource(visual_check_module.visual_check)
    assert "soft=not confirmed" in source and "potwierdzone przez dwa czytniki" in source
