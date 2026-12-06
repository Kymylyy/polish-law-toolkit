"""`[old]` and `<new>` are two wordings of one provision (N1, K6.3, K14.5).

Kancelaria Sejmu prints, side by side, the wording in force today in "[ ]" and
the one that takes effect later in "< >".  The parser used to hand the second
marker to the numbering guard, which turned it down as a number that did not
move forward, so the new wording - and everything after it - was filed under
the last unit of the old one: ~110 lines of the PIT's art. 25a, 574 markers
across the corpus.

Now the second wording is a sibling with the same number, told apart by its
`bracket` and its address, and the points under each start again at 1.
"""

from __future__ import annotations

import pytest

from conftest import LADDER, build, line


def sections(root, article="art. 1"):
    art = next(u for u in root.walk() if u.citation == article)
    return [c for c in art.children if c.unit_type == "section"]


def two_wordings():
    return build([
        line(97.0, "Art. 1. [1. Stawka wynosi 20%:"),
        line(71.0, "1) pierwszy punkt starego;"),
        line(71.0, "2) drugi punkt starego.]"),
        line(97.0, "<1. Stawka wynosi 19%:"),
        line(71.0, "1) pierwszy punkt nowego;"),
        line(71.0, "2) drugi punkt nowego.>"),
        line(97.0, "2. Ustęp trzeci."),
    ], LADDER)


def test_the_new_wording_is_a_second_provision_with_the_same_number_not_text_of_the_old_one():
    old, new, after = sections(two_wordings())
    assert (old.number, new.number, after.number) == ("1", "1", "2")
    assert old.bracket == "traci_moc" and new.bracket == "wejdzie_w_zycie"
    assert after.bracket == ""


def test_the_points_of_each_wording_start_again_at_one():
    old, new, _ = sections(two_wordings())
    assert [c.number for c in old.children] == ["1", "2"]
    assert [c.number for c in new.children] == ["1", "2"]
    assert "nowego" in new.children[0].text and "starego" in old.children[0].text


def test_both_wordings_share_one_citation_and_differ_in_their_address():
    old, new, _ = sections(two_wordings())
    assert old.citation == new.citation == "art. 1 ust. 1"
    assert old.path != new.path and new.path.endswith("~nowe")
    assert new.children[0].path.startswith(new.path + "/")


def test_a_provision_added_after_the_new_wording_follows_it_normally():
    root = build([
        line(97.0, "Art. 1. [1. Stawka wynosi 20%.]"),
        line(97.0, "<1. Stawka wynosi 19%.>"),
        line(97.0, "<1a. Dodatkowy ustęp.>"),
        line(97.0, "2. Zwykły ustęp."),
    ], LADDER)
    assert [(u.number, u.bracket) for u in sections(root)] == [
        ("1", "traci_moc"), ("1", "wejdzie_w_zycie"), ("1a", "wejdzie_w_zycie"), ("2", "")]


def test_a_bracket_that_spans_several_provisions_marks_every_one_of_them():
    root = build([
        line(97.0, "Art. 1. 1. Zwykły."),
        line(97.0, "[2. Pierwszy z trzech"),
        line(97.0, "3. Drugi z trzech"),
        line(97.0, "4. Trzeci z trzech.]"),
        line(97.0, "5. Po nawiasie."),
    ], LADDER)
    assert [(u.number, u.bracket) for u in sections(root)] == [
        ("1", ""), ("2", "traci_moc"), ("3", "traci_moc"), ("4", "traci_moc"), ("5", "")]


@pytest.mark.parametrize(("heading", "title", "bracket"), [
    ("< Rozdział 11", "Skład VAT i procedura składu VAT", "wejdzie_w_zycie"),
    ("Rozdział 11", "<Skład VAT i procedura składu VAT", "wejdzie_w_zycie"),
    ("Rozdział 11", "[Przemieszczenie towarów w procedurze magazynu", "traci_moc"),
])
def test_a_bracket_in_front_of_a_chapter_marks_every_article_under_it(heading, title, bracket):
    """The VAT act's chapter 11 (art. 138k-138za) opens with "< Rozdział 11"
    and is closed by the ">" ending its last point; its articles used to be
    filed as wording in force."""
    closer = ">" if bracket == "wejdzie_w_zycie" else "]"
    root = build([
        line(244, "Rozdział 10", centered=True),
        line(200, "Przepisy dotychczasowe", centered=True),
        line(97.0, "Art. 1. Zwykły."),
        line(244, heading, centered=True),
        line(200, title, centered=True),
        line(97.0, "Art. 2. 1. Pierwszy z rozdziału."),
        line(97.0, "2. Drugi z rozdziału."),
        line(97.0, f"Art. 3. Ostatni z rozdziału.{closer}"),
        line(244, "Rozdział 12", centered=True),
        line(200, "Przepisy dalsze", centered=True),
        line(97.0, "Art. 4. Zwykły."),
    ], LADDER)
    assert [(u.number, u.bracket) for u in root.walk() if u.unit_type == "article"] == [
        ("1", ""), ("2", bracket), ("3", bracket), ("4", "")]
    assert [(u.number, u.bracket) for u in root.children] == [("10", ""), ("11", bracket), ("12", "")]
    assert [u.bracket for u in sections(root, "art. 2")] == [bracket, bracket]


