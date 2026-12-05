"""A margin note read into fields (N4)."""

from __future__ import annotations

import pytest

from polish_law_toolkit.margin import read_note


@pytest.mark.parametrize("text,change,target,date,eli", [
    ("Nowe brzmienie pkt 4 w ust. 1 w art. 3 wejdzie w życie z dn. 1.03.2017 r. (Dz. U. z 2016 r. poz. 1948).",
     "nowe_brzmienie", "art. 3 ust. 1 pkt 4", "2017-03-01", "DU/2016/1948"),
    ("Dodany pkt 3a i 3b w § 6 w art. 70 wejdzie w życie z dn. 8.07.2026 r. (Dz. U. z 2026 r. poz. 473).",
     "dodany", "art. 70 § 6 pkt 3a", "2026-07-08", "DU/2026/473"),
    ("Zmiany w § 30d w art. 53 wejdą w życie z dn. 1.01.2027 r. (Dz. U. z 2026 r. poz. 1098).",
     "zmiana", "art. 53 § 30d", "2027-01-01", "DU/2026/1098"),
    ("Nowe brzmienie ust. 6a oraz dodany ust. 6b w art. 82 wejdą w życie z dn. 1.10.2026 r. (Dz. U. z 2026 r. poz. 846).",
     "nowe_brzmienie", "art. 82 ust. 6a", "2026-10-01", "DU/2026/846"),
    ("Przepis uchylający ust. 1 w art. 77 wejdzie w życie z dn. 1.07.2024 r. (Dz. U. z 2023 r. poz. 1570).",
     "uchylenie", "art. 77 ust. 1", "2024-07-01", "DU/2023/1570"),
])
def test_a_note_of_the_fixed_pattern_is_read_into_what_when_and_by_which_act(
        text, change, target, date, eli):
    reading = read_note(text)
    assert (reading.kind, reading.change, reading.target) == ("zapowiedz_zmiany", change, target)
    assert (reading.effective_date, reading.amending_eli) == (date, eli)


@pytest.mark.parametrize("text,targets", [
    ("Dodany § 3a oraz nowe brzmienie § 4 w art. 138 wejdą w życie z dn. 26.12.2026 r. (Dz. U. z 2026 r. poz. 846).",
     ("art. 138 § 3a", "art. 138 § 4")),
    ("Dodane § 5a i 5b w art. 138 wejdą w życie z dn. 26.12.2026 r. (Dz. U. z 2026 r. poz. 846).",
     ("art. 138 § 5a", "art. 138 § 5b")),
    ("Zmiany w ust. 1, 2 i 3 w art. 7 wejdą w życie z dn. 1.03.2027 r. (Dz. U. z 2026 r. poz. 99).",
     ("art. 7 ust. 1", "art. 7 ust. 2", "art. 7 ust. 3")),
])
def test_a_note_naming_several_provisions_is_read_for_every_one_of_them(text, targets):
    assert read_note(text).targets == targets
    assert read_note(text).target == targets[0]


def test_the_basis_note_is_its_own_kind():
    assert read_note("Opracowano na podstawie: t.j. Dz. U. z 2025 r. poz. 111").kind == "opracowano_na_podstawie"


@pytest.mark.parametrize("text", [
    "wdne.j d1z3ie.0 w2. 2ż0y2c3ie rz.",     # two notes' letters mixed together
    "4) 5)",                                    # footnote marks, not a note
    "Nowe brzmienie art. 5 wejdzie bliżej nieokreślonego dnia",
    "",
])
def test_a_note_that_does_not_read_stays_other_instead_of_being_guessed_at(text):
    assert read_note(text).kind == "inne" and not read_note(text).effective_date


def test_stored_notes_carry_their_fields_and_are_tied_to_the_provision_they_name(tmp_path):
    from polish_law_toolkit.db import Database
    from helpers.acts import store

    with Database(tmp_path / "acts.sqlite3") as db:
        act_id, text_id, _ = store(db)
        db.insert_margin_notes(act_id, text_id, [
            "Nowe brzmienie pkt 1 w ust. 2 w art. 1 wejdzie w życie z dn. 1.03.2027 r. (Dz. U. z 2026 r. poz. 99).",
            "wdne.j d1z3ie.0 w2. 2ż0y2c3ie rz.",
        ])
        db.conn.commit()
        notes = db.get_margin_notes(text_id)
    first, second = notes
    assert (first["kind"], first["change"], first["effective_date"], first["amending_eli"]) == (
        "zapowiedz_zmiany", "nowe_brzmienie", "2027-03-01", "DU/2026/99")
    assert first["target"] == "art. 1 ust. 2 pkt 1" and first["unit_id"] is not None
    assert second["kind"] == "inne" and second["unit_id"] is None


