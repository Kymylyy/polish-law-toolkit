"""Comparing a stored provision against the PDF lines behind it."""

import pytest

from polish_law_toolkit.diffing import (
    Difference,
    SourceLine,
    classify,
    compare,
    counts_by_kind,
    line_order_problem,
    numbering_gaps,
    orphans,
    section_sequence,
    sibling_order,
    stored_side,
    swallowed_markers,
)


def unit(uid, unit_type="section", number="1", **kw):
    short = {"point": "pkt", "letter": "lit.", "section": "ust."}.get(unit_type, unit_type)
    row = {
        "id": uid, "unit_type": unit_type, "number": number, "label": kw.get("label", ""),
        "heading": None, "intro_text": None, "text": None, "outro_text": None,
        "citation": f"{short} {number}".strip(),
        # `parent_id` and `page_from` are what the checks that walk the tree
        # need; a row without them cannot be grouped under its parent at all.
        "parent_id": kw.get("parent_id"), "page_from": kw.get("page_from", 1),
    }
    row.update({k: v for k, v in kw.items() if k in row})
    return row


def src(ordinal, text, unit_id, role="text", opened=()):
    return SourceLine(ordinal=ordinal, page=1, text=text, role=role,
                      unit_id=unit_id, opened_ids=tuple(opened))


# ------------------------------------------------------------ classification


@pytest.mark.parametrize(
    "source,stored,kind",
    [
        ("uzasadnie- nie", "uzasadnienie", "hyphenation"),
        ("celno- skarbowego", "celno-skarbowego", "whitespace"),
        ("[ 1 ]", "¹", "superscript"),
        ("art. 477 [ 8 ]", "art. 477⁸", "superscript"),
        ("2)", "", "footnote_ref"),
        ("2) 3)", "", "footnote_ref"),
        ("TYTUŁ", "Tytuł", "case"),
        ("Ustawa reguluje", "Ustawa reguluje", "whitespace"),
        ("zupełnie inny przepis o czymś", "", "unexplained"),
    ],
)
def test_each_rule_names_what_it_explains(source, stored, kind):
    assert classify(source, stored) == kind


def test_a_label_never_hides_a_difference():
    """Labelling is for triage; the difference is recorded either way."""
    rows = [unit(1, "section", "1", text="uzasadnienie oddalonego wniosku")]
    lines = [src(0, "1. uzasadnie-", 1, "marker", [1]),
             src(1, "nie oddalonego wniosku", 1)]
    differences = compare(rows, lines)
    assert differences
    assert all(d.kind == "hyphenation" for d in differences)
    assert not any(d.needs_attention for d in differences)


# -------------------------------------------------------------- comparison


def test_a_faithful_unit_produces_nothing():
    rows = [unit(1, "section", "1", text="Ustawa reguluje opodatkowanie.")]
    lines = [src(0, "1. Ustawa reguluje opodatkowanie.", 1, "marker", [1])]
    assert compare(rows, lines) == []


def test_markers_are_put_back_before_comparing():
    """`Art. 1. 1. ...` opens two units; the inner one carries both markers."""
    rows = [
        unit(1, "article", "1", label="Art. 1"),
        unit(2, "section", "1", text="Ustawa reguluje opodatkowanie."),
    ]
    lines = [src(0, "Art. 1. 1. Ustawa reguluje opodatkowanie.", 2, "marker", [1, 2])]
    assert compare(rows, lines) == []
    assert stored_side(rows[1], lines, {r["id"]: r for r in rows}).startswith("Art. 1. 1.")


def test_a_printed_range_is_compared_as_the_act_printed_it():
    """One line, three provisions.  Putting back "4h) 4i) 4j)" would read as a
    difference from the PDF that nobody introduced, so the range is put back as
    the range it was: the act wrote it once, and it has to compare once."""
    rows = [unit(i, "point", n, text="(uchylone),")
            for i, n in [(1, "4h"), (2, "4i"), (3, "4j")]]
    lines = [src(0, "4h)–4j) (uchylone),", 3, "marker", [1, 2, 3])]
    assert stored_side(rows[2], lines, {r["id"]: r for r in rows}) ==         "4h)–4j) (uchylone),"
    assert compare(rows, lines) == []


def test_a_chain_of_different_units_is_still_put_back_in_full():
    """Only a run of the *same* kind is a range; a chain down the tree is not,
    and collapsing one would hide two thirds of the markers on the line."""
    rows = [
        unit(1, "article", "1", label="Art. 1"),
        unit(2, "section", "1"),
        unit(3, "point", "2", text="spółek."),
    ]
    lines = [src(0, "Art. 1. 1. 2) spółek.", 3, "marker", [1, 2, 3])]
    assert stored_side(rows[2], lines, {r["id"]: r for r in rows}) ==         "Art. 1. 1. 2) spółek."


