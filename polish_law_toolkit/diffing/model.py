"""A difference, a source line, and the tables that say what each kind means.

`Difference` is what every finding in this package arrives as - a text
mismatch and a structural finding alike - so that one review page, one
approval flow and one link into the source PDF serve all of them.  Its
`fingerprint` is keyed on the two texts and the label rather than on row ids,
which is what lets an approval outlive a re-import.

Nothing here imports anything else in the package, so everything else may
import it.
"""

from __future__ import annotations

from polish_law_toolkit.db._row import Row

import hashlib
from dataclasses import dataclass
from typing import Any


#: `orphans` checks separately.
EXPLAINED_ROLES = {"title_block", "blank", "annex_header", "running_head", "front_matter",
                   "skipped", "signature"}

#: What each label means, for the report and the review page.
KIND_LABELS = {
    "hyphenation": "przeniesienie wyrazu do następnego wiersza",
    "superscript": "indeks górny zapisany inaczej",
    "footnote_ref": "numer przypisu przy słowie",
    "whitespace": "inne odstępy między wyrazami",
    "punctuation": "inna interpunkcja",
    "case": "inna wielkość liter",
    "marker": "numer przepisu poza treścią",
    "unexplained": "różnica bez wyjaśnienia",
    # Structural findings.  These do not compare two strings; they report that
    # the shape of what was stored cannot be right, whatever the words say.
    "reattached": "wiersz przypięty do innego przepisu, niż wskazuje wcięcie",
    "reading_order": "wiersze przepisu w innej kolejności niż w PDF-ie",
    "unit_ending": "przepis kończy się w pół zdania",
    "split_tail": "dalszy ciąg zdania oderwany od przepisu",
    "swallowed_marker": "numer przepisu wzięty za zwykły tekst",
    "numbering_gap": "brakuje numeru w numeracji",
    "section_sequence": "ustępy artykułu nie idą po kolei",
    "sibling_order": "numery przepisów tego samego poziomu nie rosną",
    "atypical": "tabela, wzór lub inna nietypowa treść",
    "foreign_text": "obcy fragment wewnątrz przepisu",
    "edge_text": "pominięty wiersz przy krawędzi strony, który może być treścią",
    "blank_page": "strona PDF-u bez tekstu (sam obraz)",
    # Found by reading the PDF a second time with a different library - see
    # `verify.independent`.  Not structural: each sets a stretch of the PDF
    # against a stretch of the stored text.
    "pdf_only": "w PDF-ie jest, w programie brakuje",
    "program_only": "w programie jest, w PDF-ie nie ma",
    "heading_count": "inna liczba nagłówków niż w PDF-ie",
    # The same findings, labelled with what they most likely are.  Every one
    # is still shown; see `EXPLAINED_BY_DEFAULT` for the three a reviewer
    # finds already ticked.
    "in_notes": "tekst zapisany w przypisie lub nocie",
    "at_page_edge": "nagłówek lub stopka strony (nie treść ustawy)",
    "parser_decision": "skutek zmiany, którą program zrobił sam",
    "furniture_in_text": "nagłówek lub data wydruku strony w treści przepisu",
    "table_order": "liczby tabeli w innej kolejności",
    "moved_on_page": "ten sam tekst w innym miejscu strony",
    "reading_variant": "drobna różnica jednego znaku lub słowa",
    "scan_page": "strona jest skanem, odczyty się rozeszły",
    "encoding_error": "błędnie odczytane litery",
    "edge_in_sentence": "pominięty wiersz stoi w środku zdania",
    "outside_reader": "tekst, którego program w ogóle nie odczytał",
    # Decisions the reader and the parser take on their own, each put in
    # front of a person rather than applied in silence - see
    # `PARSER_CORRECTIONS`.
    "kept_at_edge": "wiersz przy krawędzi strony zostawiony w tekście",
    "note_split": "nota na marginesie oddzielona od wiersza",
    "table_not_fraction": "zapis uznany za tabelę, nie za wzór z ułamkiem",
    "masthead_page": "strona z nagłówkiem dziennika przypisana do innej pozycji",
    "outside_position": "strona innej pozycji dziennika odłożona na bok",
    "signature": "podpis pod ustawą pominięty w treści",
    "heading_bracket": "nagłówek stoi za znakiem „<” lub „[” zmiany",
    "repeated_header": "nagłówek artykułu powtórzony",
    "unaccounted_line": "wiersz PDF-u, którego program nigdzie nie zapisał",
    "heading_as_title": "nagłówek bez numeru odczytany jako tytuł",
    "range_expanded": "zakres numerów rozpisany na osobne przepisy",
    "word_field_error": "komunikat błędu Worda odcięty od wiersza",
    "chapter_opening": "rozdział zaczyna się od punktu zamiast artykułu",
    "font_remapped": "litery podmienione według mapy czcionki",
    "atypical_listed": "tabela lub wzór zapisane tak, jak wydrukowane (do wglądu)",
    "footnote_gap": "brakuje numeru w numeracji przypisów",
    "footnote_split": "przypis rozdzielony na strony, które nie sąsiadują",
    "footnote_far": "przypis wydrukowany daleko od odsyłacza",
    "footnote_no_ref": "przypis bez odsyłacza w treści",
    "footnote_title": "przypis do tytułu ustawy",
    "margin_unplaced": "wiersz noty marginesowej bez noty",
    "margin_mismatch": "zapisana nota inna niż jej wiersze w PDF-ie",
    "article_missing": "w PDF-ie jest nagłówek artykułu, w programie brak artykułu",
    "repeated_designation": "dwa przepisy o tym samym numerze",
    "foreign_quoted": "obcy fragment w cytacie z innej ustawy",
    "kept_column_numbers": "numery kolumn tabeli zostawione w tekście",
    "absorbed_markers": "przepis wchłonął wiersze z własnymi numerami",
    "heading_part_title": "„Część ogólna / szczególna” odczytana jako tytuł działu",
    "repeated_annex": "drugi komplet załączników o tych samych numerach",
    "article_no_header": "artykuł w programie bez nagłówka w PDF-ie",
    "article_quoted": "nagłówek artykułu w cytacie, nie artykuł tej ustawy",
    # What the structural checks look at and the program can explain itself;
    # see `STRUCTURE_EXPLAINED`.
    "reference_end": "koniec odesłania do Dziennika Ustaw, nie numer przepisu",
    "footnote_marks": "same numery przypisów w wierszu, nie numer przepisu",
    "gap_in_print": "brak numeru także w samym PDF-ie",
    "reattached_sentence": "dalszy ciąg zdania dopięty do przepisu",
    "reattached_hyphen": "druga połowa wyrazu z myślnikiem dopięta do przepisu",
    "ending_in_annex": "załącznik: tabela lub wzór bez kropki na końcu",
    "ending_before_repealed": "przepis bez kropki przed samymi uchylonymi",
}