def test_a_raised_index_after_a_heading_number_is_not_a_bracket():
    """The KC's `Tytuł VI[1]`: the "[1]" is the title's number, not a span."""
    root = build([
        line(244, "Tytuł VI[1]", centered=True),
        line(200, "Umowa o świadczenie usług", centered=True),
        line(97.0, "Art. 1. Zwykły."),
    ], LADDER)
    assert [u.bracket for u in root.walk() if u is not root] == ["", ""]


def test_a_repeated_number_without_the_bracket_is_still_turned_down():
    """The exception is for the printed pair only; a stray repeated number is
    the numbering guard's business, as before."""
    root = build([
        line(97.0, "Art. 1. 1. Pierwszy."),
        line(97.0, "2. Drugi."),
        line(97.0, "2. Znowu drugi, bez nawiasu."),
    ], LADDER)
    assert [u.number for u in sections(root)] == ["1", "2"]


def test_the_second_wording_does_not_open_when_no_old_one_was_printed():
    root = build([
        line(97.0, "Art. 1. 1. Pierwszy."),
        line(97.0, "<1. Ten sam numer, ale brzmienia starego nie było.>"),
    ], LADDER)
    assert [u.number for u in sections(root)] == ["1"]


def test_the_new_wording_of_a_run_of_points_starts_again_at_the_first_of_them():
    """PIT art. 3 ust. 2b: `[3) … 4) …]` is followed by `<3) … 4) …>`, and the
    second wording starts at 3, not at the 4 the last sibling carries."""
    root = build([
        line(97.0, "Art. 1. 1. Za dochody uważa się dochody z:"),
        line(71.0, "1) pracy;"),
        line(71.0, "[2) starej działalności,"),
        line(71.0, "3) starej nieruchomości.]"),
        line(71.0, "<2) nowej działalności,"),
        line(71.0, "3) nowej nieruchomości.>"),
    ], LADDER)
    section = sections(root)[0]
    assert [(c.number, c.bracket) for c in section.children] == [
        ("1", ""), ("2", "traci_moc"), ("3", "traci_moc"),
        ("2", "wejdzie_w_zycie"), ("3", "wejdzie_w_zycie")]


# ----------------------------------------------- stored, and what checks make of it


def twin_spec():
    from test_verify import document

    return document([
        (97, "Art. 1. 1. Zwykły ustęp."),
        (97, "[2. Stawka wynosi 20%:"),
        (71, "1) pierwszy punkt starego;"),
        (71, "2) drugi punkt starego.]"),
        (97, "<2. Stawka wynosi 19%:"),
        (71, "1) pierwszy punkt nowego;"),
        (71, "2) drugi punkt nowego.>"),
        (97, "3. Ustęp trzeci."),
        (97, "[Art. 2. 1. Stary drugi artykuł.]"),
        (97, "<Art. 2. 1. Nowy drugi artykuł.>"),
        (97, "Art. 3. 1. Trzeci artykuł."),
    ])


def test_the_bracket_is_stored_and_read_back(tmp_path):
    from test_verify import _store

    _db, rows, _lines, _doc = next(_store(tmp_path, twin_spec()))
    twins = [(r["number"], r["bracket"]) for r in rows if r["unit_type"] == "section"]
    assert twins == [("1", ""), ("2", "traci_moc"), ("2", "wejdzie_w_zycie"), ("3", ""),
                     ("1", "traci_moc"), ("1", "wejdzie_w_zycie"), ("1", "")]


def test_a_faithful_import_of_two_wordings_passes_every_check_and_needs_no_review(tmp_path):
    from test_verify import _store, report_for

    stored = next(_store(tmp_path, twin_spec()))
    report = report_for(stored)
    # The one thing the fixture does not have is the margin note that dates a
    # bracketed wording (N2), so that is the one finding left - and nothing else.
    failing = {c.name: c for c in report.failures}
    assert set(failing) <= {"bracket_closure"}, [(c.name, c.detail) for c in report.failures]
    assert all("nawias bez noty z datą" in item for c in failing.values() for item in c.items)
    assert [d for d in report.differences if d.needs_attention] == []


