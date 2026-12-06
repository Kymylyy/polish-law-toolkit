"""Structural parsing, exercised on hand-written lines.

The x0 values mirror the real typesetting: a unit's marker hangs one step to the
left of the column its own text runs in, while an ustęp indents its first line
instead.  Getting those columns right is what the tests are about.
"""

from types import SimpleNamespace

from conftest import LADDER, build, find, line

from polish_law_toolkit.parsing.builder import TreeBuilder


def test_article_section_point_letter_nesting():
    root = build([
        line(97, "Art. 1. 1. Ustawa reguluje opodatkowanie dochodów"),
        line(71, "osób prawnych."),
        line(97, "2. Przepisy stosuje się również do:"),
        line(71, "1) spółek komandytowych mających siedzibę"),
        line(97, "na terytorium Rzeczypospolitej Polskiej;"),
        line(71, "2) spółek jawnych, jeżeli nie złożą:"),
        line(97, "a) informacji o podatnikach,"),
        line(97, "b) aktualizacji tej informacji;"),
    ])
    art = find(root, "art. 1")
    assert art is not None and [c.citation for c in art.children] == ["art. 1 ust. 1", "art. 1 ust. 2"]

    ust1 = find(root, "art. 1 ust. 1")
    assert ust1.text == "Ustawa reguluje opodatkowanie dochodów osób prawnych."

    ust2 = find(root, "art. 1 ust. 2")
    assert ust2.intro_text == "Przepisy stosuje się również do:"
    assert [c.number for c in ust2.children] == ["1", "2"]

    pkt1 = find(root, "art. 1 ust. 2 pkt 1")
    assert pkt1.text == (
        "spółek komandytowych mających siedzibę na terytorium Rzeczypospolitej Polskiej;"
    )
    assert [c.number for c in find(root, "art. 1 ust. 2 pkt 2").children] == ["a", "b"]


def test_common_part_after_an_enumeration():
    """A line returning to the parent's column is a *część wspólna*."""
    root = build([
        line(97, "Art. 5. 1. Zwalnia się od podatku:"),
        line(71, "1) dochody rolnicze;"),
        line(71, "2) dochody leśne;"),
        line(71, "– w zakresie określonym w odrębnych przepisach."),
    ])
    ust = find(root, "art. 5 ust. 1")
    assert ust.intro_text == "Zwalnia się od podatku:"
    assert [c.number for c in ust.children] == ["1", "2"]
    assert ust.outro_text == "– w zakresie określonym w odrębnych przepisach."
    # The common part belongs to the ustęp, not to the last punkt.
    assert find(root, "art. 5 ust. 1 pkt 2").outro_text is None


def test_dash_opening_a_common_part_is_not_a_tiret():
    """The dash sits one column left of where a tiret of the litera would sit."""
    root = build([
        line(97, "Art. 1. 3. Przepisy stosuje się do:"),
        line(71, "1a) spółek jawnych, jeżeli nie złożą:"),
        line(97, "a) informacji o podatnikach,"),
        line(97, "b) aktualizacji informacji, lub"),
        line(97, "– do naczelnika urzędu skarbowego właściwego dla spółki."),
    ])
    pkt = find(root, "art. 1 ust. 3 pkt 1a")
    assert [c.unit_type for c in pkt.children] == ["letter", "letter"]
    assert pkt.outro_text.startswith("– do naczelnika")
    assert not any(u.unit_type == "tiret" for u in root.walk())


def test_real_tiret_nests_under_the_litera():
    root = build([
        line(97, "Art. 2. 1. Ilekroć mowa o:"),
        line(71, "1) budynku – rozumie się przez to:"),
        line(97, "a) obiekt, który:"),
        line(120, "– jest trwale związany z gruntem,"),
        line(120, "– posiada fundamenty,"),
        line(97, "b) inny obiekt budowlany;"),
    ])
    lit_a = find(root, "art. 2 ust. 1 pkt 1 lit. a")
    assert [c.unit_type for c in lit_a.children] == ["tiret", "tiret"]
    assert lit_a.children[0].text == "jest trwale związany z gruntem,"
    assert lit_a.children[0].citation == "art. 2 ust. 1 pkt 1 lit. a tiret 1"
    assert [c.number for c in find(root, "art. 2 ust. 1 pkt 1").children] == ["a", "b"]


def test_a_double_tiret_nests_under_its_tiret():
    """The deepest unit drafting has, and the one rung of the ladder untested.

    Which is also the whole chain in one document - artykuł, ustęp, punkt,
    litera, tiret, podwójne tiret - so `walk` reading it back in order says
    that every rank nests where `UNIT_RANK` puts it.
    """
    root = build([
        line(97, "Art. 7. 1. Ilekroć w ustawie mowa o:"),
        line(71, "1) budynku – rozumie się przez to:"),
        line(97, "a) obiekt budowlany, który:"),
        line(120, "– jest trwale związany z gruntem, w tym:"),
        line(145, "– – budynek mieszkalny,"),
        line(145, "– – budynek gospodarczy,"),
        line(120, "– posiada fundamenty;"),
    ])
    assert [(u.unit_type, u.ordinal) for u in root.walk()][1:] == [
        ("article", 1), ("section", 1), ("point", 1), ("letter", 1),
        ("tiret", 1), ("double_tiret", 1), ("double_tiret", 2), ("tiret", 2),
    ]
    tiret = find(root, "art. 7 ust. 1 pkt 1 lit. a tiret 1")
    assert tiret.intro_text == "jest trwale związany z gruntem, w tym:"
    # Numberless, so they are ordered by position rather than by a sort key.
    assert [c.text for c in tiret.children] == [
        "budynek mieszkalny,", "budynek gospodarczy,",
    ]
    assert find(root, "art. 7 ust. 1 pkt 1 lit. a tiret 1 podwójne tiret 2") is not None


def test_superscript_indices_in_numbers():
    root = build([
        line(97, "Art. 4[1]. Z uprawnienia nie wolno czynić użytku."),
        line(97, "Art. 17. Do właściwości sądów należą sprawy:"),
        line(71, "4) o wydanie orzeczenia;"),
        line(71, "4[1]) o uchylenie uchwały;"),
        line(71, "5) o ochronę praw autorskich;"),
    ])
    assert find(root, "art. 4¹").text == "Z uprawnienia nie wolno czynić użytku."
    assert find(root, "art. 4¹").path == "art_4-1"
    pkts = [c.number for c in find(root, "art. 17").children]
    assert pkts == ["4", "4¹", "5"]
    assert find(root, "art. 17 pkt 4¹").path == "art_17/pkt_4-1"


def test_paragraph_under_article_code_style():
    root = build([
        line(97, "Art. 9. § 1. Rozpoznawanie spraw odbywa się jawnie."),
        line(97, "§ 2. Strony mają prawo przeglądać akta."),
        line(97, "Art. 10. Sąd dąży do ugodowego załatwienia sprawy."),
    ])
    art9 = find(root, "art. 9")
    assert [c.citation for c in art9.children] == ["art. 9 § 1", "art. 9 § 2"]
    assert find(root, "art. 9 § 2").text == "Strony mają prawo przeglądać akta."
    assert find(root, "art. 10").text.startswith("Sąd dąży")


def test_paragraph_as_top_level_unit_regulation_style():
    root = build([
        line(97, "§ 1. Rozporządzenie określa:"),
        line(71, "1) sposób prowadzenia rejestru;"),
        line(71, "2) wzór wniosku."),
        line(97, "§ 2. Rozporządzenie wchodzi w życie po upływie 14 dni."),
    ])
    assert [c.citation for c in root.children] == ["§ 1", "§ 2"]
    assert [c.number for c in find(root, "§ 1").children] == ["1", "2"]