#: Every correction the program makes to what the page seems to say - a line
#: moved to another provision, a repeated line kept, a note cut off a line, a
#: heading read one way rather than the other.  Each is a *reading*, taken by
#: a rule that has been wrong before, so none may pass unseen: all of them go
#: to the `reattached` check ("Poprawki parsera"), each with the PDF line it
#: was made on, and stay open until somebody confirms them.  A person who
#: disagrees undoes one in the correction editor (a skipped line, a line
#: role), which the next reading then honours.
PARSER_CORRECTIONS = frozenset({
    "reattached", "kept_at_edge", "note_split", "table_not_fraction",
    "masthead_page", "outside_position", "signature", "heading_bracket",
    "heading_as_title", "range_expanded", "word_field_error", "repeated_header",
})

#: What `verify.independent` reports and the program itself can account for:
#: text of the PDF that is stored after all - among the footnotes and margin
#: notes, where the words run in another order than the second reading's; at
#: a page's edge, set aside as a running head (which `edge_text` puts before a
#: person whenever it does not look like one); or where the parser made a
#: correction of its own that is already under "Poprawki parsera".  Each is
#: approved the moment it is stored, and shown ticked, so the review opens on
#: what needs a person; unticking one records a `diff_rejections` row, and it
#: stays open from then on - see `Database.replace_diffs`.
INDEPENDENT_EXPLAINED = frozenset({"in_notes", "at_page_edge", "parser_decision"})