# ------------------------------------------------ what a wording is on a given day (N1, N8)


@pytest.mark.parametrize("bracket,date,day,state", [
    ("", None, "2026-10-01", "obowiazuje"),
    ("wejdzie_w_zycie", "2026-07-01", "2026-10-01", "obowiazuje"),   # the date has passed
    ("wejdzie_w_zycie", "2027-01-01", "2026-10-01", "oczekuje"),
    ("traci_moc", "2026-07-01", "2026-10-01", "wygasle"),
    ("traci_moc", "2027-01-01", "2026-10-01", "obowiazuje"),
    ("traci_moc", None, "2026-10-01", "nieznany"),
    ("wejdzie_w_zycie", None, "2026-10-01", "nieznany"),
])
def test_a_wording_applies_by_the_bracket_and_the_date_against_the_day_it_is_read(
        bracket, date, day, state):
    from polish_law_toolkit.margin import wording_state

    assert wording_state(bracket, date, day) == state


def test_a_bracket_over_three_provisions_gives_all_three_a_state_from_one_note():
    from polish_law_toolkit.margin import wording_states

    rows = [{"id": 1, "parent_id": None, "citation": "art. 5", "bracket": "wejdzie_w_zycie"},
            {"id": 2, "parent_id": 1, "citation": "art. 5 ust. 1", "bracket": "wejdzie_w_zycie"},
            {"id": 3, "parent_id": 1, "citation": "art. 5 ust. 2", "bracket": "wejdzie_w_zycie"},
            {"id": 4, "parent_id": None, "citation": "art. 6", "bracket": ""}]
    notes = [{"kind": "zapowiedz_zmiany", "target": "art. 5", "effective_date": "2027-01-01"}]
    assert wording_states(rows, notes, "2026-10-01") == {1: "oczekuje", 2: "oczekuje", 3: "oczekuje"}
    assert wording_states(rows, notes, "2027-02-01") == {1: "obowiazuje", 2: "obowiazuje", 3: "obowiazuje"}


def test_notes_that_name_a_current_authority_or_a_repealed_provision_have_kinds_of_their_own():
    from polish_law_toolkit.margin import read_note
    assert read_note("Ad Ministra Finansów obecnie: Minister Rozwoju i Finansów").kind == "ad_obecnie"
    assert read_note("Przepis utracił moc z dn. 1.01.2024 r.").kind == "utracila_moc"
    assert read_note("Nowe brzmienie ust. 1 w art. 3 wejdzie w życie z dn. 1.03.2027 r.").kind == "zapowiedz_zmiany"


def test_bracketed_words_inside_a_provision_are_chosen_by_the_day_and_indices_are_left_alone():
    from polish_law_toolkit.margin import inline_spans, text_on_day
    text = "odrzucenia faktury w przypadku jej niezgodności z wzorem, [o którym mowa w art. 106nc ust. 3] <o którym mowa w art. 106gb ust. 8>, oraz 398[4]"
    assert [s[2] for s in inline_spans(text)] == ["traci_moc", "wejdzie_w_zycie"]
    before = text_on_day(text, "2024-07-01", "2024-01-16")
    after = text_on_day(text, "2024-07-01", "2024-07-02")
    assert "106nc ust. 3" in before and "106gb" not in before and "398[4]" in before
    assert "106gb ust. 8" in after and "106nc" not in after
    assert text_on_day(text, None, "2024-07-02") == text      # no date: nothing is chosen


def test_a_bracket_spanning_three_provisions_gives_all_three_the_same_status():
    """N8: the "[" opened before ust. 1 and closed after ust. 3 covers every one of them."""
    from polish_law_toolkit.margin import wording_states
    rows = [{"id": i, "parent_id": 1 if i > 1 else None, "citation": f"art. 5 ust. {i - 1}" if i > 1 else "art. 5",
             "bracket": "traci_moc" if i > 1 else ""} for i in (1, 2, 3, 4)]
    notes = [{"kind": "zapowiedz_zmiany", "target": "art. 5", "effective_date": "2027-01-01"}]
    for row in rows:
        row["bracket"] = "traci_moc" if row["id"] == 1 else "traci_moc"
    assert set(wording_states(rows, notes, "2026-06-01").values()) == {"obowiazuje"}
    assert set(wording_states(rows, notes, "2027-02-01").values()) == {"wygasle"}