def test_systematisation_headings_and_their_titles():
    root = build([
        line(244, "Rozdział 1", centered=True),
        line(176, "Podmiot i przedmiot opodatkowania", centered=True),
        line(97, "Art. 1. Ustawa reguluje opodatkowanie."),
        line(244, "Rozdział 2", centered=True),
        line(200, "Przychody", centered=True),
        line(97, "Art. 12. Przychodami są otrzymane pieniądze."),
    ])
    chapters = [c for c in root.children if c.unit_type == "chapter"]
    assert [(c.number, c.heading) for c in chapters] == [
        ("1", "Podmiot i przedmiot opodatkowania"),
        ("2", "Przychody"),
    ]
    assert [c.label for c in chapters[0].children] == ["Art. 1"]
    assert [c.label for c in chapters[1].children] == ["Art. 12"]
    # A citation restarts at the article - the chapter chain is not part of it.
    assert find(root, "art. 12").citation == "art. 12"
    assert chapters[1].citation == "rozdz. 2"


def test_deep_systematisation_closes_on_a_higher_level():
    root = build([
        line(230, "KSIĘGA PIERWSZA", centered=True),
        line(250, "PROCES", centered=True),
        line(250, "TYTUŁ I", centered=True),
        line(260, "Sąd", centered=True),
        line(250, "DZIAŁ I", centered=True),
        line(255, "Właściwość sądu", centered=True),
        line(97, "Art. 15. Sąd właściwy w chwili wniesienia pozwu."),
        line(230, "KSIĘGA DRUGA", centered=True),
        line(250, "POSTĘPOWANIE NIEPROCESOWE", centered=True),
        line(97, "Art. 506. Sąd wszczyna postępowanie na wniosek."),
    ])
    books = [c for c in root.children if c.unit_type == "book"]
    assert [b.number for b in books] == ["PIERWSZA", "DRUGA"]
    assert find(root, "art. 15").depth == 3  # book > title > division > article
    assert find(root, "art. 506").depth == 1


def test_letters_do_not_nest_inside_letters():
    """A wrapped citation must not open a litera inside a litera."""
    root = build([
        line(97, "Art. 3. 1. Stosuje się do podmiotów:"),
        line(71, "1) wymienionych w:"),
        line(97, "a) załączniku nr 1 do ustawy,"),
        line(97, "b) przepisach wykonawczych wydanych na podstawie lit."),
        line(120, "a) i b) niniejszego punktu;"),
    ])
    lit_b = find(root, "art. 3 ust. 1 pkt 1 lit. b")
    assert lit_b.children == []
    assert lit_b.text.endswith("a) i b) niniejszego punktu;")


def test_numbering_must_move_forward():
    """A punkt numbered lower than its predecessor is running text."""
    root = build([
        line(97, "Art. 4. 1. Przepis stosuje się:"),
        line(71, "1) w roku podatkowym;"),
        line(71, "2) w latach następnych, o czym mowa w ust. 1"),
        line(97, "1) oraz w przepisach odrębnych."),
    ])
    pkts = find(root, "art. 4 ust. 1").children
    assert [p.number for p in pkts] == ["1", "2"]
    assert pkts[1].text.endswith("1) oraz w przepisach odrębnych.")


def test_an_ordinal_in_running_text_does_not_open_an_ustep():
    """A Polish ordinal is set exactly like an ustęp number.

    "w terminie do końca 18. miesiąca" wrapping just before the ordinal put an
    `art. 134 ust. 18` into DU/2024/1685 and swallowed the five ustępy after it,
    because 18 follows 1 as happily as 2 does.  What follows the number is the
    only thing that separates them.
    """
    root = build([
        line(97, "Art. 134. 1. Podatnicy składają zeznania w terminie do końca"),
        line(71, "18. miesiąca następującego po zakończeniu roku podatkowego."),
        line(97, "2. Zeznania składa się elektronicznie."),
    ])
    art = find(root, "art. 134")
    assert [c.citation for c in art.children] == ["art. 134 ust. 1", "art. 134 ust. 2"]
    assert find(root, "art. 134 ust. 1").text.endswith(
        "do końca 18. miesiąca następującego po zakończeniu roku podatkowego."
    )


def test_an_ustep_that_lost_its_indent_still_opens():
    """The test is what follows the number, not where the line starts.

    CIT art. 15 ust. 1zb is set flush left in the 2017 consolidated text, on the
    column its own text runs in - a typesetting slip.  It opens a sentence, so
    it is an ustęp whatever column it sits on.
    """
    root = build([
        line(97, "Art. 15. 1za. Kosztem są wydatki na żłobek."),
        line(71, "1zb. Przez koszty utworzenia zakładowego żłobka rozumie się koszty"),
        line(97, "poniesione do dnia wpisu do rejestru."),
        line(97, "2. (uchylony)"),
    ])
    assert [c.number for c in find(root, "art. 15").children] == ["1za", "1zb", "2"]
    assert find(root, "art. 15 ust. 2").text == "(uchylony)"


def test_gdzie_glossary_nests_as_child_points():
    """The 'wzoru: / gdzie: / 1) ... 2) ...' pattern becomes real point children."""
    root = build([
        line(97, "Art. 117. 7. Kwota odliczenia stanowi iloczyn:"),
        line(71, "2) współczynnika kwalifikowanego dochodu ustalonego według wzoru:"),
        line(97, "gdzie:"),
        line(97, "1) kwalifikowany dochód jednostki oznacza dochód ustalony zgodnie z przepisami;"),
        line(97, "2) jurysdykcyjny kwalifikowany dochód netto oznacza dochód netto danej jurysdykcji."),
    ])
    pkt2 = find(root, "art. 117 ust. 7 pkt 2")
    assert [c.unit_type for c in pkt2.children] == ["point", "point"]
    assert [c.number for c in pkt2.children] == ["1", "2"]
    assert pkt2.intro_text.endswith("gdzie:")
    assert pkt2.children[0].text == (
        "kwalifikowany dochód jednostki oznacza dochód ustalony zgodnie z przepisami;"
    )
    assert pkt2.children[0].citation == "art. 117 ust. 7 pkt 2 pkt 1"
    assert pkt2.children[1].citation == "art. 117 ust. 7 pkt 2 pkt 2"


def test_gdzie_scope_does_not_leak_to_a_sibling_point():
    """Without its own 'gdzie:' cue, a point's embedded numbering still swallows,
    exactly as before - the bypass is scoped to the point that carried the cue."""
    root = build([
        line(97, "Art. 117. 7. Kwota odliczenia stanowi iloczyn:"),
        line(71, "2) współczynnika ustalonego według wzoru:"),
        line(97, "gdzie:"),
        line(97, "1) pierwszy składnik wzoru;"),
        line(97, "2) drugi składnik wzoru."),
        line(71, "3) czynnika korygującego, w tym:"),
        line(97, "1) czynnik pierwszy;"),
    ])
    pkt2 = find(root, "art. 117 ust. 7 pkt 2")
    assert [c.number for c in pkt2.children] == ["1", "2"]

    pkt3 = find(root, "art. 117 ust. 7 pkt 3")
    assert pkt3.children == []
    assert "1) czynnik pierwszy;" in pkt3.text


def test_quoted_insertion_keeps_its_own_line_breaks():
    """A nowelizacja's "„…”" quote is not decomposed, but keeps its line breaks."""
    root = build([
        line(97, "Art. 140. W ustawie wprowadza się następujące zmiany:"),
        line(71, "4) dodaje się rozdział w brzmieniu:"),
        line(97, "„Art. 14t. § 1. Dyrektor wydaje opinię."),
        line(97, "§ 2. Przepis stosuje się odpowiednio.”."),
    ])
    pkt4 = find(root, "art. 140 pkt 4")
    assert pkt4.children == []
    assert pkt4.text == (
        "dodaje się rozdział w brzmieniu: „Art. 14t. § 1. Dyrektor wydaje opinię.\n"
        "§ 2. Przepis stosuje się odpowiednio.”."
    )