#: Lines that open like a provision and are not one, and the program can say
#: why: the tail of a reference to the Dziennik Ustaw wrapped onto a new line
#: ("poz. 1646);" → a line starting `1646);`), and a line of nothing but
#: footnote marks ("6) 7)").  Shown ticked in a group of their own, never
#: dropped: a rule that explains lines away is one a person must be able to
#: look at (Z3).
STRUCTURE_EXPLAINED = frozenset({"reference_end", "footnote_marks", "gap_in_print", "foreign_quoted",
                                 "kept_column_numbers", "heading_part_title",
                                 "ending_in_annex", "ending_before_repealed",
                                 "reattached_sentence", "reattached_hyphen"})

#: Letters the program put right with the map of a file's font (K15.2, D-10).  A
#: parser correction like the others, but one the program can explain in a
#: sentence and a person should still be able to check - so it stands in a group
#: of its own, shown ticked.
FONT_EXPLAINED = frozenset({"font_remapped"})

#: Tables and formulas the importer wrote down, listed for a look (K21.4, Z8).
LISTED = frozenset({"atypical_listed"})

#: Footnote and margin-note defects (K7.2, K7.4), and the one footnote the program
#: can explain: a note to the title of the act, which is not a provision.
NOTE_DEFECTS = frozenset({"footnote_gap", "footnote_split", "footnote_far", "footnote_no_ref",
                          "margin_unplaced", "margin_mismatch"})
NOTE_EXPLAINED = frozenset({"footnote_title"})

#: Article defects by class (K9.6); the quoted header is the explained one.
ARTICLE_DEFECTS = frozenset({"article_missing", "article_no_header"})
ARTICLE_EXPLAINED = frozenset({"article_quoted"})

#: A repeated designation is a finding; the second set of annexes is the known case (K14.3).
REPEAT_DEFECTS = frozenset({"repeated_designation"})
REPEAT_EXPLAINED = frozenset({"repeated_annex"})

EXPLAINED_BY_DEFAULT = INDEPENDENT_EXPLAINED | STRUCTURE_EXPLAINED | FONT_EXPLAINED | LISTED | NOTE_EXPLAINED | ARTICLE_EXPLAINED | REPEAT_EXPLAINED

#: Labels for what the second reading cannot account for but can describe -
#: the reviewer's first guess, not an explanation.  They wait for a verdict
#: like any other finding.
INDEPENDENT_LABELLED = frozenset({"furniture_in_text", "table_order", "moved_on_page",
                                  "reading_variant", "scan_page", "encoding_error",
                                  "edge_in_sentence", "outside_reader"})

#: The kinds `verify.independent` reports.
INDEPENDENT_KINDS = (frozenset({"pdf_only", "program_only", "heading_count"})
                     | INDEPENDENT_EXPLAINED | INDEPENDENT_LABELLED)