def test_a_note_whose_glyphs_overlap_in_the_file_is_reported_as_unreadable_not_kept_as_a_mixture():
    """N5 / N8: the mixture of letters is not stored as if it were a note with a date."""
    from polish_law_toolkit.margin import read_note
    garbled = read_note("wdne.j d1z3ie.0 w2. 2ż0y2c3ie rz.")
    assert garbled.kind == "inne" and not garbled.effective_date and not garbled.target


def test_a_notes_target_has_the_address_of_the_provision_it_names():
    """N4: target as text and as a path, so a note can be tied to a unit without a parse."""
    from polish_law_toolkit.margin import read_note, target_path
    assert target_path("art. 3 ust. 1 pkt 4") == "art_3/ust_1/pkt_4"
    assert target_path("art. 24m § 2") == "art_24m/par_2"
    note = read_note("Nowe brzmienie pkt 4 w ust. 1 w art. 3 wejdzie w życie z dn. 1.03.2027 r. (Dz. U. z 2026 r. poz. 99).")
    assert target_path(note.target) == "art_3/ust_1/pkt_4"


def _rows(*citations):
    """Unit rows as the matchers read them: an id, a citation and the parent it hangs under."""
    rows, parents = [], {}
    for number, citation in enumerate(citations, 1):
        steps = citation.rsplit(" ", 2)
        parent = next((r for r in reversed(rows) if citation.startswith(r["citation"] + " ")), None)
        parents[number] = parent
        rows.append({"id": number, "citation": citation, "parent_id": parent["id"] if parent else None,
                     "bracket": "wejdzie_w_zycie", "text": "", "intro_text": "", "outro_text": ""})
    return rows


NOTE_PKT_8 = {"kind": "zapowiedz_zmiany", "target": "art. 1a pkt 8", "effective_date": "2027-01-01",
              "text": "Dodany pkt 8 w art. 1a wejdzie w życie z dn. 1.01.2027 r. (Dz. U. z 2026 r. poz. 1354)."}


def test_a_note_that_leaves_out_the_paragraph_is_tied_to_the_point_under_it():
    # Art. 1a opens with "1." and the Kancelaria still names "pkt 8 w art. 1a" (DU/1991/31).
    from polish_law_toolkit.margin import notes_by_citation, wording_states

    rows = _rows("art. 1a", "art. 1a ust. 1", "art. 1a ust. 1 pkt 8", "art. 1a ust. 1 pkt 9")
    assert notes_by_citation(rows, [NOTE_PKT_8]) == {
        "art. 1a ust. 1 pkt 8": NOTE_PKT_8["text"]}
    assert wording_states(rows, [NOTE_PKT_8], "2026-11-24")[3] == "oczekuje"


def test_a_target_that_fits_two_provisions_is_not_tied_to_either():
    from polish_law_toolkit.margin import notes_by_citation

    rows = _rows("art. 1a", "art. 1a ust. 1", "art. 1a ust. 1 pkt 8", "art. 1a ust. 2", "art. 1a ust. 2 pkt 8")
    assert notes_by_citation(rows, [NOTE_PKT_8]) == {}


@pytest.mark.parametrize("text,targets", [
    # DU/2016/1947: one note for a run of articles, printed beside the first.
    ("Dodane art. 35ca-35cc wejdą w życie z dn. 1.01.2027 r. (Dz. U. z 2026 r. poz. 1098).",
     ("art. 35ca", "art. 35cb", "art. 35cc")),
    ("Dodane art. 35ca–35cc wejdą w życie z dn. 1.01.2027 r. (Dz. U. z 2026 r. poz. 1098).",
     ("art. 35ca", "art. 35cb", "art. 35cc")),
    ("Zmiany w ust. 2-4 w art. 7 wejdą w życie z dn. 1.03.2027 r. (Dz. U. z 2026 r. poz. 99).",
     ("art. 7 ust. 2", "art. 7 ust. 3", "art. 7 ust. 4")),
    # A run that cannot be counted keeps its two ends and invents nothing between them.
    ("Dodane art. 3-3a wejdą w życie z dn. 1.03.2027 r. (Dz. U. z 2026 r. poz. 99).",
     ("art. 3", "art. 3a")),
])
def test_a_note_naming_a_range_names_every_provision_in_it(text, targets):
    assert read_note(text).targets == targets