def test_text_missing_from_the_database_is_reported():
    rows = [unit(1, "section", "1", text="Ustawa reguluje")]
    lines = [src(0, "1. Ustawa reguluje opodatkowanie osób prawnych", 1, "marker", [1])]
    differences = compare(rows, lines)
    assert differences and differences[0].needs_attention
    assert "opodatkowanie" in differences[0].source_text
    assert differences[0].stored_text == ""


def test_text_the_pdf_never_had_is_reported():
    rows = [unit(1, "section", "1", text="Ustawa reguluje opodatkowanie w całości")]
    lines = [src(0, "1. Ustawa reguluje opodatkowanie", 1, "marker", [1])]
    differences = compare(rows, lines)
    assert differences and "w całości" in differences[0].stored_text
    assert all(d.needs_attention for d in differences)


def test_a_difference_is_attached_to_its_provision():
    rows = [unit(1, "section", "1", text="pierwszy"),
            unit(2, "section", "2", text="drugi zmieniony")]
    lines = [src(0, "1. pierwszy", 1, "marker", [1]),
             src(1, "2. drugi", 2, "marker", [2])]
    differences = compare(rows, lines)
    assert {d.unit_id for d in differences} == {2}


def test_counts_by_kind():
    diffs = [Difference(1, 1, "hyphenation", "a-", "a"),
             Difference(1, 1, "hyphenation", "b-", "b"),
             Difference(2, 1, "unexplained", "c", "")]
    assert counts_by_kind(diffs) == {"hyphenation": 2, "unexplained": 1}


# ------------------------------------------------------- orphans and order


def test_a_line_reaching_no_unit_is_an_orphan():
    lines = [src(0, "1. treść", 1, "marker", [1]), src(1, "zgubiony wiersz", None)]
    assert [ln.text for ln in orphans(lines)] == ["zgubiony wiersz"]


def test_the_title_block_is_not_an_orphan():
    """The act's title is stored as metadata on purpose, not lost."""
    assert orphans([src(0, "USTAWA", None, role="title_block")]) == []


def test_the_annex_caption_is_not_an_orphan():
    assert orphans([src(0, "Załączniki do ustawy z dnia …", None, role="annex_header")]) == []


def test_line_order_accepts_a_faithful_sequence():
    lines = [src(i, f"wiersz {i}", 1) for i in range(5)]
    assert line_order_problem(lines, 5) is None


@pytest.mark.parametrize(
    "mutate,expected",
    [
        (lambda ls: ls[:-1], "wierszy zapisanych"),
        (lambda ls: ls + [ls[-1]], "powtórzonych"),
    ],
)
def test_line_order_catches_loss_and_duplication(mutate, expected):
    lines = [src(i, f"wiersz {i}", 1) for i in range(5)]
    problem = line_order_problem(mutate(lines), 5)
    assert problem and expected in problem


def test_fingerprint_survives_position_but_not_content():
    """An approval must outlive a re-import, and only that."""
    a = Difference(1, 5, "hyphenation", "uzasadnie- nie", "uzasadnienie")
    same_text_elsewhere = Difference(99, 400, "hyphenation", "uzasadnie- nie", "uzasadnienie")
    different_text = Difference(1, 5, "hyphenation", "adwo- katami", "adwokatami")
    assert a.fingerprint == same_text_elsewhere.fingerprint
    assert a.fingerprint != different_text.fingerprint


# ------------------------------------------------- pointing at the right line


def page_line(ordinal, text, unit_id, page, y1, role="text", opened=()):
    return SourceLine(ordinal=ordinal, page=page, text=text, role=role,
                      unit_id=unit_id, opened_ids=tuple(opened),
                      x0=96.5, y0=y1 - 12, x1=460.0, y1=y1)


def test_a_difference_reports_the_page_of_its_own_line():
    """A provision crossing a page break must not send you to the wrong page."""
    rows = [unit(1, "section", "1", text="pierwszy wiersz drugi wiersz zmieniony")]
    lines = [
        page_line(0, "1. pierwszy wiersz", 1, page=12, y1=90.0, role="marker", opened=[1]),
        page_line(1, "drugi wiersz oryginalny", 1, page=13, y1=740.0),
    ]
    differences = compare(rows, lines)
    assert differences
    # the difference is in the second line, which is on the next page
    assert differences[0].page == 13
    assert differences[0].line_y1 == 740.0


def test_a_difference_in_the_first_line_stays_on_the_first_page():
    rows = [unit(1, "section", "1", text="pierwszy zmieniony drugi wiersz")]
    lines = [
        page_line(0, "1. pierwszy wiersz", 1, page=12, y1=90.0, role="marker", opened=[1]),
        page_line(1, "drugi wiersz", 1, page=13, y1=740.0),
    ]
    differences = compare(rows, lines)
    assert differences[0].page == 12


def test_position_is_absent_when_it_was_never_recorded():
    """Acts imported before positions were kept must still compare."""
    rows = [unit(1, "section", "1", text="treść zmieniona")]
    lines = [src(0, "1. treść", 1, "marker", [1])]
    differences = compare(rows, lines)
    assert differences and differences[0].line_y1 is None


