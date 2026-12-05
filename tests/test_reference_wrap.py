"""A reference that wraps onto a line of its own is not a new provision (K14.2).

KKS art. 125 § 4 ends "…o którym mowa w art. 24" and the next line is the lone
"§ 5.", the end of "art. 24 § 5.".  The parser opened a § 5 from it and turned
the real "§ 5. Do podmiotu…" down as a repeat, so § 4 lost its last words and
§ 5 had two markers.  The same happened to Ordynacja art. 14p § 1, left empty.
"""

from __future__ import annotations

import pytest

from conftest import LADDER, build, line


def paragraphs(root, article="art. 125"):
    art = next(u for u in root.walk() if u.citation == article)
    return [c for c in art.children if c.unit_type == "paragraph"]


def wrapped_reference():
    return build([
        line(97.0, "Art. 125. § 1. Pierwszy paragraf."),
        line(97.0, "§ 4. Przepis stosuje się do przypadków, o którym mowa w art. 24"),
        line(97.0, "§ 5."),
        line(97.0, "§ 5. Do podmiotu stosuje się odpowiednio."),
    ], LADDER)


def test_the_end_of_a_reference_on_its_own_line_stays_in_the_paragraph_it_ends():
    four, five = paragraphs(wrapped_reference())[1:]
    assert (four.number, five.number) == ("4", "5")
    assert four.text.endswith("w art. 24 § 5.")
    assert five.text.startswith("Do podmiotu")


@pytest.mark.parametrize("before,alone", [
    ("w art. 52", "§ 1."), ("zgodnie z ust. 3 pkt", "7."), ("z zastrzeżeniem §", "3."),
    ("o którym mowa w art. 14b", "§ 5a."),
])
def test_a_lone_marker_after_an_unfinished_reference_opens_nothing(before, alone):
    root = build([
        line(97.0, "Art. 1. 1. Pierwszy ustęp."),
        line(97.0, f"2. Drugi ustęp, o którym mowa {before}"),
        line(97.0, alone),
        line(97.0, "3. Trzeci ustęp."),
    ], LADDER)
    art = next(u for u in root.walk() if u.citation == "art. 1")
    assert [c.number for c in art.children if c.unit_type in ("section", "paragraph")] == [
        "1", "2", "3"]


def test_a_lone_marker_after_a_finished_sentence_is_a_real_marker():
    """Calibration: after a full stop the same line is a provision, and the
    corpus has 31 of them (`('marker', False)`) the rule must leave alone."""
    root = build([
        line(97.0, "Art. 1. § 1. Pierwszy paragraf, o którym mowa w art. 52."),
        line(97.0, "§ 2."),
        line(97.0, "Drugi paragraf w osobnym wierszu."),
    ], LADDER)
    art = next(u for u in root.walk() if u.citation == "art. 1")
    assert [c.number for c in art.children] == ["1", "2"]


def test_a_number_that_completes_a_reference_the_line_before_left_open_is_not_a_marker():
    """K11.7, the akcyza of 2011: `…o których mowa w art. 2 ust. 1 pkt` and the
    next line `20. Wyrób uważa się za całkowicie zniszczony…`.  The reference
    needs its number, so the `20.` is that number, and ust. 3 was followed by a
    phantom ust. 20 with the real ust. 4 turned down."""
    root = build([
        line(97.0, "Art. 8. 3. Przedmiotem opodatkowania są ubytki, o których mowa w art. 2 ust. 1 pkt"),
        line(97.0, "20. Wyrób uważa się za całkowicie zniszczony, gdy nie może już zostać wykorzystany."),
        line(97.0, "4. Przedmiotem opodatkowania jest również zużycie:"),
    ], LADDER)
    art = next(u for u in root.walk() if u.citation == "art. 8")
    assert [c.number for c in art.children] == ["3", "4"]
    three = art.children[0]
    assert "pkt 20. Wyrób uważa się" in three.text


def test_a_marker_after_a_reference_that_already_has_its_number_is_still_a_marker():
    root = build([
        line(97.0, "Art. 8. 3. Przedmiotem są ubytki, o których mowa w art. 2 ust. 1 pkt 5."),
        line(97.0, "4. Przedmiotem jest również zużycie."),
    ], LADDER)
    art = next(u for u in root.walk() if u.citation == "art. 8")
    assert [c.number for c in art.children] == ["3", "4"]


def test_a_reference_ending_on_an_abbreviation_dot_takes_the_next_line_as_its_tail():
    root = build([
        line(97.0, "Art. 1. 1. Pierwszy ustęp."),
        line(97.0, "2. Drugi ustęp, o którym mowa w lit."),
        line(97.0, "a) i b), stosuje się odpowiednio."),
        line(97.0, "3. Trzeci ustęp."),
    ], LADDER)
    art = next(u for u in root.walk() if u.citation == "art. 1")
    two = next(c for c in art.children if c.number == "2")
    assert not [c for c in two.children if c.unit_type == "letter"]
    assert "w lit. a) i b)" in two.text
