"""Margin notes that used to be left "nieodczytana": reading them, and tying them to a provision.

The Kancelaria's consolidated texts print a note beside every bracketed wording, but
not always in the one form the reader first knew: dates broken by a space, dateless
notes, "jw.", ranges, an article named by a slip, a bracket on the paragraph's number
alone.  A provision in brackets whose note could not be read said "nota nieodczytana"
in the export, in eight of ten acts examined.
"""

from __future__ import annotations

import pytest

from polish_law_toolkit.margin import notes_by_citation, read_note, read_notes

ENACTED = " wchodzi w życie z dn. 10.08.2003 r. (Dz.U. z 2003 r. Nr 120, poz. 1122)"


@pytest.mark.parametrize("text,date", [
    ("Nowe brzmienie art. 5 wejdzie w życie z dn. 1.07. 2029 r. (Dz. U. z 2026 r. poz. 99).",
     "2029-07-01"),
    ("Nowe brzmienie art. 5 wchodzi w życie z dniem 1.01.2027 r.", "2027-01-01"),
])
def test_a_date_broken_by_a_space_or_introduced_by_z_dniem_is_still_a_date(text, date):
    reading = read_note(text)
    assert (reading.kind, reading.effective_date, reading.target) == ("zapowiedz_zmiany", date, "art. 5")


def test_a_renumbering_note_is_read_as_a_change_of_its_own():
    reading = read_note("Ozn. § 2 w art. 3 wejdzie w życie z dn. 1.01.2027 r. (Dz. U. z 2026 r. poz. 99).")
    assert (reading.change, reading.target, reading.effective_date) == ("oznaczenie", "art. 3 § 2", "2027-01-01")


def test_a_note_with_no_date_still_names_its_provision_but_dates_nothing():
    reading = read_note("Nowe brzmienie § 3 w art. 147 wchodzi w życie po upływie 7 dni od dnia ogłoszenia")
    assert reading.kind == "inne" and reading.targets == ("art. 147 § 3",)
    assert not reading.effective_date
    assert read_note("§ 4 w art. 6 skreślony").targets == ("art. 6 § 4",)


def test_a_comma_set_for_the_full_stop_after_art_is_read_as_the_abbreviation():
    assert read_note("nowe brzmienie § 3 w art, 147" + ENACTED).target == "art. 147 § 3"


@pytest.mark.parametrize("text,targets", [
    ("Dodane art. 65a 65b" + ENACTED, ("art. 65a", "art. 65b")),
    ("Dodane art. 65a–65c" + ENACTED, ("art. 65a", "art. 65b", "art. 65c")),
    ("Nowe brzmienie art. 5, 7–9" + ENACTED, ("art. 5", "art. 7", "art. 8", "art. 9")),
])
def test_ranges_and_spaced_lists_of_numbers_name_every_provision_in_them(text, targets):
    assert read_note(text).targets == targets


def test_one_note_for_two_articles_names_the_provisions_of_both():
    reading = read_note("nowe brzmienie § 4 w art. 226 oraz w art. 227: nowe brzmienie § 1 i 3" + ENACTED)
    assert reading.targets == ("art. 226 § 4", "art. 227 § 1", "art. 227 § 3")
    assert reading.effective_date == "2003-08-10"


def test_jw_takes_the_date_and_the_act_of_the_note_before_it():
    first, second = read_notes(["Dodany § 3 w art. 5" + ENACTED,
                                "dodany § 2 w art. 277 wchodzi w życie jw."])
    assert (second.kind, second.target) == ("zapowiedz_zmiany", "art. 277 § 2")
    assert (second.effective_date, second.amending_eli) == (first.effective_date, first.amending_eli)


def test_jw_with_nothing_above_it_dates_nothing():
    (reading,) = read_notes(["dodany § 2 w art. 277 wchodzi w życie jw."])
    assert reading.kind == "inne" and not reading.effective_date


# -------------------------------------------------- a note finds the provision it is beside


def _rows():
    return [
        {"id": 1, "parent_id": None, "citation": "art. 3b", "bracket": "", "text": ""},
        {"id": 2, "parent_id": 1, "citation": "art. 3b § 2", "bracket": "wejdzie_w_zycie", "text": "<§ 2. Wzór>"},
        {"id": 3, "parent_id": 2, "citation": "art. 3b § 2 pkt 1", "bracket": "", "text": "dane"},
        {"id": 4, "parent_id": 1, "citation": "art. 3b § 3", "bracket": "wejdzie_w_zycie", "text": "<§ 3. Wydając>"},
    ]


def _note(text, **extra):
    return {"kind": read_note(text).kind, "target": read_note(text).target, "text": text, **extra}


SLIP = "Nowe brzmienia ust. 2 i 3 w art. 13b wejdą w życie z dn. 1.01.2027 r. (Dz. U. z 2026 r. poz. 1098)."