def test_an_ordinary_same_line_quote_still_reflows():
    """A quote balanced on one line is not a multi-line insertion; it still wraps."""
    root = build([
        line(97, "Art. 2. 1. Ilekroć w ustawie jest mowa o zainteresowanym,"),
        line(71, "1) rozumie się przez to podmiot zwany dalej „Stroną”,"),
        line(97, "chyba że przepis stanowi inaczej."),
    ])
    pkt1 = find(root, "art. 2 ust. 1 pkt 1")
    assert pkt1.text == (
        "rozumie się przez to podmiot zwany dalej „Stroną”, "
        "chyba że przepis stanowi inaczej."
    )


def test_repealed_units_keep_their_marker():
    root = build([
        line(97, "Art. 6. 1. (uchylony)"),
        line(97, "2. Przepis stosuje się odpowiednio."),
        line(97, "Art. 7. (uchylony)"),
    ])
    assert find(root, "art. 6 ust. 1").text == "(uchylony)"
    assert find(root, "art. 7").text == "(uchylony)"


# ----------------------------------------- a unit wrapped in "[ ]" or "< >"
#
# Kancelaria Sejmu wraps a provision losing force in "[ ]" and one taking
# effect later in "< >" - the whole provision, marker included, so the
# bracket sits in front of "b)", not in front of its wording.


def test_a_letter_marker_preceded_by_a_losing_force_bracket_opens_its_own_unit():
    """"[b)" must still open lit. b, not fall into lit. a as running text."""
    root = build([
        line(71, "2) wydatki związane z:"),
        line(97, "a) pobytem dziecka w żłobku,"),
        line(97, "[b) dofinansowaniem pracownikowi wydatków związanych z objęciem dziecka."),
    ])
    lit_a = find(root, "pkt 2 lit. a")
    lit_b = find(root, "pkt 2 lit. b")
    assert lit_b is not None
    assert lit_b.text == (
        "[dofinansowaniem pracownikowi wydatków związanych z objęciem dziecka."
    )
    assert "dofinansowaniem" not in lit_a.text


def test_a_letter_marker_preceded_by_a_not_yet_in_force_bracket_opens_its_own_unit():
    root = build([
        line(71, "2) wydatki związane z:"),
        line(97, "a) pobytem dziecka w żłobku,"),
        line(97, "<b) dofinansowaniem pracownikowi w nowym brzmieniu."),
    ])
    lit_b = find(root, "pkt 2 lit. b")
    assert lit_b is not None
    assert lit_b.text == "<dofinansowaniem pracownikowi w nowym brzmieniu."


def test_an_ustep_marker_preceded_by_a_bracket_still_opens_an_ustep():
    root = build([
        line(97, "1. Pierwszy ustęp."),
        line(97, "[2. Wprowadza się zmiany w ustawie."),
    ])
    ust2 = find(root, "ust. 2")
    assert ust2 is not None
    assert ust2.text == "[Wprowadza się zmiany w ustawie."


def test_a_bracket_with_no_marker_after_it_is_read_as_ordinary_continuation():
    """A continuation line still inside an earlier "[...]" span carries no
    marker of its own - it must not be misread as opening one."""
    root = build([
        line(97, "1. Pierwsze zdanie [w nawiasie, ale nie oznaczenie."),
        line(71, "[dalszy ciąg zdania o czymś innym."),
    ])
    ust1 = find(root, "ust. 1")
    assert ust1.text == (
        "Pierwsze zdanie [w nawiasie, ale nie oznaczenie. "
        "[dalszy ciąg zdania o czymś innym."
    )


def test_a_second_bracketed_printing_of_the_same_letter_is_its_new_wording_not_a_loss():
    """The real shape of the bug: a tekst ujednolicony prints lit. b twice,
    its old wording losing force in "[ ]" and its new one not yet in force in
    "< >".  They used to be told apart only by the numbering guard turning the
    second down and flagging it as swallowed; they are one provision with two
    wordings (N1, K6.3), so the second opens a sibling of the same number and
    neither wording leaks into lit. a or into the other.
    """
    builder = TreeBuilder(LADDER)
    spec = [
        (71, "2) wydatki związane z:"),
        (97, "a) pobytem dziecka w żłobku,"),
        (97, "[b) starym brzmieniem dotyczącym dofinansowania,"),
        (97, "<b) nowym brzmieniem dotyczącym dofinansowania."),
    ]
    for index, (x0, text) in enumerate(spec):
        builder.feed(line(x0, text), index)
    root = builder.finish()
    for i, child in enumerate(root.children, start=1):
        child.ordinal = i
        child.finalise()

    lit_a = find(root, "pkt 2 lit. a")
    both = [u for u in root.walk() if u.citation == "pkt 2 lit. b"]
    assert [u.bracket for u in both] == ["traci_moc", "wejdzie_w_zycie"]
    assert both[0].text.startswith("[starym") and both[1].text.startswith("<nowym")
    assert "nowym brzmieniem" not in lit_a.text
    assert [a for a in builder.assignments if a.role == "swallowed"] == []


def test_a_forced_marker_on_a_bracketed_line_does_not_duplicate_the_bracket():
    """`_forced_markers` re-reads how much of the raw line the printed marker
    occupies.  Before the fix `match_marker` could not see past the bracket,
    so that length came back 0 and "[b)" itself started the forced unit's
    text instead of being consumed.
    """
    builder = TreeBuilder(LADDER)
    fix = SimpleNamespace(value="lit. b")
    markers = builder._forced_markers(
        fix, "[b) dofinansowaniem pracownikowi wydatków związanych.")
    assert len(markers) == 1
    marker = markers[0]
    assert (marker.unit_type, marker.number, marker.prefix) == ("letter", "b", "[")
    assert marker.length == len("[b) ")


def test_hyphenation_across_lines_is_not_joined_blindly():
    root = build([
        line(97, "Art. 8. Zasady techniczno-"),
        line(71, "organizacyjne określa minister."),
    ])
    assert find(root, "art. 8").text == "Zasady techniczno-organizacyjne określa minister."


def test_text_before_the_first_unit_becomes_a_preamble():
    root = build([
        line(236, "USTAWA", centered=True),
        line(212, "z dnia 2 kwietnia 1997 r.", centered=True),
        line(97, "W trosce o byt i przyszłość naszej Ojczyzny,"),
        line(71, "ustanawiamy Konstytucję Rzeczypospolitej Polskiej."),
        line(97, "Art. 1. Rzeczpospolita Polska jest dobrem wspólnym."),
    ])
    assert root.children[0].unit_type == "preamble"
    assert root.children[0].text.startswith("W trosce o byt")
    assert find(root, "art. 1") is not None


def test_footnote_references_are_recorded_on_the_unit():
    root = build([
        line(97, "Art. 1. Ustawa wdraża dyrektywy.", refs=(1, 2)),
    ])
    assert find(root, "art. 1").footnote_refs == [1, 2]


def test_ordinals_and_document_order():
    root = build([
        line(97, "Art. 1. 1. Pierwszy."),
        line(97, "2. Drugi."),
        line(97, "3. Trzeci."),
    ])
    assert [c.ordinal for c in find(root, "art. 1").children] == [1, 2, 3]
    assert [u.citation for u in root.walk() if u.unit_type == "section"] == [
        "art. 1 ust. 1", "art. 1 ust. 2", "art. 1 ust. 3",
    ]


def test_chained_markers_nest_inside_each_other():
    """"Art. 12. 1. 1) ..." opens three units, each inside the previous one."""
    root = build([
        line(97, "Art. 12. 1. 1) otrzymane pieniądze;"),
        line(71, "2) wartość otrzymanych rzeczy;"),
    ])
    pkt1 = find(root, "art. 12 ust. 1 pkt 1")
    assert pkt1 is not None and pkt1.text == "otrzymane pieniądze;"
    assert [c.number for c in find(root, "art. 12 ust. 1").children] == ["1", "2"]


