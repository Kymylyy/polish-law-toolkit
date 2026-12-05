"""Resolving a date to the version of an act that was in force on it."""

from datetime import date

import pytest

from polish_law_toolkit.identity.dated import (
    DatedVersions,
    base_intervals,
    close_ranges,
    interval_of,
    is_future,
    dated_versions,
    span,
    version_at,
)


def version(vid, valid_from, kind="official", incomplete=0, note=None):
    return {"id": vid, "kind": kind, "valid_from": valid_from, "valid_to": None,
            "incomplete": incomplete, "incomplete_note": note,
            "text_type_label": f"t.j. {valid_from}"}


FOUR = [version(1, "1993-01-01"), version(2, "2000-06-01"),
        version(3, "2011-03-15"), version(4, "2019-07-01")]


# ------------------------------------------------------------- what is placed


def test_a_rendition_with_no_date_is_not_a_moment_in_the_act_s_life():
    versions = FOUR + [{"id": 9, "kind": None, "valid_from": None, "valid_to": None,
                        "incomplete": 0, "incomplete_note": None,
                        "text_type_label": "tekst ogłoszony"}]
    assert [v["id"] for v in dated_versions(versions)] == [1, 2, 3, 4]


def test_versions_come_back_oldest_first_whatever_order_they_were_stored():
    assert [v["id"] for v in dated_versions(list(reversed(FOUR)))] == [1, 2, 3, 4]


def test_on_a_day_a_base_text_shares_with_a_derived_version_the_derived_one_wins():
    """A change biting on a tekst jednolity's own day is applied to that text,
    so it supersedes it the same day - whichever of the two was written
    first.  By id alone, an obwieszczenie imported after the version built on
    it was served in place of the change."""
    derived = version(5, "2011-03-15", kind="derived")
    base = version(9, "2011-03-15")
    versions = [version(1, "1993-01-01"), derived, base]
    assert [v["id"] for v in dated_versions(versions)] == [1, 9, 5]
    assert version_at(versions, "2011-03-15").version["id"] == 5


def test_each_range_ends_where_the_next_one_begins():
    """Half-open ranges: consecutive versions abut without overlapping."""
    closed = close_ranges(FOUR)
    assert [(v["valid_from"], v["valid_to"]) for v in closed] == [
        ("1993-01-01", "2000-06-01"),
        ("2000-06-01", "2011-03-15"),
        ("2011-03-15", "2019-07-01"),
        ("2019-07-01", None),
    ]


# --------------------------------------------------------------- resolving it


@pytest.mark.parametrize("when,expected", [
    ("1993-01-01", 1),        # the first day it was in force
    ("1999-12-31", 1),        # the last day before the next version
    ("2000-06-01", 2),        # the day the next one takes over
    ("2015-01-01", 3),
    ("2026-01-01", 4),        # the open-ended newest version
])
def test_a_date_resolves_to_the_version_in_force_on_it(when, expected):
    resolved = version_at(FOUR, when)
    assert resolved.version["id"] == expected
    assert resolved.exact


def test_no_date_asked_means_the_newest_version():
    assert version_at(FOUR, None).version["id"] == 4


def test_a_date_before_the_act_says_so_rather_than_guessing():
    resolved = version_at(FOUR, "1990-01-01")
    assert not resolved.found
    assert resolved.quality == "before_act"
    assert "1993-01-01" in resolved.note


def test_an_act_with_nothing_imported_says_that_too():
    resolved = version_at([], "2015-01-01")
    assert not resolved.found and resolved.quality == "none"


def test_an_unparseable_date_falls_back_to_the_newest_rather_than_failing():
    assert version_at(FOUR, "kiedyś").version["id"] == 4


# ----------------------------------------------- honesty about what we hold


def test_a_version_we_could_not_finish_is_answered_as_approximate():
    """A confidently wrong text is worse than one that admits a gap."""
    versions = FOUR + [version(5, "2021-01-01", kind="derived", incomplete=1,
                               note="Nie udało się odczytać ustawy zmieniającej.")]
    resolved = version_at(versions, "2022-05-05")
    assert resolved.version["id"] == 5
    assert not resolved.exact
    assert resolved.quality == "approximate"
    assert "ustawy zmieniającej" in resolved.note