#: Every kind of difference, in groups of a like character, in the order the
#: review page lists them: `(id, heading, kinds)`.  A reviewer going through
#: sixty findings wants the twenty of one sort together - all the lines kept
#: at a page's edge, then all the notes cut off a line - so a wrong one stands
#: out against its neighbours rather than hiding among unrelated findings.
DIFF_GROUPS: tuple[tuple[str, str, frozenset[str]], ...] = (
    ("granice", "Zmiany programu — granice tekstu na stronie",
     frozenset({"kept_at_edge", "masthead_page", "outside_position", "signature"})),
    ("noty", "Zmiany programu — noty marginesowe", frozenset({"note_split"})),
    ("naglowki", "Zmiany programu — nagłówki",
     frozenset({"heading_bracket", "heading_as_title", "repeated_header"})),
    ("przypisanie", "Zmiany programu — przypisanie wierszy do przepisów",
     frozenset({"reattached"})),
    ("zakresy", "Zmiany programu — wyliczenia i zakresy", frozenset({"range_expanded"})),
    ("artefakty", "Zmiany programu — artefakty źródła", frozenset({"word_field_error"})),
    ("tabele", "Zmiany programu — tabele i wzory", frozenset({"table_not_fraction"})),
    ("odczyt", "Niezależny odczyt PDF", INDEPENDENT_KINDS - INDEPENDENT_EXPLAINED),
    ("odczyt-wyjasnione", "Niezależny odczyt PDF — wyjaśnione przez program",
     INDEPENDENT_EXPLAINED),
    ("kodowanie", "Zmiany programu — litery podmienione według mapy czcionki (wyjaśnione)",
     FONT_EXPLAINED),
    ("do-wgladu", "Tabele i wzory zapisane w tekście — do wglądu", LISTED),
    ("artykuly", "Artykuły — nagłówki i przepisy", ARTICLE_DEFECTS),
    ("artykuly-wyjasnione", "Artykuły — nagłówki w cytatach (wyjaśnione)", ARTICLE_EXPLAINED),
    ("powtorzenia", "Powtórzone oznaczenia przepisów", REPEAT_DEFECTS),
    ("powtorzenia-wyjasnione", "Powtórzone oznaczenia — dwa komplety załączników (wyjaśnione)", REPEAT_EXPLAINED),
    ("rozliczenie", "Rozliczenie wierszy — wiersze bez zapisu", frozenset({"unaccounted_line"})),
    ("przypisy", "Przypisy i noty marginesowe", NOTE_DEFECTS),
    ("przypisy-wyjasnione", "Przypisy — wyjaśnione przez program", NOTE_EXPLAINED),
    ("obce", "Obce albo zgubione fragmenty",
     frozenset({"foreign_text", "edge_text", "atypical", "blank_page"})),
    ("numeracja", "Numeracja przepisów",
     frozenset({"swallowed_marker", "absorbed_markers", "numbering_gap", "section_sequence",
                "sibling_order"})),
    ("struktura", "Struktura",
     frozenset({"reading_order", "unit_ending", "split_tail", "chapter_opening"})),
    ("struktura-wyjasnione", "Struktura i numeracja — wyjaśnione przez program",
     STRUCTURE_EXPLAINED),
    ("niewyjasnione", "Różnice niewyjaśnione", frozenset({"unexplained"})),
    ("sklad", "Różnice składu, wyjaśnione przez program",
     frozenset({"hyphenation", "superscript", "footnote_ref", "whitespace",
                "punctuation", "case", "marker"})),
)


#: The review groups every one of whose findings the program explained itself
#: (Z3, Z8).  They stand on a tab of their own, "Wyjaśnione", apart from what
#: needs a person, so the two are never mixed in one count.
EXPLAINED_GROUPS = frozenset({"odczyt-wyjasnione", "struktura-wyjasnione", "sklad", "kodowanie", "do-wgladu", "przypisy-wyjasnione", "artykuly-wyjasnione", "powtorzenia-wyjasnione"})