def test_letter_chained_after_a_point_belongs_to_that_point():
    root = build([
        line(97, "Art. 13. 1. Nie stosuje się do:"),
        line(71, "1) a) budynków mieszkalnych,"),
        line(97, "b) lokali użytkowych;"),
        line(71, "2) gruntów rolnych."),
    ])
    pkt1 = find(root, "art. 13 ust. 1 pkt 1")
    assert [c.number for c in pkt1.children] == ["a", "b"]
    # The litera must not have landed on the ustęp instead of the punkt.
    assert [c.unit_type for c in find(root, "art. 13 ust. 1").children] == ["point", "point"]


def test_long_heading_title_is_recognised_by_its_weight():
    """A title that fills the measure is not visibly centred, but it is bold."""
    lines = [
        line(246, "DZIAŁ X", centered=True),
        line(88, "Rejestracja. Deklaracje i informacje podsumowujące. Zapłata podatku"),
        line(244, "Rozdział 1", centered=True),
        line(240, "Rejestracja", centered=True),
        line(97, "Art. 96. 1. Podmioty są obowiązane złożyć zgłoszenie rejestracyjne."),
    ]
    lines[1].bold = True
    lines[3].bold = True
    root = build(lines)
    division = root.children[0]
    assert division.unit_type == "division" and division.number == "X"
    assert division.heading == "Rejestracja. Deklaracje i informacje podsumowujące. Zapłata podatku"
    chapter = division.children[0]
    assert (chapter.number, chapter.heading) == ("1", "Rejestracja")
    assert find(root, "art. 96") is not None


def test_article_range_is_one_unit():
    """Repealed articles are printed as a range: "Art. 139–145. (pominięte)"."""
    root = build([
        line(97, "Art. 139–145. (pominięte)"),
        line(97, "Art. 146. Ustawa wchodzi w życie."),
    ])
    rng = root.children[0]
    assert rng.unit_type == "article"
    assert rng.number == "139–145"
    assert rng.text == "(pominięte)"
    assert find(root, "art. 146") is not None


# ------------------------------------------------- a printed range of punkty
#
# Points repealed together are printed the same way, but a punkt keeps its
# number when it is repealed, so the numbering stays dense and the ones between
# the ends are provisions a reader may still cite.  They are opened rather than
# collapsed.  These lines are art. 17 ust. 1 of the CIT act as it is typeset:
# the range sits on exactly the column its neighbouring markers sit on.

#: The act prints the run in full in its current consolidated text - "4g) 4h)
#: 4i) 4j) 4k) 4l) 4ł) 4m) 4n) 4o) 4p)" - which is what these ranges mean.
CIT_RANGES = [
    (97, "1. Wolne od podatku są:"),
    (71, "4g) dochody związków jednostek samorządu terytorialnego,"),
    (71, "4h)–4j) (uchylone),"),
    (71, "4k) dochody banku prowadzącego kasę mieszkaniową,"),
    # The same range with only the closing bracket printed, which is just as
    # common and which no marker pattern used to match at all.
    (71, "4l–4o) (uchylone),"),
    (71, "4p) dochody Narodowego Funduszu Zdrowia,"),
]


def test_a_printed_range_opens_one_punkt_per_number():
    root = build([line(x0, text) for x0, text in CIT_RANGES])
    numbers = [u.number for u in root.walk() if u.unit_type == "point"]
    assert numbers == ["4g", "4h", "4i", "4j", "4k",
                       "4l", "4ł", "4m", "4n", "4o", "4p"]
    # The note the act prints once for the whole run is the text of every one
    # of them; leaving the middle ones empty would be a provision with no words.
    assert [u.text for u in root.walk() if u.number in ("4h", "4i", "4j")] == \
        ["(uchylone),"] * 3


def test_a_punkt_printed_as_repealed_is_recorded_as_repealed():
    """The PDF carries no status, so the act's own word is the only source."""
    root = build([line(x0, text) for x0, text in CIT_RANGES])
    gone = [u.number for u in root.walk() if u.status == "repealed"]
    assert gone == ["4h", "4i", "4j", "4l", "4ł", "4m", "4n", "4o"]
    assert find(root, "ust. 1 pkt 4g").status == "in_force"


def test_the_punkt_after_a_range_still_opens():
    """`ł` is U+0142, so a naive comparison sorts it after `z` and closes the
    enumeration on the spot - 4m, 4n and 4o would be dropped in silence."""
    root = build([line(x0, text) for x0, text in CIT_RANGES])
    assert find(root, "ust. 1 pkt 4p") is not None
    assert find(root, "ust. 1 pkt 4p").text == "dochody Narodowego Funduszu Zdrowia,"


def test_a_range_nobody_can_enumerate_stays_one_unit():
    """The article treatment, as the safe reading of last resort."""
    root = build([
        line(97, "1. Wolne od podatku są:"),
        line(71, "4z–5b) (uchylone),"),
        line(71, "6) dochody spółek,"),
    ])
    numbers = [u.number for u in root.walk() if u.unit_type == "point"]
    assert numbers == ["4z–5b", "6"]


def test_a_range_line_is_recorded_as_opening_every_punkt():
    """One line, several provisions - the provenance has to say so, or a
    reviewer cannot see where 4i and 4j came from."""
    builder = TreeBuilder(LADDER)
    for index, (x0, text) in enumerate(CIT_RANGES):
        builder.feed(line(x0, text), index)
    builder.finish()

    opened = {a.line_index: [u.number for u in a.opened] for a in builder.assignments}
    assert opened[2] == ["4h", "4i", "4j"]
    assert opened[4] == ["4l", "4ł", "4m", "4n", "4o"]
    assert [a.role for a in builder.assignments if a.role == "reattached"] == []


def test_a_dash_opening_a_punkt_is_not_a_range():
    """Nothing here is a range, and reading one would eat the enumeration."""
    root = build([
        line(97, "1. Sąd wymierza karę:"),
        line(71, "3) – 5 lat pozbawienia wolności,"),
        line(71, "4) 2–3 lata ograniczenia wolności."),
    ])
    numbers = [u.number for u in root.walk() if u.unit_type == "point"]
    assert numbers == ["3", "4"]
    assert find(root, "ust. 1 pkt 3").text == "– 5 lat pozbawienia wolności,"


# ----------------------------------------------------- text set at the wrong column
#
# These consolidated texts are typeset by hand, so a continuation line sometimes
# loses its indent and comes back flush left - on exactly the column an ustęp's
# own text runs in, which is where a *część wspólna* would sit.  Art. 6 ust. 9 of
# the PCC act is the real case: "zakładowego;" is one word of pkt 1 set at the
# marker column, and reading it as a common part both truncates pkt 1 and prints
# the word after pkt 6.


#: pkt 1's last line at x0=71 instead of 97, exactly as the PCC PDF sets it.
SLIPPED = [
    (97, "9. Od podstawy opodatkowania odlicza się:"),
    (71, "1) kwotę wynagrodzenia pobraną przez notariusza za sporządzenie aktu"),
    (97, "notarialnego, jeżeli powoduje ona podwyższenie kapitału"),
    (71, "zakładowego;"),
    (71, "2) opłatę sądową związaną z wpisem spółki."),
    (71, "3) (uchylony)"),
]


def test_a_continuation_that_lost_its_indent_stays_with_its_punkt():
    """What follows settles it: an enumeration going on had not been closed."""
    root = build([line(x0, text) for x0, text in SLIPPED])
    assert find(root, "ust. 9 pkt 1").text.endswith("podwyższenie kapitału zakładowego;")
    assert find(root, "ust. 9").outro_text is None


def test_taking_a_line_back_is_recorded_for_review():
    """The repair is a reading of a typesetting slip, so it is never silent."""
    builder = TreeBuilder(LADDER)
    for index, (x0, text) in enumerate(SLIPPED):
        builder.feed(line(x0, text), index)
    root = builder.finish()
    for i, child in enumerate(root.children, start=1):
        child.ordinal = i
        child.finalise()

    repaired = [a for a in builder.assignments if a.role == "reattached"]
    assert [a.line_index for a in repaired] == [3]
    assert repaired[0].unit.citation == "ust. 9 pkt 1"
    # The reviewer needs both readings: where the repair landed the line, and
    # where its indentation said it belonged before the repair.
    assert repaired[0].reattached_from.citation == "ust. 9"


