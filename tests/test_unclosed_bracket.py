"""A bracket the act never closes does not run on to the end of it.

The KPC of 2026 prints the new wording of art. 477¹⁴ § 4 behind "<" and ends
it with no ">" at all.  The span stayed open, and every unit after it - 4112 of
the act's units, art. 758 among them - was filed as wording not yet in force.
A bracket opening while a span is still open, or the end of the act, now shows
the span was never closed: what took the bracket only from it goes back to the
wording in force, and the provision that printed the bracket keeps it.
"""

from __future__ import annotations

from conftest import LADDER, build, line


def brackets(root, unit_type="paragraph"):
    return [(u.citation, u.bracket) for u in root.walk() if u.unit_type == unit_type]


def test_a_new_wording_left_unclosed_does_not_reach_past_the_next_bracket():
    root = build([
        line(97.0, "Art. 1. § 1. Zwykły."),
        line(97.0, "[§ 2. Stare brzmienie.]"),
        line(97.0, "<§ 2. Nowe brzmienie, którego nikt nie domknął."),
        line(97.0, "§ 3. Zwykły po nim."),
        line(97.0, "Art. 2. § 1. Zwykły."),
        line(97.0, "[§ 2. Stare brzmienie drugie.]"),
        line(97.0, "<§ 2. Nowe brzmienie drugie.>"),
        line(97.0, "§ 3. Zwykły."),
    ], LADDER)
    assert brackets(root) == [
        ("art. 1 § 1", ""), ("art. 1 § 2", "traci_moc"), ("art. 1 § 2", "wejdzie_w_zycie"),
        ("art. 1 § 3", ""),
        ("art. 2 § 1", ""), ("art. 2 § 2", "traci_moc"), ("art. 2 § 2", "wejdzie_w_zycie"),
        ("art. 2 § 3", "")]
    assert [u.bracket for u in root.walk() if u.unit_type == "article"] == ["", ""]


def test_a_new_wording_left_unclosed_at_the_end_of_the_act_marks_only_itself():
    root = build([
        line(97.0, "Art. 1. [§ 1. Stare brzmienie.]"),
        line(97.0, "<§ 1. Nowe brzmienie, którego nikt nie domknął."),
        line(97.0, "§ 2. Zwykły."),
        line(97.0, "Art. 2. Zwykły artykuł."),
    ], LADDER)
    assert brackets(root) == [
        ("art. 1 § 1", "traci_moc"), ("art. 1 § 1", "wejdzie_w_zycie"), ("art. 1 § 2", "")]
    assert [u.bracket for u in root.walk() if u.unit_type == "article"] == ["", ""]


def test_the_provisions_inside_an_unclosed_new_article_keep_its_bracket():
    """The civil service act's `<Art. 28a.` has no ">" either; its ustępy are
    the new article's own, so they stay with it - only what follows goes back."""
    root = build([
        line(97.0, "Art. 1. Zwykły."),
        line(97.0, "<Art. 2. 1. Nowy artykuł, którego nikt nie domknął."),
        line(97.0, "2. Jego drugi ustęp."),
        line(97.0, "Art. 3. Zwykły po nim."),
        line(97.0, "[Art. 4. Stary.]"),
        line(97.0, "<Art. 4. Nowy.>"),
    ], LADDER)
    assert brackets(root, "article") == [
        ("art. 1", ""), ("art. 2", "wejdzie_w_zycie"), ("art. 3", ""),
        ("art. 4", "traci_moc"), ("art. 4", "wejdzie_w_zycie")]
    assert brackets(root, "section") == [
        ("art. 2 ust. 1", "wejdzie_w_zycie"), ("art. 2 ust. 2", "wejdzie_w_zycie")]


def test_a_new_wording_spanning_two_provisions_and_closed_still_marks_both():
    """The KC's art. 860: "<" opens § 3 and ">" closes § 4 - a span, not a leak."""
    root = build([
        line(97.0, "Art. 1. § 1. Zwykły."),
        line(97.0, "<§ 2. Pierwszy z dwóch nowych."),
        line(97.0, "§ 3. Drugi z dwóch nowych.>"),
        line(97.0, "§ 4. Po nawiasie."),
        line(97.0, "Art. 2. [§ 1. Stary.]"),
        line(97.0, "<§ 1. Nowy.>"),
    ], LADDER)
    assert brackets(root) == [
        ("art. 1 § 1", ""), ("art. 1 § 2", "wejdzie_w_zycie"), ("art. 1 § 3", "wejdzie_w_zycie"),
        ("art. 1 § 4", ""), ("art. 2 § 1", "traci_moc"), ("art. 2 § 1", "wejdzie_w_zycie")]


def test_two_wordings_each_spanning_several_provisions_keep_their_brackets():
    root = build([
        line(97.0, "Art. 1. § 1. Zwykły."),
        line(97.0, "[§ 2. Stary drugi."),
        line(97.0, "§ 3. Stary trzeci.]"),
        line(97.0, "<§ 2. Nowy drugi."),
        line(97.0, "§ 3. Nowy trzeci.>"),
        line(97.0, "§ 4. Zwykły."),
    ], LADDER)
    assert brackets(root) == [
        ("art. 1 § 1", ""), ("art. 1 § 2", "traci_moc"), ("art. 1 § 3", "traci_moc"),
        ("art. 1 § 2", "wejdzie_w_zycie"), ("art. 1 § 3", "wejdzie_w_zycie"), ("art. 1 § 4", "")]
