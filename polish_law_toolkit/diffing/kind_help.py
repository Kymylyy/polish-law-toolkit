"""A plain-language description of every kind of difference, for a tooltip.

`KIND_LABELS` names a kind in a few words ("przeniesienie wyrazu"), which a
reader who has not met the program cannot unpack.  Each kind therefore gets two
sentences here: what the difference *is* (`WHAT`) and where it comes from
(`WHY` in `model.py` for the kinds the program explains by itself, `CAUSE`
below for the rest).  `kind_help` joins them; the review page prints the result
in a `title`, so hovering a label answers "what is this and why does it
appear" without a trip to the documentation.
"""
from __future__ import annotations

from .model import KIND_LABELS, WHY

WHAT = {
    "hyphenation": "Wyraz jest w pliku rozdzielony myślnikiem na końcu wiersza (np. „ustawo-” / „dawca”), a w programie stoi w całości.",
    "superscript": "Mała cyfra lub litera podniesiona nad linię (np. 4¹ w „art. 4¹”) jest zapisana w pliku inaczej niż w programie.",
    "footnote_ref": "Przy słowie stoi w pliku mały numer odsyłający do przypisu, a program zapisuje ten numer osobno, poza treścią przepisu.",
    "whitespace": "Tekst w pliku i w programie różni się tylko liczbą lub rodzajem odstępów między wyrazami.",
    "punctuation": "Tekst w pliku i w programie różni się tylko znakiem interpunkcyjnym: przecinkiem, kropką, średnikiem, dwukropkiem albo długością kreski.",
    "case": "Tekst w pliku i w programie różni się tylko wielkością liter, np. nagłówek drukowany wielkimi literami.",
    "marker": "Oznaczenie przepisu (np. „2)” albo „art. 5”) stoi w pliku na początku wiersza, a program trzyma je w osobnym polu, nie w treści.",
    "unexplained": "Tekst w pliku i w programie różni się w sposób, którego żadna reguła programu nie umie opisać.",
    "reattached": "Program przepiął wiersz pliku do innego przepisu, niż wynikałoby z jego położenia i wcięcia.",
    "reading_order": "Wiersze przepisów w programie są ułożone w innej kolejności niż w pliku.",
    "unit_ending": "Przepis kończy się w pół zdania, bez kropki ani innego znaku końca.",
    "split_tail": "Zdanie zostało rozcięte: ostatni element wyliczenia urywa się, a jego dalszy ciąg stoi osobno jako część wspólna przepisu nadrzędnego.",
    "swallowed_marker": "Wiersz zaczyna się jak oznaczenie nowego przepisu (np. „3)”), ale program nie otworzył dla niego przepisu.",
    "numbering_gap": "W numeracji brakuje numeru: po punkcie 2 jest od razu punkt 4, po rozdziale 1 rozdział 3.",
    "section_sequence": "Ustępy artykułu nie biegną po kolei 1, 2, 3 albo nie zaczynają się od 1.",
    "sibling_order": "Numery przepisów tego samego poziomu nie rosną: któryś się powtarza albo jest niższy od poprzedniego.",
    "atypical": "W przepisie stoi tabela, wzór albo inna treść w kształcie, którego program nie umie zapisać jako zwykły tekst.",
    "foreign_text": "W treści przepisu stoi fragment, którego przepis nie mówi: słowa noty marginesowej, nagłówek rozdziału albo komunikat błędu edytora tekstu.",
    "edge_text": "Wiersz przy górnej lub dolnej krawędzi strony program pominął jako nagłówek lub stopkę, ale nie wygląda on jak numer strony ani data druku.",
    "blank_page": "Strona pliku nie ma warstwy tekstowej (to sam obraz), więc program nie odczytał z niej żadnego tekstu.",
    "pdf_only": "Drugie, niezależne czytanie PDF-u znalazło na tej stronie słowa, których nie ma w tekście zapisanym w programie.",
    "program_only": "W tekście zapisanym w programie są słowa, których drugie, niezależne czytanie PDF-u na tej stronie nie znalazło.",
    "heading_count": "Liczba nagłówków (np. artykułów) znaleziona drugim, niezależnym czytaniem PDF-u jest inna niż w programie.",
    "in_notes": "Słowa, które drugie czytanie PDF-u znalazło w przepisie, program zapisał gdzie indziej: w przypisie lub w nocie na marginesie.",
    "at_page_edge": "Słowa, które drugie czytanie PDF-u znalazło w przepisie, to w programie nagłówek lub stopka strony, więc nie są częścią ustawy.",
    "parser_decision": "Różnica jest skutkiem decyzji, którą program podjął sam i pokazał osobno w „Zmianach wprowadzonych przez program”.",
    "furniture_in_text": "W zapisanym przepisie stoi coś, co wygląda na nagłówek dziennika, nagłówek strony lub datę wydruku, a nie na treść ustawy.",
    "table_order": "Te same liczby z tabeli stoją w pliku i w programie, ale w innej kolejności (program i drugie czytanie składają tabelę raz rzędami, raz kolumnami).",
    "moved_on_page": "Ten sam tekst jest i w pliku, i w programie, ale na tej stronie stoi w innym miejscu.",
    "reading_variant": "Różni się jedno lub dwa krótkie słowa albo znaki, a ich odpowiedniki stoją tuż obok — to drobna różnica odczytu.",
    "scan_page": "Strona jest skanem (obrazem), więc dwa odczyty rozpoznały ją po swojemu i się rozeszły.",
    "encoding_error": "W zapisanym tekście stoją litery o błędnych kodach, np. nieczytelne znaki zamiast polskich liter.",
    "edge_in_sentence": "Wiersz uznany za nagłówek lub stopkę strony stoi w środku zdania, więc może być treścią ustawy.",
    "outside_reader": "Słów, które widać w PDF-ie, program nie odczytał z tej strony w ogóle.",
    "kept_at_edge": "Wiersz przy krawędzi strony wyglądał jak nagłówek lub stopka, ale program zostawił go w tekście przepisu.",
    "note_split": "Notę marginesową (krótki dopisek obok przepisu) program odciął od wiersza, w którym stała.",
    "table_not_fraction": "Zapis, który mógłby być wzorem z ułamkiem, program uznał za zwykłą tabelę.",
    "masthead_page": "Stronę z nagłówkiem dziennika program przypisał do jednej z pozycji dziennika.",
    "outside_position": "Strona pliku należy do innej pozycji dziennika niż ta ustawa, więc program odłożył ją na bok.",
    "signature": "Podpis pod ustawą program pominął w treści.",
    "heading_bracket": "Nagłówek stoi za znakiem „<” albo „[” (zapowiedź nowego lub starego brzmienia) i program odczytał go po swojemu.",
    "repeated_header": "Nagłówek artykułu powtarza się bez nawiasu, więc program zostawił powtórzenie.",
    "unaccounted_line": "Wiersz, który program odczytał z pliku, nie trafił nigdzie: ani do przepisu, ani do odłożonych.",
    "heading_as_title": "Nagłówek bez numeru program odczytał jako tytuł działu lub rozdziału.",
    "range_expanded": "Zakres oznaczeń w pliku (np. „4l)–4o)”) program rozpisał na osobne przepisy.",
    "word_field_error": "W pliku stoi komunikat błędu edytora Word (pole, którego nie udało się wyliczyć), a program odciął go od wiersza.",
    "chapter_opening": "Pod rozdziałem lub działem stoją punkty zamiast artykułów, jakby nagłówek artykułu został odczytany jako zwykły tekst.",
    "font_remapped": "Czcionka pliku zapisuje polskie litery pod kodami innych znaków, więc program podmienił je według mapy czcionki.",
    "atypical_listed": "Tabela, wzór lub załącznik, który program zapisał tak, jak jest wydrukowany.",
    "footnote_gap": "W numeracji przypisów brakuje numeru: po przypisie 3 jest od razu 5.",
    "footnote_split": "Wiersze jednego przypisu stoją na stronach, które nie następują po sobie.",
    "footnote_far": "Przypis jest wydrukowany daleko od miejsca, w którym stoi pierwszy odsyłacz do niego.",
    "footnote_no_ref": "Przypis jest zapisany, ale w treści nie ma odsyłacza do niego.",
    "footnote_title": "Przypis dotyczy tytułu ustawy, nie żadnego przepisu.",
    "margin_unplaced": "Wiersz noty marginesowej nie należy do żadnej zapisanej noty.",
    "margin_mismatch": "Zapisana nota marginesowa ma inną treść niż wiersze, z których powstała.",
    "article_missing": "W pliku jest nagłówek artykułu, a w programie nie ma takiego artykułu.",
    "repeated_designation": "Dwa przepisy w jednym miejscu mają to samo oznaczenie.",
    "foreign_quoted": "Fragment, który wygląda na obcy w treści, stoi w cudzysłowie jako cytat z ustawy zmienianej.",
    "kept_column_numbers": "Numery kolumn tabeli (1, 2, 3 …) są powtórzone u góry każdej strony tabeli i program zostawił je w tekście.",
    "absorbed_markers": "Jeden przepis wchłonął cały ciąg wierszy, które w pliku miały własne oznaczenia.",
    "heading_part_title": "Napis „Część ogólna” lub „Część szczególna” stoi pod nagłówkiem działu i program odczytał go jako tytuł działu.",
    "repeated_annex": "Numer załącznika powtarza się, bo ustawa drukuje dwa komplety załączników.",
    "article_no_header": "W programie jest artykuł, którego nagłówka nie ma w pliku.",
    "article_quoted": "Nagłówek artykułu stoi w cytacie — nowe brzmienie artykułu innej ustawy — a nie jest artykułem tej ustawy.",
    "reference_end": "Wiersz zaczyna się jak oznaczenie przepisu (np. „1646);”), ale to końcówka odesłania do Dziennika Ustaw przeniesiona do nowego wiersza.",
    "footnote_marks": "Wiersz składa się z samych odsyłaczy do przypisów (np. „6) 7)”), choć wygląda jak oznaczenie przepisu.",
    "gap_in_print": "W numeracji brakuje numeru, którego nie ma też w samym pliku PDF.",
    "reattached_sentence": "Wiersz pliku zaczyna się od małej litery i jest dalszym ciągiem zdania z poprzedniego wiersza, choć wcięcie wskazywało inny przepis.",
    "reattached_hyphen": "Wiersz zaczyna się od powtórzonego dywizu: to druga połowa wyrazu złożonego z poprzedniego wiersza.",
    "ending_in_annex": "Przepis w załączniku (tabela, wzór, formularz) nie kończy się zdaniem z kropką.",
    "ending_before_repealed": "Przepis nie ma kropki, a po nim stoją już tylko przepisy uchylone.",
}