def test_every_article_of_a_range_and_the_paragraphs_under_it_carry_the_note():
    from polish_law_toolkit.margin import notes_by_citation

    note = {"kind": "zapowiedz_zmiany", "target": "art. 35ca", "effective_date": "2027-01-01",
            "text": "Dodane art. 35ca-35cc wejdą w życie z dn. 1.01.2027 r. (Dz. U. z 2026 r. poz. 1098)."}
    rows = _rows("art. 35ca", "art. 35cb", "art. 35cc", "art. 35cc ust. 1", "art. 35d")
    assert set(notes_by_citation(rows, [note])) == {
        "art. 35ca", "art. 35cb", "art. 35cc", "art. 35cc ust. 1"}


@pytest.mark.parametrize("text,targets", [
    # DU/2018/647: a change worded between two provisions of one article.
    ("Nowe brzmienie ust. 1 i zmiana w ust. 2 w art. 26 wejdą w życie z dn. 1.11.2028 r. (Dz. U. z 2026 r. poz. 507).",
     ("art. 26 ust. 1", "art. 26 ust. 2")),
    # DU/1999/999: a comma instead of "i" between two of them.
    ("Zmiana w ust. 2, nowe brzmienie ust. 4 i dodany ust. 4a w art. 11j wejdą w życie z dn. 1.01.2027 r. (Dz. U. z 2026 r. poz. 676).",
     ("art. 11j ust. 2", "art. 11j ust. 4", "art. 11j ust. 4a")),
    # DU/2017/1566: the second provision is in another article, so the first keeps its own.
    ("Zmiana w ust. 7 w art. 552 i we wprow. do wyliczenia w art. 552a wejdzie w życie z dn. 31.12.2026 r. (Dz. U. z 2026 r. poz. 1156).",
     ("art. 552 ust. 7", "art. 552a")),
    # DU/1997/769: a part of a paragraph named in the middle of the head.
    ("Przepis uchylający ust. 5 oraz nowe brzmienie zd. pierwszego w ust. 6 i zd. pierwszego w ust. 7 w art. 9 wejdą w życie z dn. 1.04.2027 r. (Dz. U. z 2026 r. poz. 99).",
     ("art. 9 ust. 5", "art. 9 ust. 6", "art. 9 ust. 7")),
    # A list of numbers is still one provision word, not several notes' worth of targets.
    ("Nowe brzmienie pkt 5 i 6 oraz dodany pkt 6a w ust. 1 w art. 8 wejdą w życie z dn. 27.09.2027 r. (Dz. U. z 2026 r. poz. 1353).",
     ("art. 8 ust. 1 pkt 5", "art. 8 ust. 1 pkt 6", "art. 8 ust. 1 pkt 6a")),
])
def test_a_note_naming_several_provisions_gives_each_its_own_address(text, targets):
    assert read_note(text).targets == targets


def test_a_note_spelling_an_index_in_brackets_reaches_the_unit_that_carries_it_raised():
    from polish_law_toolkit.margin import notes_by_citation

    note = {"kind": "zapowiedz_zmiany", "target": "art. 87[2] ust. 1", "effective_date": "2026-10-01",
            "text": "Zmiana w ust. 1 w art. 87[2] wejdzie w życie z dn. 1.10.2026 r. (Dz. U. z 2026 r. poz. 864)."}
    rows = _rows("art. 87²", "art. 87² ust. 1", "art. 87² ust. 1 pkt 2")
    assert set(notes_by_citation(rows, [note])) == {"art. 87² ust. 1", "art. 87² ust. 1 pkt 2"}


def test_a_target_that_fits_two_provisions_goes_to_the_one_printed_as_not_yet_in_force():
    # DU/1991/31: "pkt 8 w art. 1a" is in "< >" under ust. 1 and printed plainly under ust. 3.
    from polish_law_toolkit.margin import notes_by_citation

    rows = _rows("art. 1a", "art. 1a ust. 1", "art. 1a ust. 1 pkt 8", "art. 1a ust. 3", "art. 1a ust. 3 pkt 8")
    for row in rows:
        if row["citation"] == "art. 1a" or row["citation"].startswith("art. 1a ust. 3"):
            row["bracket"] = ""
    assert notes_by_citation(rows, [NOTE_PKT_8]) == {"art. 1a ust. 1 pkt 8": NOTE_PKT_8["text"]}