def test_a_prepared_set_of_dated_versions_admits_the_same_gap():
    """`DatedVersions` is what the instruction review asks two thousand times; it
    must not answer "exact" where `version_at` would say it is not."""
    versions = FOUR + [version(5, "2021-01-01", kind="derived", incomplete=1,
                               note="Nie udało się odczytać ustawy zmieniającej.")]
    prepared = DatedVersions(versions)
    for _ in range(2):                              # and not once only
        resolved = prepared.at("2022-05-05")
        assert resolved.version["id"] == 5
        assert resolved.quality == "approximate" and not resolved.exact
        assert resolved.note == "Nie udało się odczytać ustawy zmieniającej."
    unexplained = DatedVersions([version(1, "2020-01-01", incomplete=1)]).at("2021-01-01")
    assert unexplained.quality == "approximate"
    assert unexplained.note == "Tej wersji nie udało się zbudować w całości."
    assert prepared.at("2012-01-01").quality == "exact"


def test_an_incomplete_version_is_still_returned_never_withheld():
    versions = [version(1, "2020-01-01", incomplete=1)]
    assert version_at(versions, "2021-01-01").found


# ------------------------------------------------------------------- future


def test_a_version_taking_effect_later_is_marked_not_yet_in_force():
    later = version(5, "2028-01-01")
    assert is_future(later, today=date(2026, 8, 29))
    assert not is_future(FOUR[3], today=date(2026, 8, 29))


def test_a_future_version_is_not_what_today_resolves_to():
    versions = FOUR + [version(5, "2028-01-01")]
    assert version_at(versions, "2026-08-29").version["id"] == 4


# --------------------------------------------------------------- two dates


def test_two_dates_inside_one_version_span_only_that_version():
    """The caller can then say nothing changed, rather than show an empty diff."""
    assert [v["id"] for v in span(FOUR, "2012-01-01", "2015-01-01")] == [3]


def test_a_span_covers_every_version_between_the_two_dates():
    assert [v["id"] for v in span(FOUR, "1995-01-01", "2020-01-01")] == [1, 2, 3, 4]


def test_a_span_reads_the_same_either_way_round():
    assert ([v["id"] for v in span(FOUR, "2020-01-01", "1995-01-01")]
            == [v["id"] for v in span(FOUR, "1995-01-01", "2020-01-01")])


# ------------------------------------------------- the intervals of the check


MIXED = [
    version(1, "1993-01-01", kind="original"),
    version(2, "1995-04-01", kind="derived"),
    version(3, "2000-06-01"),
    version(4, "2003-01-01", kind="derived"),
    version(5, "2011-03-15"),
]


def test_an_interval_runs_to_the_next_base_not_the_next_version():
    """The regression `derive_all` records: closing all the dated versions first
    ended each base's interval at the first derived version inside it, so a
    rebuild deleted a sliver of each and built one group per base."""
    assert [(v["valid_from"], v["valid_to"]) for v in base_intervals(MIXED)] == [
        ("1993-01-01", "2000-06-01"),
        ("2000-06-01", "2011-03-15"),
        ("2011-03-15", None),
    ]


def test_the_tekst_pierwotny_opens_the_first_interval():
    assert base_intervals(MIXED)[0]["kind"] == "original"


def test_a_derived_version_is_never_a_base():
    assert all(v["kind"] != "derived" for v in base_intervals(MIXED))


def test_a_version_is_placed_in_the_interval_that_opens_before_it():
    """Its own date is the day an amendment took effect, not the day a text was
    published - which is why linking a version to an interval by that date
    reached an interval nobody asked about."""
    assert interval_of(MIXED, MIXED[1]) == "1993-01-01"
    assert interval_of(MIXED, MIXED[3]) == "2000-06-01"
    assert interval_of(MIXED, MIXED[4]) == "2011-03-15"


def test_a_text_with_no_date_belongs_to_no_interval():
    undated = {"id": 9, "kind": None, "valid_from": None, "valid_to": None,
               "incomplete": 0, "incomplete_note": None, "text_type_label": "U"}
    assert interval_of(MIXED, undated) == ""
    assert interval_of([], MIXED[1]) == ""