#: Where the difference comes from, for the kinds `WHY` does not already cover
#: (those are the ones the program explains itself, and `WHY` says so).
CAUSE = {
    "unexplained": "Nie wiadomo, skąd się wzięła: albo program źle odczytał plik, albo plik zawiera coś nietypowego. Wymaga oceny człowieka.",
    "reattached": "Wcięcie lub numeracja w pliku sugerowały inny przepis, a treść wiersza pasuje do poprzedniego. Program uznał, że wcięcie się myli, i to wymaga potwierdzenia, bo taka reguła bywała zawodna.",
    "reading_order": "Zwykle wiersz trafił do złego przepisu albo część wspólna została wciśnięta w środek wyliczenia.",
    "unit_ending": "Najczęściej dalszy ciąg zdania trafił do sąsiedniego przepisu, do stopki lub nagłówka strony i przepis został uciety.",
    "split_tail": "Dalszy ciąg zdania został wzięty za część wspólną, bo stoi na lewym marginesie, choć należy do ostatniego elementu wyliczenia.",
    "swallowed_marker": "Oznaczenie wzięto za część tekstu poprzedniego wiersza (np. za końcówkę odesłania), więc przepis nie powstał.",
    "numbering_gap": "Albo plik naprawdę pomija ten numer, albo program zgubił przepis przy odczycie.",
    "section_sequence": "Zwykle liczebnik porządkowy w zdaniu („do końca 18. miesiąca”) wzięto za oznaczenie ustępu albo ustęp uchylony pominięto w druku.",
    "sibling_order": "Przepis wstawiony zmianą stoi w złym miejscu albo wiersze dwóch przepisów się przeplatają.",
    "atypical": "Program nie wie, jak zapisać taką treść jako tekst, więc prosi o obejrzenie jej w PDF-ie.",
    "foreign_text": "Fragment obcej treści (nota, nagłówek, komunikat) został wciśnięty w przepis przy składaniu wierszy.",
    "edge_text": "Ostatnie zdanie przepisu lub nagłówek rozdziału znalazły się przy krawędzi strony i zostały pominięte jak stopka.",
    "blank_page": "Plik zawiera skan strony bez rozpoznanego tekstu, więc to, co na niej wydrukowano, nie trafiło do programu.",
    "pdf_only": "Pierwszy odczyt pominął te słowa albo zapisał je pod innym przepisem; drugie czytanie PDF-u znajduje je na tej stronie.",
    "program_only": "Pierwszy odczyt dopisał te słowa albo wziął je spoza tej strony; drugie czytanie PDF-u ich tam nie znajduje.",
    "heading_count": "Któryś nagłówek został pominięty albo odczytany jako zwykły tekst, albo przeciwnie — zwykły tekst wzięto za nagłówek.",
    "furniture_in_text": "Nagłówek dziennika lub data wydruku strony została wzięta za treść i weszła do przepisu.",
    "table_order": "Program i drugie czytanie składają komórki tabeli w różnej kolejności (po wierszach albo po kolumnach), więc liczby się zgadzają, a ich układ nie.",
    "moved_on_page": "Program i drugie czytanie składają wiersze strony w różnej kolejności, np. przy kolumnach lub notach marginesowych.",
    "reading_variant": "Oba odczyty rozeszły się w pojedynczym znaku lub krótkim słowie, najczęściej przez spację, dywiz albo podobnie wyglądającą literę.",
    "scan_page": "W skanie tekst jest rozpoznawany przez OCR, a OCR potrafi pomylić litery, więc oba odczyty mogą się różnić.",
    "encoding_error": "Czcionka pliku używa nietypowych kodów liter, których program nie zamienił na właściwe znaki.",
    "edge_in_sentence": "Przy krawędzi strony zdanie przechodzi na następną stronę, więc wiersz wzięty za stopkę jest w istocie jego częścią.",
    "outside_reader": "Program pominął ten fragment strony całkowicie, więc nie ma go ani w treści, ani wśród odłożonych wierszy.",
    "kept_at_edge": "Wiersz miał kształt nagłówka lub stopki, ale stał w środku tekstu przepisu, więc program go nie wyciął.",
    "note_split": "Nota stoi obok przepisu, a program musiał zdecydować, który wiersz jest jej treścią, a który treścią przepisu.",
    "table_not_fraction": "Program rozróżnia tabele od wzorów z kreską ułamkową; ten zapis uznał za tabelę.",
    "masthead_page": "Strona zaczyna się nagłówkiem nowej pozycji dziennika, więc program musiał ją gdzieś przypisać.",
    "outside_position": "Plik zawiera strony kilku pozycji dziennika, a ta strona nie należy do ustawy, którą czytasz.",
    "signature": "Podpis (np. Prezydenta lub Marszałka) stoi pod ustawą, ale nie jest przepisem, więc nie został zapisany w treści.",
    "heading_bracket": "Przed nagłówkiem stoi znak „<” lub „[” ze zmiany, który zmienia sposób odczytu.",
    "repeated_header": "Nagłówek artykułu pojawia się dwa razy z rzędu, np. przez zmianę, i program zostawił powtórkę.",
    "unaccounted_line": "Wiersz nie ma śladu w bazie: został zgubiony przy zapisie, mimo że został odczytany.",
    "heading_as_title": "Nagłówek bez numeru nie pasował do żadnego przepisu, więc program uznał go za tytuł.",
    "range_expanded": "Plik drukuje zakres w jednym wierszu, a program potrzebuje osobnych przepisów, więc rozpisał każdy.",
    "word_field_error": "Wydruk ustawy zawiera ślad błędu edytora tekstu, który nie jest treścią ustawy.",
    "chapter_opening": "Nagłówek pierwszego artykułu został odczytany jako zwykły tekst, więc następne artykuły straciły właściwy poziom.",
    "footnote_gap": "Przypis został zgubiony, błędnie odczytany albo plik naprawdę pomija ten numer.",
    "footnote_split": "Przypis został rozbity na kilka stron albo wzięto za niego wiersz innego tekstu.",
    "footnote_far": "Przypis stoi daleko od odsyłacza, więc możliwe, że to inny przypis o tym samym numerze.",
    "footnote_no_ref": "Odsyłacz w treści został zgubiony albo przypis pochodzi z nagłówka lub tytułu.",
    "margin_unplaced": "Wiersz noty marginesowej nie ma pary: nota, do której należał, nie została zapisana.",
    "margin_mismatch": "Wiersze noty zostały odczytane inaczej, niż nota jest zapisana w programie.",
    "article_missing": "Nagłówek w pliku został odczytany jako tekst albo artykuł został wchłonięty przez sąsiedni.",
    "repeated_designation": "Przepis ma to samo oznaczenie co wcześniejszy, więc albo plik drukuje je dwa razy, albo program zdublował przepis.",
    "absorbed_markers": "Seria wierszy z własnymi oznaczeniami została wzięta za część tekstu jednego przepisu.",
    "article_no_header": "Artykuł powstał z samej treści, bo jego nagłówka nie odczytano z pliku.",
}


def kind_help(kind: str) -> str:
    """What the kind is and where it comes from, as one text for a tooltip."""
    what = WHAT.get(kind)
    if what is None:
        return KIND_LABELS.get(kind, kind)
    cause = WHY.get(kind) or CAUSE.get(kind)
    return f"Na czym polega: {what}" + (f"\n\nZ czego wynika: {cause}" if cause else "")


def all_kind_help() -> dict[str, str]:
    return {kind: kind_help(kind) for kind in KIND_LABELS}


def explanation(kind: str) -> tuple[str, str]:
    """`(what it is, where it comes from)` for printing on a card.

    The tooltip has the same two sentences, but a tooltip needs a mouse and
    does not survive into an exported file; a reader on a phone or with the
    export open sees only what is printed.
    """
    return WHAT.get(kind, KIND_LABELS.get(kind, kind)), WHY.get(kind) or CAUSE.get(kind, "")


def all_kind_explanations() -> dict[str, tuple[str, str]]:
    return {kind: explanation(kind) for kind in KIND_LABELS}