#: Why the program counts a kind as explained, in the words a lawyer would use
#: (Z8).  Shown beside every explained kind; a person who disagrees unticks it.
WHY = {
    "hyphenation": "Wyraz był przeniesiony na początek następnego wiersza i program go połączył. "
                   "Litery się zgadzają; zmienił się tylko podział wiersza.",
    "superscript": "Indeks górny (np. art. 4¹) jest w pliku zapisany raz jako „[1]”, raz jako mała cyfra. "
                   "To ten sam znak.",
    "footnote_ref": "Odsyłacz do przypisu stoi w pliku przy słowie, a program zapisuje go osobno "
                    "przy przepisie. Treść przepisu jest ta sama.",
    "whitespace": "Różni się tylko odstęp między wyrazami.",
    "punctuation": "Różni się tylko przecinek, kropka, średnik, dwukropek albo rodzaj kreski.",
    "case": "Nagłówek jest w pliku drukowany wielkimi literami, a program zapisuje go z wielką literą "
            "na początku. To ta sama treść.",
    "marker": "Oznaczenie przepisu (np. „2)”) program zapisuje w osobnych polach, a nie w treści. "
              "Treść jest ta sama.",
    "in_notes": "Te słowa nie zniknęły: stoją w przypisie lub w nocie marginesowej tego aktu.",
    "at_page_edge": "To nagłówek albo stopka strony. Nie należy do ustawy.",
    "parser_decision": "To skutek decyzji, którą program podjął sam i pokazał w „Zmianach wprowadzonych przez program”.",
    "heading_part_title": "„Część ogólna” i „Część szczególna” stoją pod nagłówkiem działu jako jego tytuł. "
                          "Program czyta je tak, jak są wydrukowane.",
    "kept_column_numbers": "To numery kolumn tabeli powtórzone na górze każdej strony. Należą do tabeli, "
                           "więc zostają w tekście; to nie jest nagłówek ani stopka strony.",
    "foreign_quoted": "To cytowane brzmienie cudzego przepisu, a nie wstawka: fragment, który z zewnątrz "
                      "wygląda na obcy, stoi w cudzysłowie i jest częścią cytatu.",
    "repeated_annex": "Ustawa drukuje dwa komplety załączników: obowiązujące i przyszłe, więc numer załącznika "
                      "się powtarza. To nie jest błąd odczytu.",
    "article_quoted": "Ten nagłówek stoi w cytacie: ustawa cytuje nowe brzmienie artykułu "
                      "innej ustawy. To nie jest artykuł tej ustawy, więc program go nie otwiera.",
    "footnote_title": "Ten przypis dotyczy tytułu ustawy, a tytuł nie jest przepisem, więc w treści nie ma "
                      "odsyłacza do niego. To nie jest błąd odczytu.",
    "atypical_listed": "To tabela, wzór albo załącznik, który program zapisał tak, jak jest wydrukowany "
                       "(tabela dosłownie, wzór zwinięty do jednego wiersza). Lista służy do wglądu: "
                       "obejrzyj stronę PDF, jeśli chcesz sprawdzić, czy zapis się zgadza.",
    "font_remapped": "Czcionka tego pliku zapisuje polskie litery pod kodami innych znaków (np. „ł” jako "
                     "„∏”), więc program podmienił je według mapy czcionki. Wyrazy czyta się poprawnie, ale "
                     "sprawdź w PDF-ie jedną stronę, żeby się upewnić.",
    "reference_end": "To końcówka odesłania do Dziennika Ustaw przeniesiona do nowego wiersza. "
                     "To nie jest oznaczenie nowego przepisu.",
    "footnote_marks": "To same odsyłacze do przypisów w osobnym wierszu. To nie jest oznaczenie przepisu.",
    "reattached_sentence": "Poprzedni wiersz tego przepisu nie kończył zdania, a ten zaczyna się od małej "
                           "litery. To dalszy ciąg tego samego zdania, choć wcięcie wskazywało inny przepis.",
    "reattached_hyphen": "Poprzedni wiersz kończy się dywizem, a ten zaczyna się od powtórzonego dywizu. "
                         "To druga połowa tego samego wyrazu złożonego, wydrukowana przy lewym marginesie; "
                         "program dopiął ją do przepisu, w którym wyraz się zaczął.",
    "ending_in_annex": "To załącznik: tabela, wzór albo formularz. Takie treści nie kończą się zdaniem "
                       "z kropką, więc brak kropki nie znaczy, że tekst się urwał.",
    "ending_before_repealed": "Po tym przepisie są już tylko przepisy uchylone. Kropkę zabrała późniejsza "
                              "zmiana ustawy razem z przepisem, który po nim następował.",
    "gap_in_print": "Tego przepisu nie ma w samym PDF-ie — Kancelaria pominęła go w druku, więc w bazie "
                    "też go nie ma. To nie jest błąd odczytu.",
}


#: Which way a finding points, so the page can say it in the reader's words and
#: mark the right place on each side (the plan in `plany/roznice-z-pdf`).
#:
#: "pdf_has": the PDF holds it and the program left it out - the passage to
#: look at is on the PDF side, and the program side only has a place where it
#: is missing.  "program_has": the opposite - the program stored something the
#: PDF does not print at that spot.  "changed": both hold the passage, worded
#: or ordered differently.  Everything else is about how the text was put
#: together - numbering, order, which provision a line went to - and is
#: "layout": the PDF line is the evidence, the provision it went to is the
#: question.
PDF_HAS = frozenset({
    "pdf_only", "outside_reader", "edge_text", "edge_in_sentence", "blank_page",
    "unaccounted_line", "article_missing", "signature", "outside_position",
    "masthead_page", "at_page_edge", "in_notes", "word_field_error",
})
PROGRAM_HAS = frozenset({
    "program_only", "furniture_in_text", "foreign_text", "foreign_quoted",
    "kept_at_edge", "kept_column_numbers", "article_no_header", "encoding_error",
    "font_remapped",
})
CHANGED = frozenset({
    "unexplained", "case", "punctuation", "whitespace", "hyphenation", "superscript",
    "footnote_ref", "marker", "table_order", "moved_on_page", "reading_variant",
    "scan_page", "parser_decision", "atypical_listed",
})