#: art. 11a ust. 1 pkt 4 of the CIT act, whose literas were inserted into twice:
#: `ca` and `cb` went in after `c`, and `d` is the one the act printed first.
#: Read with a length-first order the whole of `d)` sinks into `lit. cb`.
INSERTED_LITERAS = [
    (71, "4) podmiotach powiązanych - oznacza to:"),
    (97, "a) podmioty, z których jeden podmiot wywiera znaczący wpływ, lub"),
    (97, "c) spółkę niebędącą osobą prawną i jej wspólnika, lub"),
    (97, "ca) spółkę, o której mowa w art. 1 ust. 3 pkt 1, i jej komplementariusza, lub"),
    (97, "cb) spółkę, o której mowa w art. 1 ust. 3 pkt 1a, i jej wspólnika, lub"),
    (97, "d) podatnika i jego zagraniczny zakład, a w przypadku podatkowej grupy"),
    (120, "kapitałowej – spółkę kapitałową wchodzącą w jej skład;"),
    (71, "5) powiązaniach - oznacza to relacje, o których mowa w pkt 4;"),
]


def test_a_litera_still_opens_after_one_inserted_before_it():
    """`lit. d` follows `lit. cb`: the suffix is an insertion, not a 28th letter."""
    root = build([line(x0, text) for x0, text in INSERTED_LITERAS])
    pkt = find(root, "pkt 4")
    assert [c.number for c in pkt.children] == ["a", "c", "ca", "cb", "d"]
    assert find(root, "pkt 4 lit. cb").text.endswith("i jej wspólnika, lub")
    assert find(root, "pkt 4 lit. d").text.startswith("podatnika i jego zagraniczny")
    assert pkt.outro_text is None


def test_a_marker_the_numbering_turned_down_is_reported_as_a_loss():
    """Not as a parser repair: the provision it announced was never created.

    The other two guards turn markers down by the dozen in any act and are
    right to; this one is rare, and what it rejects may well be a provision.
    The line here goes on to be taken back by `_resolve_pending` as well, which
    is exactly the shape the CIT bug had - and `swallowed` has to outlive that
    repair, or the loss goes on being reported as a tidy-up.
    """
    builder = TreeBuilder(LADDER)
    spec = [
        (71, "1) dochody z gospodarki leśnej:"),
        (97, "b) z uprawy zbóż,"),
        (97, "a) z hodowli prowadzonej w gospodarstwie, które"),
        (120, "spełnia warunki określone w odrębnych przepisach;"),
    ]
    for index, (x0, text) in enumerate(spec):
        builder.feed(line(x0, text), index)
    root = builder.finish()
    for i, child in enumerate(root.children, start=1):
        child.ordinal = i
        child.finalise()

    lost = [a for a in builder.assignments if a.role == "swallowed"]
    assert [a.line_index for a in lost] == [2]
    # Reported against the unit the text ended up in, which is where a reader
    # of the database would find the provision that went missing.
    assert lost[0].unit.citation == "pkt 1 lit. b"
    assert [a.role for a in builder.assignments if a.role == "reattached"] == []


def test_a_line_that_opens_no_marker_at_all_is_not_a_loss():
    """The guard has to have fired; a wrapped citation never reaches it."""
    builder = TreeBuilder(LADDER)
    spec = [
        (71, "1) w przypadkach, o których mowa w art. 12 ust. 1 pkt 2, stosuje"),
        (71, "się przepisy ustawy;"),
    ]
    for index, (x0, text) in enumerate(spec):
        builder.feed(line(x0, text), index)
    builder.finish()

    assert [a.role for a in builder.assignments if a.role == "swallowed"] == []


def test_a_real_common_part_is_still_a_common_part():
    """Nothing follows to reopen the enumeration, so the text closes it."""
    builder = TreeBuilder(LADDER)
    spec = [
        (97, "2. Zwalnia się od podatku:"),
        (71, "1) dochody z gospodarki leśnej;"),
        (71, "2) dochody rolnicze:"),
        (97, "a) z uprawy zbóż,"),
        (97, "b) z hodowli;"),
        (71, "– w zakresie określonym w odrębnych przepisach."),
        (97, "3. Przepisu ust. 2 nie stosuje się."),
    ]
    for index, (x0, text) in enumerate(spec):
        builder.feed(line(x0, text), index)
    root = builder.finish()
    for i, child in enumerate(root.children, start=1):
        child.ordinal = i
        child.finalise()

    assert find(root, "ust. 2").outro_text == "– w zakresie określonym w odrębnych przepisach."
    assert [a.role for a in builder.assignments if a.role == "reattached"] == []


def test_a_polish_letter_opens_an_article_of_its_own():
    """`art. 16ł` of the CIT act, which used to land inside `art. 16l`.

    Its number is spelled with a letter the marker classes did not have, so the
    header read as running text and the provision was fed to the article above
    it.  Its own ustępy then ran 1, 2, 3 against an article already holding
    four, and the monotonic-numbering guard threw them away one after another -
    which is how the loss came to light at all.
    """
    root = build([
        line(97, "Art. 16l. 1. Odpisów amortyzacyjnych od taboru transportu morskiego"),
        line(71, "dokonuje się od wartości początkowej statku."),
        line(97, "2. Podatnicy dokonują odpisów według zasad określonych w ust. 1."),
        line(97, "Art. 16ł. 1. Od środków trwałych oraz wartości niematerialnych"),
        line(71, "i prawnych oddanych do używania odpisów dokonuje korzystający."),
        line(97, "2. Podatnicy ustalają wartość początkową na dzień przejęcia."),
    ])
    articles = [u for u in root.children if u.unit_type == "article"]
    assert [u.citation for u in articles] == ["art. 16l", "art. 16ł"]
    assert [c.citation for c in articles[1].children] == [
        "art. 16ł ust. 1", "art. 16ł ust. 2",
    ]
    # The two articles are distinct provisions and need distinct URLs.
    assert [u.path for u in articles] == ["art_16l", "art_16ł"]


def test_articles_numbered_afresh_under_a_second_chapter_keep_distinct_paths():
    """A basic unit's path restarts at the article, whichever chapter it is
    in, and uniqueness used to be checked among siblings only - so `art. 1`
    under two chapters, or `§ 1` in two annexes, shared one address and one
    identity.  The first keeps the bare path; the rest are suffixed, as the
    duplicated annexes already were."""
    from polish_law_toolkit.parsing.model import Unit

    def article(number):
        return Unit("article", number, number, text="Treść.")

    root = Unit("act")
    root.children = [
        Unit("chapter", "1", "1", heading="Pierwszy", children=[article("1"), article("2")]),
        Unit("chapter", "2", "2", heading="Drugi", children=[article("1")]),
        Unit("annex", "1", "1", children=[Unit("paragraph", "1", "1", text="A.")]),
        Unit("annex", "2", "2", children=[Unit("paragraph", "1", "1", text="B.")]),
    ]
    top_level: set[str] = set()
    basic: set[str] = set()
    for i, child in enumerate(root.children, start=1):
        child.ordinal = i
        child.finalise(taken=top_level, basic_taken=basic)

    paths = [u.path for u in root.walk() if u.path]
    assert len(paths) == len(set(paths)), paths
    assert [u.path for u in root.children[0].children] == ["art_1", "art_2"]
    assert [u.path for u in root.children[1].children] == ["art_1~2"]
    assert [a.children[0].path for a in root.children[2:]] == ["par_1", "par_1~2"]
    # The citation is the act's own and does not change: two provisions can
    # be cited alike, they just cannot be *addressed* alike.
    assert root.children[1].children[0].citation == "art. 1"


# --------------------------------------------- headings the audit found misread