# --------------------------------------------------------- swallowed markers


def test_a_marker_turned_down_by_the_builder_is_reported():
    rows = [unit(1, "point", "2", text="wprowadza się: § 1. treść. 1) coś innego.")]
    lines = [
        src(0, "2) wprowadza się:", 1, "marker", [1]),
        src(1, "§ 1. treść.", 1),
        src(2, "1) coś innego.", 1),
    ]
    findings = swallowed_markers(rows, lines)
    assert [f.stored_text for f in findings] == [
        "dopisane do pkt 2", "dopisane do pkt 2",
    ]


def test_a_marker_the_builder_itself_flagged_is_reported():
    """`swallowed` is the parser saying it read a marker and turned it down.

    None of the heuristics apply here: `lit. cb` ends on the conjunction that
    carries the enumeration on, not on `[:;.]`, and the line was taken back by
    `_resolve_pending` rather than left as plain text.  Both readings that the
    outside-in guesswork depends on are absent, and the finding still has to
    come out - which is why the parser's own word is enough on its own.
    """
    rows = [unit(1, "letter", "cb", text=(
        "spółkę, o której mowa w art. 1 ust. 3 pkt 1a, i jej wspólnika, lub "
        "d) podatnika i jego zagraniczny zakład;"
    ))]
    lines = [
        src(0, "cb) spółkę, o której mowa w art. 1 ust. 3 pkt 1a, i jej wspólnika, lub",
            1, "marker", [1]),
        src(1, "d) podatnika i jego zagraniczny zakład;", 1, "swallowed"),
    ]
    findings = swallowed_markers(rows, lines)
    assert [f.stored_text for f in findings] == ["dopisane do lit. cb"]


def test_markers_quoted_inside_a_nowelizacja_are_not_reported():
    """A "„…”" span transcribes a *future* provision's numbering - not a loss."""
    rows = [unit(1, "point", "4", text=(
        "dodaje się rozdział w brzmieniu: „Art. 1. § 1. treść. "
        "§ 2. dalsza treść.”."
    ))]
    lines = [
        src(0, "4) dodaje się rozdział w brzmieniu:", 1, "marker", [1]),
        src(1, "„Art. 1. § 1. treść.", 1),
        src(2, "§ 2. dalsza treść.”.", 1),
    ]
    assert swallowed_markers(rows, lines) == []


def test_an_ordinary_same_line_quote_is_still_checked():
    """A quote that opens and closes on one line is not a multi-line span."""
    rows = [unit(1, "point", "2", text='zwanej dalej „Radą”. 1) dalsza treść.')]
    lines = [
        src(0, '2) zwanej dalej „Radą”.', 1, "marker", [1]),
        src(1, "1) dalsza treść.", 1),
    ]
    findings = swallowed_markers(rows, lines)
    assert [f.stored_text for f in findings] == ["dopisane do pkt 2"]


# --------------------------------------------------- the ustępy of an article


def article_with(number: str, sections: list[str]) -> list[dict]:
    """An article and its ustępy, shaped as `get_units` hands them over."""
    rows = [{"id": 1, "parent_id": None, "unit_type": "article", "number": number,
             "citation": f"art. {number}", "page_from": 1}]
    for index, num in enumerate(sections, start=2):
        rows.append({"id": index, "parent_id": 1, "unit_type": "section",
                     "number": num, "citation": f"art. {number} ust. {num}",
                     "page_from": 1})
    return rows


def test_consecutive_ustepy_raise_nothing():
    """A suffixed ustęp continues its base rather than advancing it."""
    assert section_sequence(article_with("12", ["1", "1a", "1b", "2", "3"])) == []


def test_a_jump_in_ustep_numbering_is_reported():
    """art. 134 ust. 1 -> ust. 18 is what an ordinal read as a marker leaves."""
    findings = section_sequence(article_with("134", ["1", "18"]))
    assert [f.kind for f in findings] == ["section_sequence"]
    assert findings[0].stored_text == "po art. 134 ust. 1 następuje art. 134 ust. 18"
    # Structural, so it is a reading somebody is asked to confirm.
    assert findings[0].needs_attention


def test_ustepy_that_do_not_open_at_one_are_reported():
    findings = section_sequence(article_with("6", ["9", "10"]))
    assert [f.stored_text for f in findings] == [
        "art. 6 nie ma ust. 1 - zaczyna się od art. 6 ust. 9"
    ]


def test_punkty_are_left_to_numbering_gap():
    """This check is about ustępy alone; the dense enumerations have their own."""
    rows = article_with("7", ["1"])
    rows.append({"id": 9, "parent_id": 2, "unit_type": "point", "number": "6",
                 "citation": "art. 7 ust. 1 pkt 6", "page_from": 1})
    assert section_sequence(rows) == []


# ------------------------------------- the dense enumerations under a provision

