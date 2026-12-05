"""Every bracket of a change closes, and every one has a dated note (N2)."""

from __future__ import annotations

from polish_law_toolkit.verify import CHECK_LABELS
from polish_law_toolkit.verify.content import _check_bracket_closure

NOTE = "Nowe brzmienie ust. 2 w art. 1 wejdzie w życie z dn. 1.03.2027 r. (Dz. U. z 2026 r. poz. 99)."


def unit(uid, citation, text, bracket="", parent=None, number="2"):
    return {"id": uid, "parent_id": parent, "citation": citation, "bracket": bracket,
            "unit_type": "section", "number": number, "heading": None, "intro_text": None,
            "text": text, "outro_text": None, "page_from": 1}


def test_a_wording_whose_bracket_closes_and_whose_note_has_a_date_passes():
    rows = [unit(1, "art. 1 ust. 2", "<Stawka wynosi 19%.>", "wejdzie_w_zycie")]
    check = _check_bracket_closure(rows, [NOTE])
    assert check.passed and check.items == []


def test_a_less_than_sign_opened_and_never_closed_is_reported():
    rows = [unit(1, "art. 1 ust. 2", "<Stawka wynosi 19%.", "wejdzie_w_zycie")]
    check = _check_bracket_closure(rows, [NOTE])
    assert not check.passed and any("nie domknięto" in item for item in check.items)


def test_a_square_bracket_closed_twice_is_reported_too():
    rows = [unit(1, "art. 1 ust. 2", "[Stawka wynosi 19%.]]", "traci_moc")]
    assert not _check_bracket_closure(rows, [NOTE]).passed


def test_a_bracketed_wording_with_no_note_naming_it_is_reported():
    rows = [unit(1, "art. 1 ust. 2", "<Stawka wynosi 19%.>", "wejdzie_w_zycie")]
    check = _check_bracket_closure(rows, [])
    assert not check.passed and any("bez noty" in item for item in check.items)


def test_a_note_with_no_readable_date_does_not_count_as_a_note_with_a_date():
    rows = [unit(1, "art. 1 ust. 2", "<Stawka wynosi 19%.>", "wejdzie_w_zycie")]
    check = _check_bracket_closure(rows, ["Nowe brzmienie ust. 2 w art. 1 wejdzie bliżej nieokreślonego dnia"])
    assert not check.passed


def test_the_children_of_a_bracketed_unit_are_covered_by_its_bracket_and_note():
    rows = [unit(1, "art. 1 ust. 2", "<Stawka:", "wejdzie_w_zycie"),
            unit(2, "art. 1 ust. 2 pkt 1", "pierwszy;", "wejdzie_w_zycie", parent=1, number="1"),
            unit(3, "art. 1 ust. 2 pkt 2", "drugi.>", "wejdzie_w_zycie", parent=1, number="2")]
    assert _check_bracket_closure(rows, [NOTE]).passed


def test_the_check_has_a_caption_of_its_own():
    assert CHECK_LABELS["bracket_closure"] == "Domknięcie nawiasów zmian"