def test_a_chapter_printed_behind_a_bracket_opens_a_chapter():
    """`<Rozdział 1ca` - a chapter of the VAT act not yet in force - used to
    read as text of art. 145k ust. 2, and art. 145ka was filed under the
    chapter before.  The bracket stays on the chapter's title."""
    root = build([
        line(244, "Rozdział 1c", centered=True),
        line(200, "Przepisy karne", centered=True),
        line(97, "Art. 145k. 2. Karze określonej w ust. 1 podlega także ten."),
        line(244, "<Rozdział 1ca", centered=True),
        line(150, "Przepisy epizodyczne dotyczące systemu kaucyjnego", centered=True),
        line(97, "Art. 145ka. 1. Wprowadzający produkty składa deklarację.>"),
    ])
    chapters = [c for c in root.children if c.unit_type == "chapter"]
    assert [c.number for c in chapters] == ["1c", "1ca"]
    assert chapters[1].heading == "<Przepisy epizodyczne dotyczące systemu kaucyjnego"
    assert [c.label for c in chapters[1].children] == ["Art. 145ka"]
    assert "Rozdział" not in (find(root, "art. 145k ust. 2").text or "")


def test_a_title_starting_with_a_heading_word_is_the_title_of_the_heading_above():
    """The KKS sets `DZIAŁ I` over `Część ogólna`; the KPC `Rozdział 9` over
    `Dział spadku`.  Both titles were read as headings with no number - a
    część at the top of the tree holding every chapter of the część ogólna,
    and a dział inside rozdział 9 - and the real headings were left
    without a title."""
    root = build([
        line(250, "TYTUŁ I", centered=True),
        line(150, "PRZESTĘPSTWA SKARBOWE I WYKROCZENIA SKARBOWE", centered=True),
        line(250, "DZIAŁ I", centered=True),
        line(250, "Część ogólna", centered=True),
        line(244, "Rozdział 9", centered=True),
        line(244, "Dział spadku", centered=True),
        line(97, "Art. 680. We wniosku o dział spadku należy powołać postanowienie."),
    ])
    title = root.children[0]
    assert [c.unit_type for c in root.children] == ["title"]
    division = title.children[0]
    assert (division.unit_type, division.number, division.heading) == ("division", "I", "Część ogólna")
    chapter = division.children[0]
    assert (chapter.number, chapter.heading) == ("9", "Dział spadku")
    assert [c.label for c in chapter.children] == ["Art. 680"]


def test_a_numberless_part_heading_still_opens_when_nothing_awaits_a_title():
    """`CZĘŚĆ OGÓLNA` at the head of the Kodeks karny is a heading of its own:
    the reading above applies only under a heading still waiting for its
    title."""
    root = build([
        line(250, "CZĘŚĆ OGÓLNA", centered=True),
        line(244, "Rozdział I", centered=True),
        line(200, "Zasady odpowiedzialności karnej", centered=True),
        line(97, "Art. 1. § 1. Odpowiedzialności karnej podlega ten tylko."),
    ])
    assert [(c.unit_type, c.number) for c in root.children] == [("part", "OGÓLNA")]


def test_a_named_part_under_a_book_awaiting_its_title_is_that_title():
    """The Kodeks cywilny sets `KSIĘGA PIERWSZA` over `CZĘŚĆ OGÓLNA`.  Read as
    a część of its own - ranked above a księga - it left księga pierwsza
    without a title and took księgi II-IV in under it: art. 415 was filed
    under `cz_OGÓLNA/ks_TRZECIA`."""
    root = build([
        line(250, "KSIĘGA PIERWSZA", centered=True),
        line(250, "CZĘŚĆ OGÓLNA", centered=True),
        line(97, "Art. 1. Kodeks niniejszy reguluje stosunki cywilnoprawne."),
        line(250, "KSIĘGA TRZECIA", centered=True),
        line(250, "ZOBOWIĄZANIA", centered=True),
        line(97, "Art. 415. Kto z winy swej wyrządził drugiemu szkodę."),
    ])
    heads = [(c.unit_type, c.number, c.heading) for c in root.children]
    assert heads == [("book", "PIERWSZA", "CZĘŚĆ OGÓLNA"), ("book", "TRZECIA", "ZOBOWIĄZANIA")]
    assert [c.label for c in root.children[1].children] == ["Art. 415"]


def test_named_parts_with_no_book_above_them_are_parts():
    """Without a księga waiting for its title the reading above does not
    apply: `CZĘŚĆ OGÓLNA` and `CZĘŚĆ SZCZEGÓLNA` of the Kodeks karny stay the
    two parts at the top of the tree."""
    root = build([
        line(250, "CZĘŚĆ OGÓLNA", centered=True),
        line(244, "Rozdział I", centered=True),
        line(200, "Zasady odpowiedzialności karnej", centered=True),
        line(97, "Art. 1. § 1. Odpowiedzialności karnej podlega ten tylko."),
        line(250, "CZĘŚĆ SZCZEGÓLNA", centered=True),
        line(244, "Rozdział XVI", centered=True),
        line(200, "Przestępstwa przeciwko pokojowi", centered=True),
        line(97, "Art. 117. § 1. Kto wszczyna lub prowadzi wojnę napastniczą."),
    ])
    assert [(c.unit_type, c.number) for c in root.children] == [
        ("part", "OGÓLNA"), ("part", "SZCZEGÓLNA")]


def test_a_chapter_number_with_two_suffix_letters_is_its_number():
    """`Rozdział 1aa` of the excise act was stored as a chapter with no
    number and the title "1aa"; `DZIAŁ IVFA` of the KPC the same way."""
    root = build([
        line(244, "Rozdział 1aa", centered=True),
        line(200, "Szczególne przypadki", centered=True),
        line(97, "Art. 1. Ustawa reguluje akcyzę."),
        line(244, "DZIAŁ IVFA", centered=True),
        line(200, "Postępowanie w sprawach z zakresu sztucznej inteligencji", centered=True),
        line(97, "Art. 2. Przepis stosuje się."),
    ])
    heads = [(c.unit_type, c.number, c.heading) for c in root.children]
    assert heads[0] == ("chapter", "1aa", "Szczególne przypadki")
    assert heads[1][:2] == ("division", "IVFA")


def test_the_signature_under_the_act_is_not_the_last_articles_text():
    """The O rendition of the GloBE act prints `Prezydent Rzeczypospolitej
    Polskiej: A. Duda` right after art. 164, and it was read as the last words
    of it.  A sentence *about* the President is still the act's own."""
    root = build([
        line(97, "Art. 163. Prezydent Rzeczypospolitej Polskiej: powołuje członków Rady."),
        line(97, "Art. 164. Ustawa wchodzi w życie z dniem 1 stycznia 2025 r."),
        line(360, "Prezydent Rzeczypospolitej Polskiej: A. Duda"),
    ])
    assert find(root, "art. 164").text == "Ustawa wchodzi w życie z dniem 1 stycznia 2025 r."
    assert "Prezydent" in find(root, "art. 163").text


def test_a_preamble_has_the_page_its_lines_stand_on():
    """K8.2: the preamble of DU/2016/1947 had no page, so nothing could open the
    file at it."""
    from conftest import line as pdf_line

    first = pdf_line(71.0, "Uznając doniosłość konstytucyjną stosunków prawnych podatkowych oraz")
    second = pdf_line(71.0, "znaczenie ich prawidłowego uregulowania w ustawie, Sejm uchwala co następuje:")
    first.page = second.page = 1
    root = build([first, second, pdf_line(97.0, "Art. 1. 1. Ustawa reguluje.")], LADDER)
    preamble = next(u for u in root.children if u.unit_type == "preamble")
    assert (preamble.page_from, preamble.page_to) == (1, 1)


def test_a_repeated_address_is_not_the_address_of_a_superscript_and_old_addresses_still_resolve(tmp_path):
    """K14.4 / D-4: `art_1~2` is the second `Art. 1`, `art_1-2` is art. 1²."""
    from helpers.acts import store
    from polish_law_toolkit.db import Database

    with Database(tmp_path / "acts.sqlite3") as db:
        act_id, text_id, _ = store(db)
        db.conn.execute("UPDATE units SET path = 'zal_1~2' WHERE text_id = %s AND path = 'art_1'", (text_id,))
        assert db.get_unit_by_path(text_id, "zal_1~2") is not None      # the new address
        assert db.get_unit_by_path(text_id, "zal_1-2") is not None      # the old one, as an alias
        assert db.get_unit_by_path(text_id, "zal_9-2") is None