#: How each kind's citation is spelled, following `unit` at the top of the file.
_SHORT = {"article": "art.", "paragraph": "§", "section": "ust.", "point": "pkt",
          "letter": "lit.", "tiret": "tiret", "chapter": "rozdz.",
          "division": "dz.", "book": "ks.", "annex": "zał."}


def siblings_of(kind, numbers, parent_type="article"):
    """A parent and its children of one kind, as `get_units` hands them over."""
    parent = f"{_SHORT[parent_type]} 9"
    rows = [{"id": 1, "parent_id": None, "unit_type": parent_type, "number": "9",
             "citation": parent, "page_from": 1}]
    for index, number in enumerate(numbers, start=2):
        rows.append({"id": index, "parent_id": 1, "unit_type": kind, "number": number,
                     "citation": f"{parent} {_SHORT[kind]} {number}".strip(),
                     "page_from": 1})
    return rows


@pytest.mark.parametrize("numbers", [
    ["1", "2"],
    ["1", "1a", "2"],
    ["1a", "1aa", "1b"],
    # Polish drafting has no q and no v, so these two pairs are consecutive.
    # Art. 17 ust. 1 of the CIT act runs the alphabet out in exactly this shape.
    ["4o", "4p", "4pa", "4r", "4s"],
    ["4t", "4u", "4w", "4x"],
])
def test_a_suffixed_punkt_continues_its_base(numbers):
    """1, 1a, 2 runs consecutively, and 1aa is an insertion between 1a and 1b."""
    assert numbering_gaps(siblings_of("point", numbers)) == []


@pytest.mark.parametrize("numbers,missing", [
    (["1", "3"], "pkt 2"),
    (["1", "1b"], "pkt 1a"),
    (["1", "1a", "1c"], "pkt 1b"),
    (["1", "2a"], "pkt 2"),
    (["4k", "4m"], "pkt 4l"),
    # What the check was after: the act prints "4h) –4j) (uchylone)" as one
    # range, so 4i and 4j are not units at all and the jump is all that is left.
    (["4h", "4k"], "pkt 4i i 4j"),
])
def test_a_punkt_missing_from_its_own_base_is_found(numbers, missing):
    """Only the first of these was found while the base was read on its own."""
    findings = numbering_gaps(siblings_of("point", numbers))
    assert [f.kind for f in findings] == ["numbering_gap"], f"brak {missing}"


@pytest.mark.parametrize("numbers", [
    ["a", "b", "c"],
    ["p", "r"], ["u", "w"],   # no q, no v
    # "aa" is the litera after "z" where the alphabet ran out, and it is equally
    # the litera inserted after "a" - `lit. ca` after `lit. c` is the commonest
    # spelling of it.  Nothing tells the two apart, so neither is a gap.
    ["z", "aa"], ["a", "aa"], ["c", "ca"], ["aa", "ab"],
])
def test_a_litera_of_another_length_says_nothing_about_what_lies_between(numbers):
    assert numbering_gaps(siblings_of("letter", numbers)) == []


@pytest.mark.parametrize("numbers", [["a", "c"], ["f", "h"], ["aa", "ac"]])
def test_a_missing_litera_is_found(numbers):
    """A litera's number has no leading count, so it used to skip the check whole."""
    findings = numbering_gaps(siblings_of("letter", numbers))
    assert [f.kind for f in findings] == ["numbering_gap"]


def test_a_suffix_jump_is_a_gap_among_punkty_and_not_among_ustepy():
    """The one is dense and the other is not, which is the whole of `_DENSE`."""
    assert [f.kind for f in numbering_gaps(siblings_of("point", ["1", "1a", "1c"]))] == [
        "numbering_gap"]
    assert section_sequence(article_with("116", ["1", "1a", "1c", "2"])) == []


# --------------------------------------------- siblings that do not run forwards


@pytest.mark.parametrize("kind,numbers", [
    ("point", ["1", "2", "3"]),
    ("section", ["1", "1a", "2"]),
    ("letter", ["a", "b"]),
    ("paragraph", ["1", "2"]),
    ("chapter", ["I", "II", "IX", "X"]),
    ("book", ["PIERWSZA", "DRUGA"]),
])
def test_siblings_in_order_raise_nothing(kind, numbers):
    assert sibling_order(siblings_of(kind, numbers, parent_type="division")) == []


@pytest.mark.parametrize("kind,numbers", [
    ("point", ["2", "1"]),
    ("section", ["2", "1a"]),
    ("paragraph", ["3", "2"]),
    ("letter", ["b", "a"]),
    # Roman figures sorted "IX" before "V" until `number_sort_key` learned to
    # read them, and this is the only check that would ever have said so.
    ("chapter", ["IX", "V"]),
    ("book", ["DRUGA", "PIERWSZA"]),
])
def test_a_sibling_going_backwards_is_reported(kind, numbers):
    findings = sibling_order(siblings_of(kind, numbers, parent_type="division"))
    assert [f.kind for f in findings] == ["sibling_order"]
    # Structural, so it is a reading somebody is asked to confirm.
    assert findings[0].needs_attention