def test_a_provision_under_a_bracketed_one_counts_as_not_yet_in_force():
    from polish_law_toolkit.margin import notes_by_citation

    rows = _rows("art. 1a", "art. 1a ust. 1", "art. 1a ust. 1 pkt 8", "art. 1a ust. 3", "art. 1a ust. 3 pkt 8")
    for row in rows:
        row["bracket"] = "wejdzie_w_zycie" if row["citation"] == "art. 1a ust. 1" else ""  # pkt 8 under it has none of its own
    assert notes_by_citation(rows, [NOTE_PKT_8]) == {"art. 1a ust. 1 pkt 8": NOTE_PKT_8["text"]}


@pytest.mark.parametrize("text,targets", [
    # DU/2000/1037: "§ 1¹-1³" as the PDF gives it, with the index in brackets.
    ("Dodane § 1[1]–1[3] w art. 300[32] wejdą w życie z dn. 18.02.2027 r. (Dz. U. z 2026 r. poz. 176).",
     ("art. 300[32] § 1[1]", "art. 300[32] § 1[2]", "art. 300[32] § 1[3]")),
    ("Dodany dział IVFA (art. 479[88a]–479[88j]) wejdzie w życie z dn. 28.10.2026 r. (Dz. U. z 2026 r. poz. 1003).",
     tuple(f"art. 479[88{c}]" for c in "abcdefghij")),
    # Two different numbers with indices are not a run that can be counted.
    ("Dodane art. 3[1]–5[1] wejdą w życie z dn. 1.03.2027 r. (Dz. U. z 2026 r. poz. 99).",
     ("art. 3[1]", "art. 5[1]")),
])
def test_a_range_of_raised_indices_names_every_provision_in_it(text, targets):
    assert read_note(text).targets == targets


# ------------------------------------------- the notes of the texts consolidated before 2013


@pytest.mark.parametrize("text,change,targets,date,eli", [
    # "wchodzi" for "wejdzie", the issue number in the citation, and a tail on the date.
    ("nowe brzmienie pkt 6 w § 1 w art. 3 wchodzi w życie z dn. 1.01.2003 r. i obowiązuje do dnia "
     "przyjęcia RP do UE (Dz.U. z 2002 r. Nr 188, poz. 1572)",
     "nowe_brzmienie", ("art. 3 § 1 pkt 6",), "2003-01-01", "DU/2002/1572"),
    ("dodane pkt 26-30 w § 1 w art. 3 wchodzą w życie z dn. 1.01.2003 r. i obowiązują do dnia "
     "przyjęcia RP do UE (Dz.U. z 2002 r. Nr 188, poz. 1572)",
     "dodany", tuple(f"art. 3 § 1 pkt {n}" for n in range(26, 31)), "2003-01-01", "DU/2002/1572"),
    # The article opens the note and stands for everything it names; "Dz.U z" has no dot.
    ("w art. 97: nowe brzmienie § 1 i 4 wchodzą w życie z dn. 10.08.2003 r. (Dz.U z 2003 r. Nr 120, poz. 1122)",
     "nowe_brzmienie", ("art. 97 § 1", "art. 97 § 4"), "2003-08-10", "DU/2003/1122"),
    # A provision that comes in whole is announced by being named.
    ("Art. 85c wejdzie w życie z dn. 1.01.2027 r. (Dz. U. z 2026 r. poz. 26).",
     "zmiana", ("art. 85c",), "2027-01-01", "DU/2026/26"),
    ("Ust. 1 w art. 85a wejdzie w życie z dn. 1.01.2027 r. (Dz. U. z 2026 r. poz. 26).",
     "zmiana", ("art. 85a ust. 1",), "2027-01-01", "DU/2026/26"),
])
def test_a_note_in_the_wording_of_the_older_consolidated_texts_is_read_like_a_modern_one(
        text, change, targets, date, eli):
    """Without this 134 provisions of DU/1997/117 had no note, and the plain html said so
    "(zmiana: nota nieodczytana)" for each - a note had been printed beside every one."""
    reading = read_note(text)
    assert reading.kind == "zapowiedz_zmiany" and reading.change == change
    assert reading.targets == targets
    assert (reading.effective_date, reading.amending_eli) == (date, eli)