# ------------------------------------------------- a dash opening a line (K22)
#
# A line that opens with "– " is one of three things: the first tiret of an
# enumeration, the część wspólna closing one, or a dash inside a sentence that
# happens to fall at the start of a line.  The two readings below settle the
# last two from what stands around the line rather than from its column, which
# these texts set by hand and which therefore says nothing.


def _fed(spec):
    """A builder run over `(x0, text)` pairs, each handed the line after it."""
    builder = TreeBuilder(LADDER)
    for index, (x0, text) in enumerate(spec):
        following = line(*spec[index + 1]) if index + 1 < len(spec) else None
        builder.feed(line(x0, text), index, following)
    root = builder.finish()
    for i, child in enumerate(root.children, start=1):
        child.ordinal = i
        child.finalise()
    return root, builder


def test_a_common_part_whose_dash_hangs_keeps_its_own_continuation_line():
    """CIT art. 15 ust. 1k: the dash sits at the ustęp's column and the rest of
    the same sentence is indented under it, as it is under every item.  That
    indentation is a wrapped line's, not an item's, so it proves nothing about
    the enumeration - only a next *marker* of that enumeration could."""
    root, builder = _fed([
        (97, "Art. 15. 1. Koszt uzyskania przychodów ustala się w wysokości:"),
        (71, "1) wartości początkowej przedmiotu wkładu;"),
        (71, "2) przyjętej wartości składników, określonej zgodnie z art. 12 ust. 4 pkt 25 lit. b"),
        (71, "– w części niezaliczonej w jakiejkolwiek formie do kosztów uzyskania"),
        (97, "przychodów."),
        (97, "2. W przypadku gdy udziały zostały objęte w zamian za wkład."),
    ])

    assert find(root, "art. 15 ust. 1").outro_text == (
        "– w części niezaliczonej w jakiejkolwiek formie do kosztów uzyskania przychodów.")
    assert find(root, "art. 15 ust. 1 pkt 2").text == (
        "przyjętej wartości składników, określonej zgodnie z art. 12 ust. 4 pkt 25 lit. b")
    assert [a.role for a in builder.assignments if a.role == "reattached"] == []


def test_a_common_part_with_a_formula_and_its_legend_stays_with_the_punkt_it_closes():
    """CIT art. 24ca ust. 3 pkt 4: "– …" opens a common part that runs for
    twenty lines - the formula centred, then a legend whose symbols hang."""
    root, builder = _fed([
        (97, "Art. 24. 3. Podatnik odlicza koszty:"),
        (71, "4) poniesione na rzecz podmiotów, w tym:"),
        (97, "a) powiązanych,"),
        (97, "c) mających miejsce zamieszkania za granicą"),
        (120, "o podobnym charakterze"),
        (97, "– poniesionych bezpośrednio lub pośrednio na rzecz podmiotów powiązanych,"),
        (97, "w części, w jakiej koszty te przekraczają kwotę obliczoną według wzoru:"),
        (190, "[(P – Po) – (K – Am – O)] × 5 %"),
        (97, "w którym poszczególne symbole oznaczają:"),
        (97, "P – zsumowaną wartość przychodów ze wszystkich źródeł"),
        (136, "przychodów, z których dochody podlegają opodatkowaniu,"),
        (97, "O – zaliczone do kosztów odsetki, bez pomniejszeń."),
        (97, "3a. Podatnik może wybrać uproszczony sposób."),
    ])

    punkt = find(root, "art. 24 ust. 3 pkt 4")
    assert punkt.outro_text.startswith("– poniesionych bezpośrednio")
    assert "× 5 %" in punkt.outro_text and punkt.outro_text.endswith("bez pomniejszeń.")
    assert find(root, "art. 24 ust. 3 pkt 4 lit. c").text == (
        "mających miejsce zamieszkania za granicą o podobnym charakterze")
    assert [a.role for a in builder.assignments if a.role == "reattached"] == []


def test_a_dash_line_that_ends_its_own_sentence_does_not_take_what_follows_with_it():
    """The continuation the rule waits for is the rest of an unfinished line.
    A line that already ends in a full stop has none, so what is set under it
    is read as it always was."""
    root, builder = _fed([
        (97, "Art. 5. 1. Zwalnia się od podatku:"),
        (71, "1) dochody rolnicze;"),
        (71, "2) dochody leśne;"),
        (71, "– w zakresie określonym w odrębnych przepisach."),
        (97, "Przepisu nie stosuje się do spółek"),
        (97, "2. Kolejny ustęp."),
    ])

    assert [a.line_index for a in builder.assignments if a.role == "reattached"] == [3]
    assert find(root, "art. 5 ust. 1 pkt 2").text.startswith("dochody leśne; – w zakresie")


def test_a_dash_line_inside_a_quotation_is_read_as_it_always_was():
    """What an act quotes is another act's wording, whose own column conventions
    this one's do not describe: DU 2000/1104 quotes art. 22a-22o of the CIT, and
    waiting for a marker through those pages swallowed 218 further lines."""
    _root, builder = _fed([
        (97, "Art. 1. 1. W art. 5 dodaje się ust. 2 w brzmieniu:"),
        (97, "„2. Zwalnia się od podatku:"),
        (71, "1) dochody rolnicze;"),
        (71, "2) dochody leśne,"),
        (71, "– z zastrzeżeniem odrębnych"),
        (97, "przepisów, w tym"),
        (97, "3. Przepis ust. 2 stosuje się odpowiednio.”."),
    ])

    assert [a.line_index for a in builder.assignments if a.role == "reattached"] == [4]


# A dash set in the middle of a sentence and falling at the start of a line is
# not an item: nothing before it announced a list.  What gives a real tiret
# away is that its own continuation hangs under it.


def test_a_dash_in_the_middle_of_a_sentence_does_not_open_a_tiret():
    """CIT art. 9 ust. 1f: "…w więcej niż jednym miejscu – naczelnikowi…"."""
    root, builder = _fed([
        (97, "Art. 9. 1. W przypadku prowadzenia działalności w więcej niż jednym miejscu"),
        (71, "działalności, a w przypadku prowadzenia jej w więcej niż jednym miejscu"),
        (71, "– naczelnikowi urzędu skarbowego właściwemu według miejsca siedziby. W"),
        (71, "przypadku gdy nie jest możliwe ustalenie właściwości naczelnika urzędu"),
        (97, "2. Przepis ust. 1 stosuje się odpowiednio."),
    ])

    assert not any(u.unit_type == "tiret" for u in root.walk())
    assert "miejscu – naczelnikowi urzędu skarbowego właściwemu według miejsca siedziby. W przypadku" in (
        find(root, "art. 9 ust. 1").text)
    dash = builder.assignments[2]
    assert dash.role == "text"
    assert "myślnik w środku zdania" in dash.refused_because


def test_the_title_of_an_act_wrapped_onto_a_dash_line_does_not_open_a_tiret():
    """CIT art. 15 ust. 1q pkt 1: "…ustawy z dnia 12 lipca 2024 r." and then
    "– Prawo komunikacji elektronicznej" on the next line."""
    root, _ = _fed([
        (97, "Art. 15. 1. Nie stanowią kosztów uzyskania przychodów:"),
        (71, "1) kwota dopłaty, o której mowa w art. 369 ust. 1 ustawy z dnia 12 lipca 2024 r."),
        (97, "– Prawo komunikacji elektronicznej (Dz. U. poz. 1221, z 2025 r. poz. 637 i"),
        (97, "820 oraz z 2026 r. poz. 252);"),
        (71, "2) inne wydatki."),
    ])

    assert not any(u.unit_type == "tiret" for u in root.walk())
    assert find(root, "art. 15 ust. 1 pkt 1").text.endswith("poz. 252);")
    assert find(root, "art. 15 ust. 1 pkt 2").text == "inne wydatki."