def test_a_repeated_number_is_reported():
    findings = sibling_order(siblings_of("point", ["1", "1"]))
    assert [f.stored_text for f in findings] == ["art. 9 pkt 1 powtarza się"]


def test_units_of_different_kinds_are_not_compared_with_each_other():
    """"art. 9 ust. 1" and "art. 9 pkt 1" are siblings and both are numbered 1."""
    rows = siblings_of("section", ["1", "2"])
    rows.append({"id": 9, "parent_id": 1, "unit_type": "point", "number": "1",
                 "citation": "art. 9 pkt 1", "page_from": 1})
    assert sibling_order(rows) == []


def test_what_is_not_sequenced_is_left_alone():
    """A tiret has no number, a head may carry a title instead of one, and two
    annexes numbered 1 are what a text printing both sets of them looks like."""
    assert sibling_order(siblings_of("tiret", ["", "", ""])) == []
    assert sibling_order(siblings_of("chapter", ["", ""], parent_type="division")) == []
    assert sibling_order(siblings_of("annex", ["1", "2", "1"])) == []


# ------------------------------------------------------- gaps in a numbering


def points(*numbers):
    """An ustęp whose punkty are `numbers`, as the database would hold them."""
    return [unit(1, "section", "1")] + [
        unit(i, "point", n, parent_id=1) for i, n in enumerate(numbers, start=2)
    ]


def test_a_punkt_that_went_missing_is_still_reported():
    """A repealed punkt keeps its number, so 1) 4) really has lost two."""
    gaps = numbering_gaps(points("1", "4"))
    assert [g.stored_text for g in gaps] == ["po pkt 1 następuje pkt 4"]


def test_an_expanded_range_leaves_no_gap_behind():
    """The four findings this check made about the CIT act were all this.

    Its reading was right - the printed numbering really did jump - but the
    provisions were never missing, only collapsed onto one line.  Opening them
    closes the gap at the source rather than teaching the check to ignore it.
    """
    assert numbering_gaps(points("1", "2", "3", "4", "5", "6")) == []
    # ...and the letter-suffixed run the same range notation is used for.
    assert numbering_gaps(points("4g", "4h", "4i", "4j", "4k")) == []


# ------------------------------------------------ headings are dense as well


def test_a_chapter_missing_from_a_division_is_found():
    """Dział X of the GloBE act ran `Rozdział 1`, `Rozdział 3`: the heading of
    chapter 2 was taken for page furniture.  Only punkty and litery were
    asked, so the check read "bez przerw"."""
    findings = numbering_gaps(siblings_of("chapter", ["1", "3"]))
    assert [f.kind for f in findings] == ["numbering_gap"]


@pytest.mark.parametrize("numbers", [["1", "1a", "2"], ["1", "1aa", "1b"], ["1", "2"]])
def test_inserted_chapters_are_not_gaps(numbers):
    assert numbering_gaps(siblings_of("chapter", numbers)) == []


@pytest.mark.parametrize("numbers,gap", [
    (["I", "II", "III"], False),
    (["IIA", "IIB", "IIC"], False),      # read greedily, "IIC" was ninety-eight
    (["IV", "IVA", "V"], False),
    (["I", "III"], True),
    (["IIA", "IIC"], True),
])
def test_divisions_numbered_in_roman_are_read_as_numbers(numbers, gap):
    findings = numbering_gaps(siblings_of("division", numbers))
    assert bool(findings) is gap


@pytest.mark.parametrize("unit_type,label,heading", [
    ("part", "Część", "ogólna"),
    ("division", "Dział", "spadku"),
    ("chapter", "Rozdział", "1aa"),
])
def test_a_heading_with_no_number_is_reported(unit_type, label, heading):
    """Each of these was a title or a number the parser did not read as one."""
    row = unit(1, unit_type, "", label=label, heading=heading)
    findings = numbering_gaps([row])
    assert [f.kind for f in findings] == ["numbering_gap"]
    assert heading in findings[0].stored_text


def test_a_provision_outside_any_article_is_reported():
    """The O and I renditions of the GloBE act opened at pkt 2 of art. 2 - the
    whole first page had been set aside as another act's - and every check
    comparing what was left found it consistent."""
    rows = [
        {"id": 1, "parent_id": None, "unit_type": "point", "number": "2",
         "citation": "pkt 2", "page_from": 2},
        {"id": 2, "parent_id": None, "unit_type": "article", "number": "3",
         "citation": "art. 3", "page_from": 2},
    ]
    notes = [f.stored_text for f in numbering_gaps(rows)]
    assert notes == ["pkt 2 stoi poza jakimkolwiek artykułem"]


