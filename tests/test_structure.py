"""Structural parsing checked against the real text of three very different acts.

Every expected string below is the wording of the provision as published, so a
regression in the PDF stage shows up here as a mismatch rather than as a silently
mangled database.
"""

from conftest import find


def units_of(parsed, kind):
    return [u for u in parsed.root.walk() if u.unit_type == kind]


# ------------------------------------------------------- CIT (article/ustęp/pkt)


def test_cit_parses_without_warnings(cit):
    _doc, parsed = cit
    assert parsed.warnings == []


def test_cit_article_one_structure(cit):
    _doc, parsed = cit
    art = find(parsed.root, "art. 1")
    assert art.label == "Art. 1"
    ust1 = find(parsed.root, "art. 1 ust. 1")
    assert ust1.text == (
        "Ustawa reguluje opodatkowanie podatkiem dochodowym dochodów osób prawnych "
        "i spółek kapitałowych w organizacji."
    )


def test_cit_intro_children_and_common_part(cit):
    """art. 1 ust. 3 pkt 1a: introduction, three literas, then a common part."""
    _doc, parsed = cit
    pkt = find(parsed.root, "art. 1 ust. 3 pkt 1a")
    assert pkt.intro_text.startswith("spółek jawnych mających siedzibę lub zarząd")
    assert pkt.intro_text.endswith("spółka jawna nie złoży:")
    assert [c.number for c in pkt.children] == ["a", "b", "c"]
    assert pkt.outro_text.startswith("– do naczelnika urzędu skarbowego")
    assert pkt.text is None  # a unit with children carries intro/outro instead


def test_cit_letter_text(cit):
    _doc, parsed = cit
    lit = find(parsed.root, "art. 1 ust. 3 pkt 1a lit. b")
    assert lit.text == (
        "aktualizacji informacji, o której mowa w lit. a, w terminie 14 dni, "
        "licząc od dnia zaistnienia zmian w składzie podatników, lub"
    )


def test_cit_footnote_reference_removed_from_text(cit):
    """The superscript "2)" after "z późn. zm." is a marker, not part of the text."""
    _doc, parsed = cit
    lit = find(parsed.root, "art. 1 ust. 3 pkt 1a lit. a")
    assert "z późn. zm.), lub" in lit.text
    assert 2 in lit.footnote_refs


def test_cit_chapter_heading(cit):
    _doc, parsed = cit
    chapter = next(u for u in parsed.root.walk() if u.unit_type == "chapter")
    assert (chapter.number, chapter.heading) == ("1", "Podmiot i przedmiot opodatkowania")
    assert chapter.citation == "rozdz. 1"


def test_cit_repealed_unit(cit):
    _doc, parsed = cit
    assert find(parsed.root, "art. 1 ust. 6").text == "(uchylony)"


def test_cit_tax_rate_provision(cit):
    _doc, parsed = cit
    assert find(parsed.root, "art. 19 ust. 1 pkt 1").text == "19 % podstawy opodatkowania;"


def test_cit_annexes_are_kept_verbatim(cit):
    _doc, parsed = cit
    annexes = units_of(parsed, "annex")
    assert annexes, "the annex block should produce at least one unit"
    assert "WYKAZ ROCZNYCH STAWEK AMORTYZACYJNYCH" in annexes[0].text
    # Annexes are tables: their line structure is preserved, not flattened.
    assert "\n" in annexes[0].text


# -------------------------------------------------- KPC (article/§, superscripts)


def test_kpc_parses_without_warnings(kpc):
    _doc, parsed = kpc
    assert parsed.warnings == []


def test_kpc_superscript_article(kpc):
    _doc, parsed = kpc
    art = find(parsed.root, "art. 4¹")
    assert art is not None
    assert art.number_raw == "4[1]"
    assert art.path == "art_4-1"
    assert art.text.startswith(
        "Z uprawnienia przewidzianego w przepisach postępowania stronom "
        "i uczestnikom postępowania nie wolno czynić użytku niezgodnego z celem"
    )


def test_kpc_article_numbering_is_ordered(kpc):
    _doc, parsed = kpc
    numbers = [u.number for u in units_of(parsed, "article")]
    assert numbers[:6] == ["1", "2", "3", "4", "4¹", "5"]


def test_kpc_superscript_point(kpc):
    _doc, parsed = kpc
    pkt = find(parsed.root, "art. 17 pkt 4¹")
    assert pkt.text == "o wydanie orzeczenia zastępującego uchwałę o podziale spółdzielni;"
    siblings = [c.number for c in find(parsed.root, "art. 17").children]
    assert "4" in siblings and "4¹" in siblings
    assert siblings.index("4") < siblings.index("4¹")