def test_a_one_line_dash_before_the_next_provision_is_not_a_tiret():
    """"– Prawo pocztowe." closes a sentence and the next line opens a provision
    set deeper - which looks like a hanging indent but is a marker."""
    root, _ = _fed([
        (97, "Art. 3. 1. Wniosek przekazuje się operatorowi w rozumieniu ustawy z dnia 23 listopada 2012 r."),
        (71, "– Prawo pocztowe."),
        (97, "2. Minister określi sposób doręczania."),
    ])

    assert not any(u.unit_type == "tiret" for u in root.walk())
    assert find(root, "art. 3 ust. 1").text.endswith("2012 r. – Prawo pocztowe.")


def test_a_tiret_whose_continuation_hangs_under_it_opens_without_a_colon():
    """CIT art. 12 ust. 4 pkt 15 lit. c: the list is introduced by a phrase that
    has no colon, and the dashes are items all the same."""
    root, _ = _fed([
        (97, "Art. 12. 4. Do przychodów nie zalicza się:"),
        (71, "15) przychodów z tytułu:"),
        (97, "c) zbycia przez bank wierzytelności"),
        (120, "funduszy inwestycyjnych tworzącemu fundusz wierzytelności"),
        (120, "– wierzytelności z tytułu kredytów (pożyczek) – do wysokości"),
        (140, "niespłaconej części udzielonych kredytów (pożyczek),"),
        (120, "– praw do strumienia pieniądza w części niewymagalnej"),
        (140, "wierzytelności z tytułu kredytów objętych umową,"),
        (97, "d) inne przychody."),
    ])

    litera = find(root, "art. 12 ust. 4 pkt 15 lit. c")
    assert [c.unit_type for c in litera.children] == ["tiret", "tiret"]
    assert find(root, "art. 12 ust. 4 pkt 15 lit. c tiret 2").text.startswith("praw do strumienia")


def test_a_first_tiret_after_a_colon_still_opens_even_with_nothing_hanging():
    root, _ = _fed([
        (97, "Art. 4. 1. Zwalnia się od podatku dochody:"),
        (71, "– rolnicze;"),
        (71, "– leśne."),
    ])

    assert [c.unit_type for c in find(root, "art. 4 ust. 1").children] == ["tiret", "tiret"]


def test_the_next_ustep_opens_even_when_a_scan_indents_it_deeper_than_the_first_step():
    """The 1990 scan of the gmina act wraps at x=42 and indents a paragraph's
    first line to 61, so `Art. 1. 1.` and the `2.` under it stand at the same
    step.  A number deeper than the first step was refused as an ustęp, and
    `2.` stayed inside the text of `1.`, where no instruction could find it."""
    root = build([
        line(61, "Art. 1. 1. Mieszkańcy gminy tworzą wspólnotę samorządową"),
        line(42, "z mocy prawa."),
        line(61, "2. Ilekroć w ustawie jest mowa o gminie, należy przez to"),
        line(42, "rozumieć wspólnotę."),
    ], ladder=[42.0, 50.0, 61.0, 72.0, 87.0])
    art = find(root, "art. 1")
    assert [c.citation for c in art.children] == ["art. 1 ust. 1", "art. 1 ust. 2"]
    assert "Ilekroć" not in find(root, "art. 1 ust. 1").text


def test_the_first_point_of_a_list_under_an_article_with_no_ustepy_opens_as_its_child():
    """`Art. 2. Użyte w ustawie określenia oznaczają:` / `1) …` in a scan whose
    points stand one step in: the list stayed inside the sentence."""
    root = build([
        line(57, "Art. 2. Użyte w ustawie określenia oznaczają:"),
        line(84, "1) obszar celny Wspólnoty – obszar celny;"),
        line(84, "2) usługa – usługę wymienioną w klasyfikacjach."),
    ], ladder=[57.0, 84.0, 99.0, 149.0, 170.0])
    assert [c.citation for c in find(root, "art. 2").children] == [
        "art. 2 pkt 1", "art. 2 pkt 2"]


def test_the_first_point_of_a_list_under_a_paragraph_opens_as_its_child():
    """`§ 1. Przepisy ustawy stosuje się do:` / `1) podatków …` in the scan of
    the Ordynacja: 300 points of the act as promulgated stayed inside the text
    of their paragraphs."""
    root = build([
        line(57, "Art. 2. § 1. Przepisy ustawy stosuje się do:"),
        line(84, "1) podatków, opłat oraz innych należności;"),
        line(84, "2) świadczeń pieniężnych."),
        line(57, "§ 2. Jeżeli odrębne przepisy nie stanowią inaczej."),
    ], ladder=[57.0, 84.0, 99.0, 149.0, 170.0])
    assert [c.citation for c in find(root, "art. 2 § 1").children] == [
        "art. 2 § 1 pkt 1", "art. 2 § 1 pkt 2"]


def _formula_line(x0, text):
    """A line the reader collapsed from a formula (`pdf.blocks`)."""
    from dataclasses import replace

    return replace(line(x0, text), block="equation_fraction",
                   block_parts=("Z=", "K", "S", "x E"))


LEGEND_LINES = [
    line(71, "w którym poszczególne symbole oznaczają:"),
    line(71, "Z – kwotę zwracanej częściowo akcyzy (w złotych),"),
    line(71, "K – udział kosztów wykorzystanej energii elektrycznej w wartości"),
    line(97, "produkcji sprzedanej, wyrażony w procentach (%),"),
    line(97, "za który składany jest wniosek,"),
    line(71, "S – stawka akcyzy na energię elektryczną."),
]


def test_the_symbols_of_a_formula_legend_are_kept_as_entries_beside_the_unchanged_text():
    """art. 30a ust. 3 of the excise act: "w którym poszczególne symbole oznaczają:" and then
    "Z – ...", "K – ..." with the explanation hanging at a column of its own.  The text stays
    the running paragraph it always was (everything but the formula view reads it); the
    entries are kept in `blocks`, where only what typesets the formula looks."""
    root = build([
        line(97, "Art. 30a. 3. Kwotę zwrotu oblicza się według następującego wzoru:"),
        _formula_line(97, "Z= (K) / (S) x E"),
        *LEGEND_LINES,
    ])
    unit = find(root, "art. 30a ust. 3")
    assert "\n" not in unit.text
    entries = [
        "Z – kwotę zwracanej częściowo akcyzy (w złotych),",
        "K – udział kosztów wykorzystanej energii elektrycznej w wartości produkcji "
        "sprzedanej, wyrażony w procentach (%), za który składany jest wniosek,",
        "S – stawka akcyzy na energię elektryczną.",
    ]
    assert unit.text.endswith("oznaczają: " + " ".join(entries))
    legend = [b for b in unit.blocks if b["kind"] == "legend"]
    assert legend == [{"kind": "legend", "parts": entries, "text": " ".join(entries)}]


def test_a_cue_that_does_not_follow_a_formula_opens_no_legend():
    """"gdzie:"/"w którym ...:" are ordinary prose until a formula stands right before them."""
    root = build([
        line(97, "Art. 30a. 3. Kwotę zwrotu oblicza się według następującego wzoru."),
        *LEGEND_LINES,
    ])
    unit = find(root, "art. 30a ust. 3")
    assert [b for b in unit.blocks if b["kind"] == "legend"] == []
    assert "\n" not in unit.text


def test_lines_with_a_dash_that_no_legend_introduced_stay_running_text():
    root = build([
        line(97, "Art. 5. 1. Podatek – zwany dalej akcyzą – jest pobierany"),
        line(71, "A – to nie jest objaśnienie symbolu, bo nic go nie zapowiedziało."),
    ])
    unit = find(root, "art. 5 ust. 1")
    assert "\n" not in unit.text and unit.blocks == []
