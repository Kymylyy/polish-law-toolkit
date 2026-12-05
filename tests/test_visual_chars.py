"""A font that decodes wrongly: the same character read as another, over and over."""

from __future__ import annotations

from helpers.acts import store
from polish_law_toolkit.db import Database
from polish_law_toolkit.visual.chars import confusions
from polish_law_toolkit.visual.check import visual_check


def page(n, seen, swapped=None):
    return {"page": n, "chars": {"seen": seen, "swapped": swapped or {}}}


def test_a_systematic_substitution_over_several_pages_is_reported():
    pages = [page(n, {"Û": 10}, {"Û": {"ó": 9}}) for n in (1, 2, 3)]
    (found,) = confusions(pages)
    assert (found.stored, found.seen, found.times, found.of, found.pages) == \
        ("Û", "ó", 27, 30, 3)


def test_single_misreadings_stay_under_the_threshold():
    pages = [page(n, {"ł": 30}, {"ł": {"l": 1}}) for n in (1, 2, 3)]
    assert confusions(pages) == []


def test_two_pages_are_too_few():
    pages = [page(n, {"Û": 30}, {"Û": {"ó": 29}}) for n in (1, 2)]
    assert confusions(pages) == []


def test_too_little_evidence_is_not_reported_even_when_every_instance_differs():
    pages = [page(n, {"Û": 2}, {"Û": {"ó": 2}}) for n in (1, 2, 3)]
    assert confusions(pages) == []


def test_a_character_read_as_many_different_ones_is_noise_not_a_rule():
    pages = [page(n, {"ą": 10}, {"ą": {"a": 2, "q": 2, "o": 1}}) for n in (1, 2, 3)]
    assert confusions(pages) == []


def test_the_act_gets_an_element_of_its_own_with_no_page_to_link(tmp_path):
    with Database(tmp_path / "a.sqlite3") as db:
        _, text_id, _ = store(db)
        db.replace_page_visual(text_id, "r", "0.2.0", [
            {**page(n, {"Û": 10}, {"Û": {"ó": 9}}), "ink_ratio": 0.0, "blobs": [],
             "ocr_status": "ok", "ocr_method": "wiersze"} for n in (1, 2, 3)])
        check = visual_check(db, text_id)
    assert not check.passed
    assert len(check.items) == 1
    assert check.items[0].startswith(
        "znaki — „Û” w tekście, na obrazie „ó” (27 z 30, 3 strony): dekodowanie fontu")
    # Only the OCR says so: a hint, and the item says that (K15.1, K18.1).
    assert "tylko OCR" in check.items[0]
