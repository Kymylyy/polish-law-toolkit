"""The OCR as the judge of a wrongly decoded letter, and what is explained on its word (K15.1, K18.1)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from helpers.acts import store
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.diffing import Difference
from polish_law_toolkit.verify.independent import _encoding_errors
from polish_law_toolkit.visual.chars import Confusion
from polish_law_toolkit.visual.check import (ocr_explained, ocr_explained_fingerprint,
                                   visual_check)
from polish_law_toolkit.visual.judge import judge, pdfium_pairs
from polish_law_toolkit.web.app import create_app

KONTROLA = "/act/DU/1992/86/kontrola"
WIZUALNA = "/act/DU/1992/86/wizualna"
ROZNICE = "/act/DU/1992/86/roznice"


def confusion(stored="∏", seen="ł"):
    return Confusion(stored, seen, times=27, of=30, pages=3)


def encoding_diff(bad="∏", good="ł", **kw):
    return {"kind": "encoding_error", "id": 5, "page": 3, "unit_id": None,
            "source_text": f"plik drukuje „{good}”",
            "stored_text": f"zapisano „{bad}” zamiast „{good}”: 31 słów, s. 3, np. „dzia{bad}alno”",
            **kw}


# ------------------------------------------------------------------- the judge

def test_ocr_and_pdfium_reading_the_same_letter_against_the_importer_is_confirmed():
    (verdict,) = judge([confusion()], [encoding_diff()])
    assert verdict.confirmed and verdict.level == "potwierdzone"
    assert verdict.readers == {"importer": "∏", "pdfium": "ł", "ocr": "ł"}


def test_ocr_alone_against_the_importer_stays_a_hint_whatever_the_count():
    (verdict,) = judge([confusion()], [])
    assert not verdict.confirmed and verdict.level == "wskazowka"
    assert verdict.readers["pdfium"] is None


def test_pdfium_finding_another_letter_for_the_character_does_not_confirm_the_ocrs():
    (verdict,) = judge([confusion()], [encoding_diff(good="ś")])
    assert verdict.level == "wskazowka"


def test_a_difference_of_another_kind_confirms_nothing():
    (verdict,) = judge([confusion()], [encoding_diff(kind="pdf_only")])
    assert verdict.level == "wskazowka"


def test_the_pairs_are_compared_without_regard_to_case():
    # The OCR statistics are made of lower-cased words, the stored character may not be.
    (verdict,) = judge([confusion("û", "ó")], [encoding_diff("Û", "Ó")])
    assert verdict.confirmed


def test_the_judge_reads_the_sentence_the_independent_reading_writes():
    """Pins the wording `judge` parses: change one and the other, together."""
    rows = [{"id": 1, "page_from": 3, "heading": None, "intro_text": None,
             "text": "dzia∏alno", "outro_text": None, "citation": "art. 1"}]
    (found,) = _encoding_errors(rows, [("∏", "ł", 31)])
    assert pdfium_pairs([{"kind": found.kind, "stored_text": found.stored_text}]) == {("∏", "ł")}


# ----------------------------------------------------- the check and its items

def page(n, seen, swapped, **kw):
    return {"page": n, "chars": {"seen": seen, "swapped": swapped}, "ink_ratio": 0.0,
            "blobs": [], "ocr_status": "ok", "ocr_method": "wiersze", **kw}


def swapped_pages():
    return [page(n, {"∏": 10}, {"∏": {"ł": 9}}) for n in (1, 2, 3)]


@pytest.fixture
def db(tmp_path):
    with Database(tmp_path / "a.sqlite3") as database:
        yield database


def test_a_letter_both_ocr_and_pdfium_read_otherwise_makes_the_check_a_finding_for_a_person(db):
    act_id, text_id, _ = store(db)
    db.replace_page_visual(text_id, "r", "0.3.0", swapped_pages())
    db.replace_diffs(act_id, text_id, [Difference(
        None, 3, "encoding_error", "plik drukuje „ł”",
        "zapisano „∏” zamiast „ł”: 31 słów, s. 3, np. „dzia∏alno”")])
    check = visual_check(db, text_id)
    assert not check.soft and not check.passed
    assert "potwierdzone przez dwa czytniki" in check.items[0]
    assert "PDFium i OCR czytają „ł”, importer zapisał „∏”" in check.items[0]
    assert "wymaga uwagi" in check.detail


def test_a_letter_only_the_ocr_reads_otherwise_leaves_the_check_soft_and_says_why(db):
    _, text_id, _ = store(db)
    db.replace_page_visual(text_id, "r", "0.3.0", swapped_pages())
    check = visual_check(db, text_id)
    assert check.soft and not check.passed
    assert "tylko OCR" in check.items[0] and "wskazówka, nie rozstrzygnięcie" in check.items[0]


def test_the_stored_text_is_not_changed_by_either_verdict(db):
    act_id, text_id, _ = store(db)
    before = [u["text"] for u in db.get_units(text_id)]
    db.replace_page_visual(text_id, "r", "0.3.0", swapped_pages())
    visual_check(db, text_id)
    assert [u["text"] for u in db.get_units(text_id)] == before


# ------------------------------------------------ explained on the OCR's word

def explained(why="cyfra_jako_litera", **kw):
    return {"kind": "ocr_misread", "level": "wyjasnione", "ordinal": 0, "unit_id": None,
            "box": [1, 2, 3, 4], "ocr": "lb", "stored": "1b. Przepis", "words": ["1"],
            "confidence": 90, "why": why, **kw}


def test_what_the_program_explained_on_the_ocr_alone_is_listed_with_its_reason(db):
    _, text_id, _ = store(db)
    db.replace_page_visual(text_id, "r", "0.3.0", [
        page(2, {}, {}, findings=[explained()]),
        page(5, {}, {}, findings=[explained("slowa_razem", ocr="aw", words=["aw"])])])
    items = ocr_explained(db, text_id)
    assert [(i["page"], i["why"]) for i in items] == [(2, "cyfra_jako_litera"), (5, "slowa_razem")]
    assert "opiera się tylko na odczycie z obrazu" in items[0]["reason"]


def test_an_explanation_is_not_a_finding_of_the_check_but_the_check_mentions_it(db):
    _, text_id, _ = store(db)
    db.replace_page_visual(text_id, "r", "0.3.0", [page(2, {}, {}, findings=[explained()])])
    check = visual_check(db, text_id)
    assert check.passed and check.items == []
    assert "wyjaśnione na podstawie samego OCR: 1" in check.detail


def test_the_approval_of_the_list_is_lost_when_the_list_changes():
    one = [{"page": 2, "why": "a", "words": ["1"], "ocr": "lb", "stored": "1b"}]
    two = one + [{"page": 3, "why": "a", "words": ["1"], "ocr": "lc", "stored": "1c"}]
    assert ocr_explained_fingerprint(one) == ocr_explained_fingerprint(list(one))
    assert ocr_explained_fingerprint(one) != ocr_explained_fingerprint(two)


@pytest.fixture
def settings(tmp_path):
    s = Settings(root=tmp_path)
    s.ensure_dirs()
    return s


def test_the_ocr_explanations_are_listed_on_the_ocr_tab_and_nowhere_else(settings):
    with Database(settings.database_url) as database:
        _, text_id, _ = store(database, source_lines=True)
        database.replace_page_visual(text_id, "r", "0.3.0", [
            page(2, {}, {}, findings=[explained()])])
        database.conn.commit()
    client = TestClient(create_app(settings))
    body = client.get(WIZUALNA).text
    assert 'id="wyjasnione-ocr"' in body
    assert "zatwierdza je dopiero człowiek" in body
    assert "zatwierdź wyjaśnienia z OCR" in body
    # Not among the differences of the import, nor counted into their cards,
    # nor on the summary: those are about the file, not about a second reader.
    differences = client.get(ROZNICE, params={"karta": "wyjasnione"}).text
    assert "Wyjaśnione przez program (0)" in differences
    for other in (differences, client.get(KONTROLA).text):
        assert 'id="wyjasnione-ocr"' not in other
        assert "zatwierdź wyjaśnienia z OCR" not in other
        assert "OCR" not in other.split("<main", 1)[-1].split("</main>")[0]


def test_a_person_can_approve_the_ocr_explanations_and_take_the_approval_back(settings):
    with Database(settings.database_url) as database:
        _, text_id, _ = store(database, source_lines=True)
        database.replace_page_visual(text_id, "r", "0.3.0", [
            page(2, {}, {}, findings=[explained()])])
        database.conn.commit()
        fingerprint = ocr_explained_fingerprint(ocr_explained(database, text_id))
    client = TestClient(create_app(settings))
    client.post(KONTROLA + "/kontrola-zbadana", follow_redirects=False,
                data={"fingerprint": fingerprint, "name": "visual_ocr_explained"})
    body = client.get(WIZUALNA).text
    assert "cofnij zatwierdzenie" in body
    client.post(KONTROLA + "/kontrola-cofnij", follow_redirects=False,
                data={"fingerprint": fingerprint})
    assert "zatwierdź wyjaśnienia z OCR" in client.get(WIZUALNA).text