def test_a_note_naming_no_provision_that_exists_is_still_found_beside_its_bracket():
    """The Ordynacja's note says art. 13b for art. 3b; it stands beside § 2 of art. 3b."""
    assert "art. 3b § 2" not in notes_by_citation(_rows(), [_note(SLIP)])
    said = notes_by_citation(_rows(), [_note(SLIP, beside=[2])])
    assert said["art. 3b § 2"] == SLIP and said["art. 3b § 2 pkt 1"] == SLIP


def test_a_note_beside_the_text_of_an_unbracketed_point_reaches_the_bracket_above_it():
    said = notes_by_citation(_rows(), [_note(SLIP, beside=[3])])
    assert said["art. 3b § 2"] == SLIP


def test_a_provision_a_note_names_keeps_that_note_whatever_stands_beside_it():
    named = "Nowe brzmienie § 2 w art. 3b wejdzie w życie z dn. 1.01.2027 r. (Dz. U. z 2026 r. poz. 1)."
    other = _note(SLIP, beside=[2])
    said = notes_by_citation(_rows(), [_note(named), other])
    assert said["art. 3b § 2"] == named


def test_a_bracket_printed_below_a_misnamed_note_takes_that_note():
    """§ 3 stands further down the page than the note, with no note of its own."""
    said = notes_by_citation(_rows(), [_note(SLIP, beside=[2], following=[2, 3, 4])])
    assert said["art. 3b § 3"] == SLIP


def test_a_note_that_named_its_provisions_rightly_is_never_lent_to_the_bracket_below_it():
    right = "Nowe brzmienie § 2 w art. 3b wejdzie w życie z dn. 1.01.2027 r. (Dz. U. z 2026 r. poz. 1)."
    said = notes_by_citation(_rows(), [_note(right, following=[2, 4])])
    assert "art. 3b § 3" not in said


def test_the_nearest_note_above_decides_and_a_correct_one_in_between_shuts_the_others_out():
    right = "Nowe brzmienie § 2 w art. 3b wejdzie w życie z dn. 1.01.2027 r. (Dz. U. z 2026 r. poz. 1)."
    said = notes_by_citation(_rows(), [_note(SLIP, following=[2, 4]), _note(right, following=[4])])
    assert "art. 3b § 3" not in said


def test_a_paragraph_whose_bracket_holds_only_its_number_takes_the_note_of_its_neighbour():
    rows = [
        {"id": 1, "parent_id": None, "citation": "art. 277", "bracket": "", "text": ""},
        {"id": 2, "parent_id": 1, "citation": "art. 277 § 1", "bracket": "wejdzie_w_zycie", "text": "<> Opłaty są pobierane"},
        {"id": 3, "parent_id": 1, "citation": "art. 277 § 2", "bracket": "wejdzie_w_zycie", "text": "<W sprawach zwrotów>"},
    ]
    said = notes_by_citation(rows, [_note("dodany § 2 w art. 277" + ENACTED)])
    assert said["art. 277 § 1"] == said["art. 277 § 2"]


def test_a_bracket_no_note_reaches_by_any_route_keeps_saying_so():
    assert "art. 3b § 3" not in notes_by_citation(_rows(), [])


# ------------------------------------------------------ the database tells what stands beside


def test_the_stored_notes_tell_which_units_stand_beside_them_and_below_them(tmp_path):
    from helpers.acts import store
    from polish_law_toolkit.db import Database
    from polish_law_toolkit.diffing import SourceLine

    with Database(tmp_path / "acts.sqlite3") as db:
        act_id, text_id, _ = store(db)
        units = {u["citation"]: u["id"] for u in db.get_units(text_id)}
        art, ust2, pkt1 = units["art. 1 ust. 1"], units["art. 1 ust. 2"], units["art. 1 ust. 2 pkt 1"]
        db.insert_margin_notes(act_id, text_id, [
            "Nowe brzmienie ust. 2 w art. 1 wejdzie w życie z dn. 1.03.2027 r. (Dz. U. z 2026 r. poz. 99)."])

        def source(ordinal, page, y0, y1, *, unit=None, kind="body", note=None):
            return SourceLine(ordinal=ordinal, page=page, text="x", role="margin" if kind == "margin" else "text",
                              unit_id=unit, x0=60.0, y0=y0, x1=300.0, y1=y1, kind=kind, note_number=note)

        db.replace_source_lines(act_id, text_id, [
            source(0, 1, 700.0, 712.0, unit=art),                      # above the note
            source(1, 1, 580.0, 592.0, unit=ust2),                     # beside the note
            source(2, 1, 500.0, 512.0, unit=pkt1),                     # below it
            source(3, 2, 580.0, 592.0, unit=pkt1),                     # same height, another page
            source(4, 1, 570.0, 600.0, kind="margin", note=1),         # the note itself
        ])
        db.conn.commit()
        (note,) = db.get_margin_notes(text_id)
    assert list(note["beside"]) == [ust2]
    assert list(note["following"]) == [ust2, pkt1]