def test_an_art_1_set_aside_before_the_act_is_reported_on_the_first_stored_article():
    """The KKS as published opened at art. 16: its first page went to the
    position before, and art. 1 with it.  Nothing else asked."""
    from polish_law_toolkit.diffing import SourceLine, numbering_gaps
    rows = [{"id": 1, "parent_id": None, "unit_type": "article", "number": "16",
             "citation": "art. 16", "label": "Art. 16.", "page_from": 2}]
    set_aside = [SourceLine(ordinal=0, page=1, text="( , Art. 1.-Kodeks postępowania",
                            role="front_matter")]
    found = [d for d in numbering_gaps(rows, set_aside) if "art. 1 stoi" in d.stored_text]
    assert len(found) == 1 and found[0].unit_id == 1 and found[0].page == 1


def test_a_text_cut_from_inside_an_act_is_not_asked_to_open_at_art_1():
    from polish_law_toolkit.diffing import numbering_gaps
    rows = [{"id": 1, "parent_id": None, "unit_type": "article", "number": "16",
             "citation": "art. 16", "label": "Art. 16.", "page_from": 2}]
    assert not [d for d in numbering_gaps(rows, []) if "art. 1 stoi" in d.stored_text]


# ------------------------------------------------- tight rules (K2.1 - K2.3)


@pytest.mark.parametrize(
    "source,stored",
    [
        ("nie", ""),
        ("oraz", ""),
        ("", "dowolny dopisany tekst"),
        ("", "nie"),
        ("nie", "nie dotyczy"),
    ],
)
def test_a_dropped_or_added_word_is_never_taken_for_a_marker(source, stored):
    """A lost negation or an added paragraph used to pass as "unit marker"
    because the pattern accepted any short run of letters and an empty side."""
    assert classify(source, stored) == "unexplained"


@pytest.mark.parametrize("source", ["Art. 5.", "§ 3.", "4h)", "a)", "2."])
def test_a_real_marker_lifted_into_the_unit_fields_is_still_explained(source):
    assert classify(source, "") == "marker"


def test_a_bracket_opening_a_point_is_compared_where_the_pdf_printed_it():
    """The PDF prints `[4) z chwilą`; the database keeps `4)` in the marker
    fields and `[z chwilą` in the text.  Putting the marker back *before* the
    bracket manufactured thousands of "punctuation" differences."""
    rows = [unit(1, "point", "4", text="[z chwilą wejścia w życie")]
    lines = [src(0, "[4) z chwilą wejścia w życie", 1, "marker", [1])]
    assert compare(rows, lines) == []
    assert stored_side(rows[0], lines, {1: rows[0]}).startswith("[4) z chwilą")


def test_the_same_goes_for_the_angle_bracket_of_a_new_wording():
    rows = [unit(1, "point", "4", text="<z chwilą wejścia w życie")]
    lines = [src(0, "<4) z chwilą wejścia w życie", 1, "marker", [1])]
    assert compare(rows, lines) == []


@pytest.mark.parametrize(
    "source,stored",
    [("o wartości 30 %", "o wartości 30"), ("§ 3", "3"), ("„zwana Radą”", "zwana Radą"),
     ("liczba 30", "liczba 3 0")],
)
def test_a_lost_sign_or_a_number_split_into_digits_is_not_punctuation(source, stored):
    assert classify(source, stored) == "unexplained"


def test_a_hyphen_in_the_middle_of_a_line_is_not_a_line_break_join():
    """`polsko - niemiecki` read back as `polskoniemiecki` is a lost hyphen of
    a compound, not a word rejoined across a line break."""
    rows = [unit(1, "section", "1", text="umowa polskoniemiecka")]
    lines = [src(0, "1. umowa polsko - niemiecka", 1, "marker", [1])]
    kinds = [d.kind for d in compare(rows, lines)]
    assert kinds and "hyphenation" not in kinds


def test_a_hyphen_ending_a_line_is_a_line_break_join():
    rows = [unit(1, "section", "1", text="uzasadnienie oddalonego wniosku")]
    lines = [src(0, "1. uzasadnie-", 1, "marker", [1]),
             src(1, "nie oddalonego wniosku", 1)]
    assert {d.kind for d in compare(rows, lines)} == {"hyphenation"}


def test_a_range_printed_with_a_hyphen_instead_of_an_en_dash_is_only_punctuation():
    rows = [unit(i, "point", n, text="(uchylone).") for i, n in [(1, "4"), (2, "5"), (3, "6")]]
    lines = [src(0, "4)-6) (uchylone).", 3, "marker", [1, 2, 3])]
    assert {d.kind for d in compare(rows, lines)} == {"punctuation"}


def test_a_range_printed_without_the_first_bracket_is_put_back_as_printed():
    rows = [unit(i, "point", n, text="(uchylone),") for i, n in [(1, "4l"), (2, "4m"), (3, "4o")]]
    lines = [src(0, "4l–4o) (uchylone),", 3, "marker", [1, 2, 3])]
    assert compare(rows, lines) == []


def test_a_compound_broken_with_a_doubled_hyphen_is_still_a_line_break_join():
    rows = [unit(1, "section", "1", text="kasie oszczędnościowo-kredytowej")]
    lines = [src(0, "1. kasie oszczędnościowo-", 1, "marker", [1]),
             src(1, "-kredytowej", 1)]
    assert {d.kind for d in compare(rows, lines)} <= {"hyphenation"}


