"""Foreign words inside a provision, and act text dropped at a page's edge.

Both were found by an audit against an independent reading of the PDFs, and
both happen before anything the other checks compare: the importer's own
lines carry the splice, or never carried the dropped sentence at all.
"""

import pytest

from polish_law_toolkit.diffing import SourceLine, edge_text, foreign_insertions


def provision(text, uid=1, citation="art. 82 ust. 6a"):
    return {"id": uid, "parent_id": None, "unit_type": "section", "number": "6a",
            "citation": citation, "label": "", "heading": None, "intro_text": None,
            "text": text, "outro_text": None, "page_from": 239}


@pytest.mark.parametrize("text", [
    # The excise act, art. 82 ust. 6a and art. 107 ust. 5d, as stored.
    "w terminach określonychust. 6a oraz w przepisach wydanych na podstawie ust. 7",
    "oprocentowanie zwrotu akcyzy przysługuje od dnia dn. 1.10.2026 r. następującego",
    "przepisów ustawy z dnia 1.10.2026 r. (Dz. 29 sierpnia 1997 r. – Ordynacja podatkowa.",
    # The CIT act, art. 15 ust. 1j of the 2014 text.
    "udziałów (akcji) w spółce albo wkładów w spółdzielni Nowe brzmienie w zamian za wkład",
    "Zmiany w ust. 1 i 1a w art. 21 wejdą w życie z dn. 1.01.2019 r. (Dz. U.",
    # A chapter behind "<" read as text of the provision before it (VAT, KPC).
    "podaje w nim dane niezgodne ze stanem rzeczywistym. <Rozdział 1ca Przepisy epizodyczne",
    # A heading lost into a provision of an old two-column issue (Ordynacja).
    "wystawia się decyzję (nakaz płatniczy). Rozdział 14 Prawa i obowiązki następców",
])
def test_a_margin_note_or_a_heading_inside_a_provision_is_found(text):
    findings = foreign_insertions([provision(text)])
    assert [f.kind for f in findings] == ["foreign_text"]


@pytest.mark.parametrize("text", [
    "Ustawa wchodzi w życie z dniem 1 stycznia 2026 r.",
    "do dnia, w którym wejdzie w życie ustawa, o której mowa w ust. 1",
    "przedsiębiorstwa wejdą w skład gospodarstwa rolnego",
    # Quoted by a nowelizacja: another act's chapter, not a splice.
    "po rozdziale 1b dodaje się rozdział 1c w brzmieniu: „Rozdział 1c Rada do spraw",
    "w art. 5 ust. 2 otrzymuje brzmienie: „2. Nowe brzmienie przepisu stosuje się”",
    # An old issue drops the space after a one-letter preposition.
    "o którym mowa wart. 5 ust. 2",
])
def test_ordinary_wording_is_not_foreign(text):
    # A match inside a quotation is listed as explained (K17.5), never as a splice.
    assert [f for f in foreign_insertions([provision(text)]) if f.kind != "foreign_quoted"] == []


def edge(ordinal, page, text, kind="header", unit_id=None):
    return SourceLine(ordinal=ordinal, page=page, text=text, role="running_head",
                      unit_id=unit_id, kind=kind)


def body(ordinal, page, unit_id):
    return SourceLine(ordinal=ordinal, page=page, text="treść", role="text",
                      unit_id=unit_id, kind="body")


def test_a_sentence_dropped_at_the_top_of_a_page_is_reported_with_its_provision():
    """The KKS: `podlega karze grzywny za wykroczenie skarbowe.` opened four
    pages of a 115-page text and was taken for a running head each time."""
    lines = []
    for page in range(1, 116):
        lines.append(edge(len(lines), page, f"©Kancelaria Sejmu s. {page}/115"))
        if page in (51, 66, 67, 75):
            lines.append(edge(len(lines), page,
                              "podlega karze grzywny za wykroczenie skarbowe."))
        lines.append(body(len(lines), page, unit_id=page))
        lines.append(edge(len(lines), page, "2026-07-20", kind="footer"))
    findings = edge_text(lines, page_count=115)
    assert [f.page for f in findings] == [51, 66, 67, 75]
    # The provision it would have closed: the last one open before it.
    assert [f.unit_id for f in findings] == [50, 65, 66, 74]