def direction_of(kind: str) -> str:
    """`pdf_has`, `program_has`, `changed` or `layout` - see above."""
    if kind in PDF_HAS:
        return "pdf_has"
    if kind in PROGRAM_HAS:
        return "program_has"
    if kind in CHANGED:
        return "changed"
    return "layout"


#: Kinds for which the neighbouring provisions are the point: what stands
#: before and after a gap, an unfinished sentence or a number out of order.
#: Every other card shows the lines of the file instead - the neighbours of a
#: reworded word say nothing.
NEIGHBOUR_KINDS = frozenset({
    "unit_ending", "split_tail", "numbering_gap", "section_sequence", "sibling_order",
    "swallowed_marker", "absorbed_markers", "reading_order", "reattached",
    "reattached_sentence", "reattached_hyphen", "article_missing", "article_no_header",
    "repeated_designation", "gap_in_print", "chapter_opening", "ending_in_annex",
    "ending_before_repealed", "footnote_gap", "unaccounted_line",
})


def group_of(kind: str) -> tuple[int, str, str]:
    """`(position, id, heading)` of the group a kind belongs to; a kind no
    group names goes last, under "Pozostałe"."""
    for index, (group_id, heading, kinds) in enumerate(DIFF_GROUPS):
        if kind in kinds:
            return index, group_id, heading
    return len(DIFF_GROUPS), "inne", "Pozostałe"


#: What a `kind=` filter on the review page may name besides one kind of
#: difference: "poprawki" - every correction the parser made, the drilldown of
#: the "Poprawki parsera" check - one check covering several kinds, and each
#: group (`grupa:<id>`).  Read by `Database.get_diffs` and `approve_kind`, so
#: a view and its "zatwierdź wszystkie" always cover the same findings.  Not
#: keyed "reattached": that is also one kind, the lines moved, and its own
#: row's button must settle those alone.
CHECK_KINDS: dict[str, frozenset[str]] = {
    "poprawki": PARSER_CORRECTIONS,
    "independent_reading": INDEPENDENT_KINDS,
    # One check, two kinds (K6.2): the lines swallowed one by one and the provisions
    # that absorbed a whole run of them.
    "swallowed_marker": frozenset({"swallowed_marker", "absorbed_markers"}),
    **{f"grupa:{group_id}": kinds for group_id, _heading, kinds in DIFF_GROUPS},
}

#: How the review page names a filter that is not a single kind.
GROUP_LABELS = {
    "poprawki": "zmiany wprowadzone przez program",
    "independent_reading": "niezależny odczyt PDF",
    **{f"grupa:{group_id}": heading for group_id, heading, _kinds in DIFF_GROUPS},
}

#: The kinds that do not compare two wordings.  For these `stored_text` is a
#: sentence *about* the finding, so printing it beside `source_text` as if the
#: two were rival readings says nothing - the review page renders them
#: differently for that reason.  See the comment above `_finding`.
STRUCTURAL = frozenset({
    "reattached", "reading_order", "unit_ending", "split_tail",
    "swallowed_marker", "numbering_gap", "section_sequence", "sibling_order",
    "font_remapped", "unaccounted_line", "repeated_header", "outside_reader", "absorbed_markers", "foreign_quoted", "kept_column_numbers", "heading_part_title", "atypical_listed", "footnote_gap", "footnote_split", "footnote_far",
    "footnote_no_ref", "footnote_title", "article_missing", "article_no_header", "article_quoted", "repeated_designation", "repeated_annex", "margin_unplaced", "margin_mismatch", "atypical", "foreign_text", "edge_text", "blank_page",
    "kept_at_edge", "note_split", "table_not_fraction", "masthead_page",
    "outside_position", "signature", "heading_bracket", "heading_as_title",
    "range_expanded", "word_field_error", "chapter_opening",
    "reference_end", "footnote_marks", "gap_in_print",
    "ending_in_annex", "ending_before_repealed", "reattached_sentence", "reattached_hyphen",
})