def test_a_bracket_the_pdf_printed_after_the_marker_stays_after_it():
    rows = [unit(1, "section", "5", text="[Stawka podatku wynosi 20%")]
    lines = [src(0, "5. [Stawka podatku wynosi 20%", 1, "marker", [1])]
    assert compare(rows, lines) == []


# --------------------------------------------- lines that only look like markers


def test_the_tail_of_a_journal_reference_on_a_new_line_is_explained_not_reported():
    """`(Dz. U. z 2023 r. poz. 1646);` wrapped so that `1646);` opens a line.
    151 of the 1 619 findings were this, and each one sent a reviewer to the PDF
    to find out it was nothing."""
    rows = [unit(1, "section", "1", text="zmiana (Dz. U. z 2023 r. poz. 1646);")]
    lines = [src(0, "1. zmiana (Dz. U. z 2023 r. poz.", 1, "marker", [1]),
             src(1, "1646);", 1, "swallowed")]
    findings = swallowed_markers(rows, lines)
    assert [f.kind for f in findings] == ["reference_end"]
    assert not findings[0].needs_attention


def test_a_line_of_nothing_but_footnote_marks_is_explained():
    rows = [unit(1, "section", "1", text="treść")]
    lines = [src(0, "1. treść,", 1, "marker", [1]), src(1, "6) 7)", 1, "swallowed")]
    findings = swallowed_markers(rows, lines)
    assert [f.kind for f in findings] == ["footnote_marks"]
    assert not findings[0].needs_attention


def test_a_real_marker_with_text_after_its_bracket_is_still_reported():
    rows = [unit(1, "section", "1", text="zmiany:")]
    lines = [src(0, "1. zmiany:", 1, "marker", [1]), src(1, "2) wprowadza się", 1, "swallowed")]
    findings = swallowed_markers(rows, lines)
    assert [f.kind for f in findings] == ["swallowed_marker"]
    assert findings[0].needs_attention


# ------------------------------------------------------------- soft hyphen (B2)


def test_a_soft_hyphen_at_the_end_of_a_line_is_a_line_break_join():
    """1 190 provisions held an invisible U+00AD with a space after it:
    "księ\u00ad gi".  It is where the typesetter broke the word."""
    rows = [unit(1, "section", "1", text="prowadzi księgi przychodów")]
    lines = [src(0, "1. prowadzi księ\u00ad", 1, "marker", [1]),
             src(1, "gi przychodów", 1)]
    assert {d.kind for d in compare(rows, lines)} == {"hyphenation"}


# ------------------------------------------- how a unit may end without being cut off (K12.1)


def unit_row(uid, unit_type, number, text, parent_id=None, citation=None):
    row = unit(uid, unit_type, number, text=text, parent_id=parent_id)
    row["citation"] = citation or f"{unit_type} {number}"
    return row


def test_a_table_in_an_annex_is_not_called_cut_off_for_lacking_a_full_stop():
    from polish_law_toolkit.diffing import unterminated_units

    rows = [unit_row(1, "annex", "1", "Grupa 1 stawka 2,5"), ]
    found = unterminated_units(rows, [])
    assert [f.kind for f in found] == ["ending_in_annex"] and not found[0].needs_attention


def test_a_provision_followed_only_by_repealed_ones_has_lost_its_full_stop_to_a_later_amendment():
    from polish_law_toolkit.diffing import unterminated_units

    rows = [unit_row(1, "article", "97", None),
            unit_row(2, "point", "1", "opinię", parent_id=1),
            unit_row(3, "point", "2", "(uchylony)", parent_id=1)]
    found = unterminated_units(rows, [])
    assert [f.kind for f in found] == ["ending_before_repealed"]


def test_an_item_hung_on_a_conjunction_is_not_reported_as_cut_off():
    from polish_law_toolkit.diffing import unterminated_units

    rows = [unit_row(1, "article", "5", None),
            unit_row(2, "point", "1", "sprzedaje towar lub", parent_id=1),
            unit_row(3, "point", "2", "świadczy usługę.", parent_id=1)]
    assert unterminated_units(rows, []) == []


def test_the_last_item_before_a_common_part_runs_on_into_it_and_is_not_reported():
    from polish_law_toolkit.diffing import unterminated_units

    rows = [dict(unit_row(1, "section", "1", "Podatnik, który:"), outro_text="składa deklarację."),
            unit_row(2, "point", "1", "prowadzi działalność", parent_id=1)]
    assert unterminated_units(rows, []) == []


def test_the_last_paragraph_of_an_article_is_asked_how_it_ends():
    from polish_law_toolkit.diffing import unterminated_units

    rows = [unit_row(1, "article", "5", None),
            unit_row(2, "section", "1", "Pierwszy ustęp.", parent_id=1),
            unit_row(3, "section", "2", "podlega karze, o której mowa w § 1", parent_id=1)]
    found = unterminated_units(rows, [])
    assert [f.kind for f in found] == ["unit_ending"]