def test_two_wordings_waiting_to_come_into_force_are_both_kept():
    """Ordynacja art. 299c: `[old]`, `<new>` and then another `<new>`, because
    two amendments take effect on different days."""
    root = build([
        line(97.0, "Art. 1. [1. Stawka wynosi 20%.]"),
        line(97.0, "<1. Stawka wynosi 19%.>"),
        line(97.0, "<1. Stawka wynosi 18%.>"),
        line(97.0, "2. Zwykły ustęp."),
    ], LADDER)
    got = [(u.number, u.bracket) for u in sections(root)]
    assert got == [("1", "traci_moc"), ("1", "wejdzie_w_zycie"), ("1", "wejdzie_w_zycie"), ("2", "")]
    paths = [u.path for u in sections(root)]
    assert len(set(paths)) == 4, paths


def test_a_marker_set_after_a_bracket_and_a_space_still_opens_its_provision():
    """VAT 2023, art. 106nd ust. 2: `< 8a) przydzielania…` lost point 8a (K11.6)."""
    root = build([
        line(97.0, "Art. 1. 1. Wylicza się:"),
        line(71.0, "8) pierwszy;"),
        line(71.0, "< 8a) drugi dodany;"),
        line(71.0, "8b) trzeci dodany;>"),
        line(71.0, "9) czwarty."),
    ], LADDER)
    art = next(u for u in root.walk() if u.citation == "art. 1")
    points = [c.number for c in next(u for u in art.children).children]
    assert points == ["8", "8a", "8b", "9"]


def test_a_letter_printed_in_both_wordings_is_one_letter_with_two_wordings_and_no_finding():
    """K6.7: `[b)…]` and `<b)…>` - the point's two wordings of one litera."""
    from polish_law_toolkit.diffing import sibling_order
    root = build([
        line(97.0, "Art. 1. 1. Wylicza się:"),
        line(71.0, "1) punkt:"),
        line(97.0, "a) litera a,"),
        line(97.0, "[b) litera b dotychczasowa;]"),
        line(97.0, "<b) litera b nowa;>"),
        line(97.0, "c) litera c."),
    ], LADDER)
    point = next(u for u in root.walk() if u.citation == "art. 1 ust. 1 pkt 1")
    letters = [(c.number, c.bracket) for c in point.children]
    assert letters == [("a", ""), ("b", "traci_moc"), ("b", "wejdzie_w_zycie"), ("c", "")]
    rows = [{"id": i, "parent_id": 1, "unit_type": "letter", "number": n, "number_raw": n,
             "citation": f"lit. {n}", "bracket": b, "path": f"lit_{n}", "page_from": 1}
            for i, (n, b) in enumerate(letters, start=2)]
    assert sibling_order(rows) == []


def test_an_article_header_printed_twice_in_a_row_opens_a_second_article_and_says_so():
    """K6.3a: CIT 2022, art. 24m - the amended wording set again, with no bracket and no note."""
    from helpers.pdf import built, numbered
    pdf_lines = numbered([
        line(97.0, "Art. 24m. Ilekroć w niniejszym rozdziale jest mowa o:"),
        line(71.0, "1) spółce;"),
        line(97.0, "Art. 24m. 1. Ilekroć w niniejszym rozdziale jest mowa o prostej spółce akcyjnej."),
        line(97.0, "Art. 25. Następny przepis."),
    ])
    root, _builder = built(pdf_lines)
    articles = [u for u in root.walk() if u.unit_type == "article"]
    assert [a.number for a in articles] == ["24m", "24m", "25"]
    notes = [n for ln in pdf_lines for n in ln.parser_notes]
    assert [k for k, _ in notes] == ["repeated_header"] and "sprawdź w PDF-ie" in notes[0][1]
    # With the addresses made unique (as `finalise` does for a stored text) the repeat is `~2`.
    finished = build([
        line(97.0, "Art. 24m. Ilekroć w niniejszym rozdziale jest mowa o:"),
        line(71.0, "1) spółce;"),
        line(97.0, "Art. 24m. 1. Ilekroć w niniejszym rozdziale jest mowa o prostej spółce akcyjnej."),
    ], LADDER)
    top, basic = set(), set()
    for i, child in enumerate(finished.children, start=1):
        child.ordinal = i
        child.finalise(taken=top, basic_taken=basic)
    assert [u.path for u in finished.walk() if u.unit_type == "article"] == ["art_24m", "art_24m~2"]