#: The labels that mean "a human should look at this".  A repair the parser made
#: is in here for the same reason an unexplained difference is: it is a reading
#: the reviewer has not confirmed yet.
NEEDS_ATTENTION = (STRUCTURAL | INDEPENDENT_KINDS | {"unexplained"}) - EXPLAINED_BY_DEFAULT


@dataclass(slots=True)
class SourceLine:
    """One PDF line, and what the parser did with it."""

    ordinal: int
    page: int
    text: str
    role: str
    unit_id: Any = None
    opened_ids: tuple = ()
    # For a `reattached` line: the unit its indentation first named, before the
    # parser took it back to `unit_id`.  See `interventions`.
    intended_unit_id: Any = None
    # Position on the page in PDF user space, so a link can open the source file
    # scrolled to this line.  Absent for acts imported before this was recorded.
    x0: float | None = None
    y0: float | None = None
    x1: float | None = None
    y1: float | None = None
    # The PDF-side classification of this line (body | annex | footnote |
    # margin | header | footer | front_matter), independent of `role`.
    kind: str | None = None
    # For a `swallowed` line, the parser's reason (K13.1); empty otherwise.
    refused_because: str = ""
    # The rule that set the line aside (K1.3b); empty for a line left in the body.
    set_aside_by: str = ""
    # For a `footnote`/`margin` line: which note it belongs to.  `None` means
    # the assembler could not place it - see `orphans`.
    note_number: int | None = None


@dataclass(slots=True)
class Difference:
    """One place where the stored provision departs from the PDF."""

    unit_id: Any
    page: int
    kind: str
    source_text: str
    stored_text: str
    # The line this difference actually falls in - not the provision's first
    # line, which is the wrong page whenever a provision crosses a page break.
    line_x0: float | None = None
    line_y0: float | None = None
    line_x1: float | None = None
    line_y1: float | None = None
    # For `reattached`: the unit the line's indentation named before the parser
    # took it back to `unit_id`.  Judging a repair needs both readings, not just
    # the one the parser settled on - see `interventions`.
    related_unit_id: Any = None

    @property
    def label(self) -> str:
        return KIND_LABELS.get(self.kind, self.kind)

    @property
    def needs_attention(self) -> bool:
        return self.kind in NEEDS_ATTENTION

    @property
    def fingerprint(self) -> str:
        """Identity of this difference, so an approval can outlive a re-import.

        Keyed on the two texts and the label - not on row ids or positions, which
        change whenever the act is imported again.
        """
        payload = f"{self.kind}\x1f{self.source_text}\x1f{self.stored_text}"
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


def begins_the_new_wording(previous: Any, following: Any) -> bool:
    """Whether this pair is the printed `[old]` / `<new>` of one provision.

    The new wording repeats the number of the old one - or starts again at the
    first of a run of them - so to a check of numbering it would read as a
    repeat or a step backwards.  It is neither: Kancelaria Sejmu prints both.
    """
    if field(following, "bracket") != "wejdzie_w_zycie":
        return False
    if field(previous, "bracket") == "traci_moc":
        return True
    # A second wording waiting to come into force, printed after the first.
    return (field(previous, "bracket") == "wejdzie_w_zycie"
            and (field(previous, "number_raw") or field(previous, "number"))
            == (field(following, "number_raw") or field(following, "number")))


def field(row: Any, key: str) -> Any:
    """A column of a unit row, or `None` where the row has no such column.

    The checks are handed `Row`s by an import and plain dicts by the
    tests, and a `Row` has no `.get` - a missing column raises `IndexError`
    there and `KeyError` on a dict.
    """
    try:
        return row[key]
    except (KeyError, IndexError):
        return None