@pytest.mark.parametrize("text", [
    "©Kancelaria Sejmu s. 3/50", "2026-03-26", "17.06.2021", "00-08-21",
    "Dziennik Ustaw Nr 54 — 3456 —", "—Poz. 535", "12", "1 2 3",
    # The stamp's second half, when the line was split in two: 152 of the 335
    # findings on the live corpus were this one shape.
    "s. 3/50", "s.3 / 50",
])
def test_the_shapes_of_real_page_furniture_are_not_reported(text):
    lines = [edge(0, 1, text), body(1, 1, 1)]
    assert edge_text(lines, page_count=100) == []


def test_a_line_repeated_on_most_pages_is_furniture_whatever_it_says():
    lines = []
    for page in range(1, 11):
        lines.append(edge(len(lines), page, "Tekst ujednolicony – stan prawny"))
        lines.append(body(len(lines), page, unit_id=page))
    assert edge_text(lines, page_count=10) == []


# ------------------------------------------- spliced words found by comparison (K17.1, K17.2)


def provision(text, uid=1):
    return {"id": uid, "citation": f"art. {uid}", "heading": None, "intro_text": None,
            "text": text, "outro_text": None, "page_from": 1, "unit_type": "article"}


NOTE = "Dodany pkt 4a w ust. 3 w art. 12 wejdzie w życie z dn. 1.07.2027 r. (Dz. U. z 2026 r. poz. 1098)."


def test_the_words_of_a_stored_note_found_in_a_provision_are_a_splice_whatever_their_shape():
    from polish_law_toolkit.diffing import foreign_insertions

    spliced = ("Podatnik składa deklarację Dodany pkt 4a w ust. 3 w art. 12 wejdzie "
               "w życie z dn. 1.07.2027 r. w terminie 14 dni.")
    assert foreign_insertions([provision(spliced)], notes=[NOTE])


def test_a_provision_that_merely_shares_a_few_words_with_a_note_is_left_alone():
    from polish_law_toolkit.diffing import foreign_insertions

    assert foreign_insertions([provision("Przepis wejdzie w życie z dniem ogłoszenia.")],
                              notes=[NOTE]) == []


def test_a_word_error_message_standing_anywhere_in_a_provision_is_foreign():
    from polish_law_toolkit.diffing import foreign_insertions

    found = foreign_insertions([provision("Organ ustala Nie znaleziono żadnych pozycji spisu treści. "
                                          "stawkę podatku.")])
    assert [f.kind for f in found] == ["foreign_text"]


def test_a_foreign_looking_fragment_inside_a_quotation_is_shown_as_explained_not_dropped():
    """K17.5: the rule that skips a quoted match must leave a trace a person can open."""
    from polish_law_toolkit.diffing import EXPLAINED_BY_DEFAULT
    quoted = "W ustawie dodaje się: „<Rozdział 1ca Przepisy epizodyczne”."
    found = foreign_insertions([provision(quoted)])
    assert [f.kind for f in found] == ["foreign_quoted"]
    assert "foreign_quoted" in EXPLAINED_BY_DEFAULT


def test_two_splices_in_one_provision_are_two_findings_each_with_its_own_fragment():
    """K17.3: not one finding that hides the second."""
    text = ("w terminach określonychust. 6a oraz w przepisach wydanych na podstawie ust. 7 i dalej "
            "przepisów ustawy z dnia 1.10.2026 r. (Dz. 29 sierpnia 1997 r. – Ordynacja podatkowa.")
    found = foreign_insertions([provision(text)])
    assert len(found) == 2 and {f.kind for f in found} == {"foreign_text"}
    assert found[0].stored_text != found[1].stored_text


def test_words_of_a_running_head_the_importer_set_aside_are_a_splice_in_whatever_shape():
    """K17.1: a head that was cut from its page and still turned up inside a provision."""
    head = SourceLine(ordinal=1, page=5, text="Dziennik Ustaw – 5 – Poz. 86", role="running_head")
    spliced = provision("podatnik składa deklarację Dziennik Ustaw – 9 – Poz. 86 w terminie")
    found = foreign_insertions([spliced], lines=[head])
    assert [f.kind for f in found] == ["foreign_text"]
    assert foreign_insertions([provision("podatnik składa deklarację w terminie")], lines=[head]) == []
