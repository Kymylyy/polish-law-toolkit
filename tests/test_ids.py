import pytest

from polish_law_toolkit.ids import (ActIdError, display_citation, eli_citation,
                          find_citations, parse_act_id)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("Dz.U. 1992 nr 21 poz. 86", "DU/1992/86"),
        ("Dz. U. z 2004 r. Nr 54 poz. 535", "DU/2004/535"),
        ("Dz.U. 2020 poz. 1325", "DU/2020/1325"),
        ("Dz.U. 1964 nr 43 poz. 296.", "DU/1964/296"),
        ("DU/1964/296", "DU/1964/296"),
        ("du / 1964 / 296", "DU/1964/296"),
        ("WDU19920210086", "DU/1992/86"),
        ("M.P. 2019 poz. 1", "MP/2019/1"),
        ("MP/2019/1", "MP/2019/1"),
        ("1992/86", "DU/1992/86"),
        # The compact form courts use, with and without the LEX-style `.t.j.`
        # suffix and the volume - one live run failed on the first of these.
        ("Dz.U.2026.0.592.t.j.", "DU/2026/592"),
        ("Dz.U.2026.592.t.j.", "DU/2026/592"),
        ("Dz.U.2026.0.592", "DU/2026/592"),
        ("Dz.U.2026.592 t.j.", "DU/2026/592"),
    ],
)
def test_parse_forms(raw, expected):
    assert parse_act_id(raw).eli == expected


@pytest.mark.parametrize(
    "raw,expected",
    [
        # Typed the way a person types: the compact form was always read
        # case-blind, the spaced one - the form the page itself suggests -
        # was not, and refused the same citation in lower case.
        ("dz.u. 1992 nr 21 poz. 86", "DU/1992/86"),
        ("dz. u. z 2004 r. nr 54 poz. 535", "DU/2004/535"),
        ("m.p. 2019 poz. 1", "MP/2019/1"),
        ("DZ.U. 2020 POZ. 1325", "DU/2020/1325"),
        # Year, volume and position with no journal named - what the comment
        # above `_LOOSE_RE` always said was accepted, and was not.  The volume
        # is no part of the ELI, so it is dropped as the citation forms drop it.
        ("1992/21/86", "DU/1992/86"),
        ("1992 21 86", "DU/1992/86"),
        ("1992 86", "DU/1992/86"),
    ],
)
def test_a_citation_is_read_whatever_its_case_and_with_a_bare_volume(raw, expected):
    assert parse_act_id(raw).eli == expected


def test_address_keeps_volume_out_of_position():
    # WDU1992 021 0086: volume 21, position 86 - the volume must not leak in.
    act = parse_act_id("WDU19920210086")
    assert (act.year, act.position) == (1992, 86)


@pytest.mark.parametrize("raw", ["", "   ", "nonsense", "Dz.U. poz.", "Dz.U. 1992 nr 21"])
def test_rejects_garbage(raw):
    with pytest.raises(ActIdError):
        parse_act_id(raw)


def test_display_citation():
    assert display_citation("DU", 1992, 86, 21) == "Dz.U. 1992 nr 21 poz. 86"
    assert display_citation("DU", 2020, 1325) == "Dz.U. 2020 poz. 1325"
    assert display_citation("MP", 2019, 1) == "M.P. 2019 poz. 1"


# ------------------------------------------------------- citations in prose


def test_a_modern_citation_is_pulled_out_of_the_sentence_around_it():
    text = ("W ustawie z dnia 15 lutego 1992 r. o podatku dochodowym od osób "
            "prawnych (Dz. U. z 2021 r. poz. 1800, z późn. zm.) wprowadza się")
    assert [a.eli for a in find_citations(text)] == ["DU/2021/1800"]


def test_a_series_carries_the_journal_and_year_across_its_groups():
    text = ("(Dz.U. Nr 80, poz. 350 i Nr 100, poz. 442, z 1992 r. Nr 21, "
            "poz. 86 oraz z 1993 r. Nr 11, poz. 50)")
    assert [a.eli for a in find_citations(text)] == ["DU/1992/86", "DU/1993/50"]


def test_a_series_whose_first_groups_restate_no_year_takes_it_from_the_lead_in():
    """The address dropped was the act's own original one.

    `W ustawie z dnia 9 września 2000 r. ... (Dz.U. Nr 86, poz. 959 i Nr 103,
    poz. 1099)` states the year once, in the lead-in, and the groups after it
    carry it by convention.  Reading only groups that restate a year threw away
    `DU/2000/959` - which is exactly how an amending act of that era names the
    ustawa o podatku od czynności cywilnoprawnych.
    """
    text = ("Art. 56. W ustawie z dnia 9 września 2000 r. o podatku od "
            "czynności cywilnoprawnych (Dz.U. Nr 86, poz. 959 i Nr 103, "
            "poz. 1099) w art. 2 pkt 2 otrzymuje brzmienie:")
    assert [a.eli for a in find_citations(text)] == ["DU/2000/959", "DU/2000/1099"]


def test_a_later_restated_year_still_wins_over_the_lead_ins():
    text = ("W ustawie z dnia 9 września 2000 r. o podatku od czynności "
            "cywilnoprawnych (Dz.U. Nr 86, poz. 959, z 2002 r. Nr 121, poz. 1031)")
    assert [a.eli for a in find_citations(text)] == ["DU/2000/959", "DU/2002/1031"]


def test_a_bare_series_with_no_year_anywhere_invents_none():
    """No year in the text and none in the lead-in is not a year to guess at."""
    assert find_citations("(Dz.U. Nr 80, poz. 350 i Nr 100, poz. 442)") == []


def test_a_year_from_a_different_sentence_is_out_of_reach():
    text = ("Ustawa z dnia 15 lutego 1992 r. o podatku dochodowym od osób "
            "prawnych zmienia bardzo wiele innych przepisów, o czym mowa w "
            "uzasadnieniu, w rozdziale poświęconym skutkom regulacji dla "
            "budżetu państwa oraz dla jednostek samorządu terytorialnego, a "
            "także w ocenie skutków. (Dz.U. Nr 80, poz. 350)")
    assert find_citations(text) == []


def test_an_eli_id_is_shown_as_the_citation_a_reader_would_write():
    """The pages that hold only an ELI id print it as a journal citation."""
    assert eli_citation("DU/1993/1") == "Dz.U. 1993 poz. 1"
    assert eli_citation("MP/2019/5") == "M.P. 2019 poz. 5"


def test_something_that_is_not_an_eli_id_is_left_as_it_came():
    assert eli_citation("t.j. 2011-03-09") == "t.j. 2011-03-09"
    assert eli_citation(None) == ""