def test_kpc_paragraphs_nest_inside_articles(kpc):
    _doc, parsed = kpc
    art9 = find(parsed.root, "art. 9")
    assert [c.unit_type for c in art9.children] == ["paragraph"] * len(art9.children)
    assert find(parsed.root, "art. 9 § 1") is not None


def test_kpc_deep_systematisation(kpc):
    _doc, parsed = kpc
    kinds = {u.unit_type for u in parsed.root.walk()}
    assert {"part", "book", "title", "division", "chapter", "subdivision"} <= kinds
    book = next(u for u in parsed.root.walk() if u.unit_type == "book")
    assert book.number == "PIERWSZA" and book.heading == "PROCES"


def test_kpc_simplified_procedure_article(kpc):
    _doc, parsed = kpc
    unit = find(parsed.root, "art. 505¹ § 1")
    assert unit is not None
    assert "postępowaniu uproszczonym" in unit.text


# ------------------------------------------------------------ VAT (divisions)


def test_vat_parses_without_warnings(vat):
    _doc, parsed = vat
    assert parsed.warnings == []


def test_vat_standard_rate(vat):
    _doc, parsed = vat
    unit = find(parsed.root, "art. 41 ust. 1")
    assert unit.text.startswith("Stawka podatku wynosi 22 %")


def test_vat_cross_reference_does_not_open_an_article(vat):
    """A wrapped "art. 124." in running text must stay running text."""
    _doc, parsed = vat
    numbers = [u.number for u in units_of(parsed, "article")]
    assert numbers == sorted(set(numbers), key=numbers.index)  # no repeats
    assert len(numbers) == len(set(numbers))


def test_vat_tiret_level(vat):
    _doc, parsed = vat
    tirets = units_of(parsed, "tiret")
    assert tirets, "the VAT excerpt contains tiret-level enumerations"
    for t in tirets:
        assert t.citation.count("tiret") == 1
        assert t.text


def test_every_unit_has_a_unique_path(cit, kpc, vat):
    for _doc, parsed in (cit, kpc, vat):
        paths = [u.path for u in parsed.root.walk() if u.path]
        assert len(paths) == len(set(paths))


def test_no_unit_loses_its_text(cit, kpc, vat):
    """Only systematisation units and enumeration parents may lack own text."""
    for _doc, parsed in (cit, kpc, vat):
        for unit in parsed.root.walk():
            if unit.is_basic and not unit.children:
                assert unit.own_text(), f"{unit.citation} has no text"


def test_kpc_article_with_a_letter_index(kpc):
    """``Art. 505[1a].`` is art. 505-1a, not a sentence inside art. 505-1 § 3."""
    _doc, parsed = kpc
    art = find(parsed.root, "art. 505¹ᵃ")
    assert art is not None
    assert art.number_raw == "505[1a]"
    assert art.path == "art_505-1a"
    assert art.text.startswith("W sprawach, w których wartość przedmiotu sporu")
    # The paragraph before it must not have swallowed the article header.
    assert "Art. 505" not in (find(parsed.root, "art. 505¹ § 3").text or "")


def test_superscript_cross_references_inside_running_text(kpc):
    _doc, parsed = kpc
    unit = find(parsed.root, "art. 505¹ § 2 pkt 4")
    assert "art. 477⁸ § 2" in unit.text
    assert "[" not in unit.text


def test_vat_systematisation_headings(vat):
    """Centred headings must be recognised from the page's own margins."""
    _doc, parsed = vat
    headings = [
        (u.unit_type, u.number, u.heading)
        for u in parsed.root.walk()
        if u.unit_type in ("division", "chapter")
    ]
    assert ("division", "I", "Przepisy ogólne") in headings
    assert ("division", "VIII", "Wysokość opodatkowania") in headings
    assert find(parsed.root, "art. 41").citation == "art. 41"


def test_title_block_is_not_mistaken_for_a_preamble(cit, kpc, vat):
    """Only real prose becomes a preamble; the title block is metadata."""
    for _doc, parsed in (cit, kpc, vat):
        assert not [u for u in parsed.root.walk() if u.unit_type == "preamble"]
        assert "USTAWA" in parsed.stats["title_lines"]


def test_margin_annotation_does_not_leak_into_the_title(vat):
    """The note beside the title shares its baseline but not its column."""
    doc, parsed = vat
    assert "z dnia 11 marca 2004 r." in parsed.stats["title_lines"]
    assert doc.margin_notes[0].startswith("Opracowano na podstawie:")
    assert "poz. 507, 846." in doc.margin_notes[0]