def test_an_ordinary_provision_cut_in_the_middle_of_a_sentence_still_needs_a_person():
    from polish_law_toolkit.diffing import unterminated_units

    rows = [unit_row(1, "article", "5", None),
            unit_row(2, "section", "1", "podlega karze, o której mowa w art. 24", parent_id=1),
            unit_row(3, "section", "2", "Drugi ustęp.", parent_id=1)]
    found = unterminated_units(rows, [])
    assert [f.kind for f in found] == ["unit_ending"] and found[0].needs_attention


def test_a_line_that_continues_the_sentence_above_is_explained_whatever_the_indentation_said():
    """K20.1: 1 427 reattachments were one shape, and the sure ones - a lower
    case line after a line that closed nothing - waited for a person like the
    doubtful ones."""
    from polish_law_toolkit.diffing import interventions

    rows = [unit(1, "point", "4", text="w terminie 30 dni od dnia"), unit(2, "point", "5")]
    lines = [src(0, "4) w terminie 30 dni od dnia", 1, "marker", [1]),
             SourceLine(ordinal=1, page=1, text="doręczenia decyzji", role="reattached",
                        unit_id=1, intended_unit_id=2)]
    found = interventions(rows, lines)
    assert [f.kind for f in found] == ["reattached_sentence"] and not found[0].needs_attention


def test_the_second_half_of_a_hyphenated_word_is_explained_not_flagged():
    """"badawczo-" and then "-rozwojowej;" set at the margin: one word, which
    the parser had already put back with its first half."""
    from polish_law_toolkit.diffing import interventions

    rows = [unit(1, "point", "1", text="działalności badawczo-"), unit(2, "point", "2")]
    lines = [src(0, "1) działalności badawczo-", 1, "marker", [1]),
             SourceLine(ordinal=1, page=1, text="-rozwojowej;", role="reattached",
                        unit_id=1, intended_unit_id=2)]
    found = interventions(rows, lines)
    assert [f.kind for f in found] == ["reattached_hyphen"] and not found[0].needs_attention


def test_a_reattached_line_after_a_finished_sentence_is_still_a_doubt():
    from polish_law_toolkit.diffing import interventions

    rows = [unit(1, "point", "4", text="w terminie 30 dni."), unit(2, "point", "5")]
    lines = [src(0, "4) w terminie 30 dni.", 1, "marker", [1]),
             SourceLine(ordinal=1, page=1, text="Wyjątek stanowi art. 5.", role="reattached",
                        unit_id=1, intended_unit_id=2)]
    found = interventions(rows, lines)
    assert [f.kind for f in found] == ["reattached"] and found[0].needs_attention


@pytest.mark.parametrize("pdf_text, stored_text", [
    ("Podatnik nie może odliczyć podatku naliczonego", "Podatnik może odliczyć podatku naliczonego"),
    ("podatek oraz opłatę pobiera urząd", "podatek opłatę pobiera urząd"),
    ("stawka wynosi 19 % podstawy", "stawka wynosi 19 podstawy"),
    ("przepis § 2 stosuje się", "przepis 2 stosuje się"),
    ("wyraz „specjalny” oznacza coś", "wyraz specjalny oznacza coś"),
])
def test_a_lost_negation_conjunction_sign_or_quotation_mark_is_not_explained_away(pdf_text, stored_text):
    """K2.7: the small words and signs the comparison used to wave through as punctuation."""
    rows = [unit(1, "section", "1", text=stored_text)]
    lines = [src(0, "1. " + pdf_text, 1, "marker", [1])]
    differences = compare(rows, lines)
    assert differences and all(d.needs_attention for d in differences), differences


def test_a_line_filed_under_the_wrong_provision_is_not_seen_by_unit_match_but_by_swallowed_markers():
    """K2.7 / weakness 4: the limitation is on record, and so is the check that carries it."""
    from polish_law_toolkit.diffing import swallowed_markers
    rows = [unit(1, "section", "1", text="pierwszy drugi tekst"), unit(2, "section", "2", text="")]
    lines = [src(0, "1. pierwszy", 1, "marker", [1]),
             SourceLine(ordinal=1, page=1, text="2. drugi tekst", role="swallowed", unit_id=1)]
    assert not any(d.needs_attention for d in compare(rows, lines))   # the comparison cannot see it ...
    assert [d.kind for d in swallowed_markers(rows, lines)] == ["swallowed_marker"]   # ... this does


@pytest.mark.parametrize("source,stored", [("5", "15"), ("2", "12"), ("30", "300")])
def test_a_number_that_changed_is_not_explained_as_a_marker(source, stored):
    assert classify(source, stored) == "unexplained"


@pytest.mark.parametrize("source", ["5 )", "5)", "5 ) 6 )"])
def test_a_footnote_mark_spelled_with_a_space_before_the_bracket_is_a_footnote_ref(source):
    assert classify(source, "") == "footnote_ref"
