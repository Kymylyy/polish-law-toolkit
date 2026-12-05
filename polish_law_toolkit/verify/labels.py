"""The Polish caption and the explanation each check answers under.

Kept apart from the checks themselves because they are read by things that
never run one: `/kontrola` prints the help beside a result recorded weeks ago,
and a check restored from the database has to name itself the same way it did
when it ran.  A table with no imports is also the one thing every other module
here can depend on without a cycle.
"""

from __future__ import annotations


# --------------------------------------------------------------------------- #
# entry point
# --------------------------------------------------------------------------- #


#: The Polish caption each check answers under, so that one recorded without
#: running still names itself the same way.  `evidence.checks_with_items`
#: prints these rather than the caption stored with the row, so renaming a
#: check here renames it on every act at once instead of only on the ones
#: verified since.  Several used to be the program's own words - "ścieżki",
#: "rodzeństwo", "parser" - which a lawyer reading the list cannot act on.
CHECK_LABELS = {
    "coverage": "Kompletność tekstu",
    "coverage_independent": "Kompletność tekstu — drugi odczyt",
    "foreign_chars": "Znaki spoza polskiego alfabetu",
    "bracket_closure": "Domknięcie nawiasów zmian",
    "unit_match": "Zgodność przepisów z odczytanymi wierszami",
    "orphan_lines": "Wiersze nieprzypisane",
    "line_order": "Kolejność i kompletność",
    "article_order": "Numeracja artykułów",
    "article_recount": "Niezależne zliczenie artykułów",
    "unclosed_citation": "Niedomknięty cytat",
    "unit_text": "Jednostki bez treści",
    "footnote_refs": "Odsyłacze do przypisów",
    "unique_paths": "Niepowtarzalne oznaczenia przepisów",
    "page_ranges": "Zakresy stron",
    "reattached": "Zmiany wprowadzone przez program",
    "corrections": "Poprawki ręczne",
    "reading_order": "Kolejność czytania",
    "unit_ending": "Jednostki urwane",
    "split_tail": "Ogony odcięte od jednostek",
    "swallowed_marker": "Pominięte oznaczenia",
    "numbering_gap": "Ciągłość numeracji",
    "section_sequence": "Ciągłość ustępów",
    "sibling_order": "Kolejność przepisów tego samego poziomu",
    "chapter_opening": "Rozdziały otwarte artykułem",
    "identity": "Tożsamość przepisów",
    "chain": "Dopasowanie do właściwej wersji poprzedniej",
    "articles_lost": "Artykuły utracone względem poprzednika",
    "line_accounting": "Rozliczenie wierszy",
    "footnote_text": "Treść przypisów",
    "atypical_content": "Nietypowa treść",
    "parser_freshness": "Aktualna wersja programu (odczyt PDF)",
    "basis_note": "Podstawa opracowania",
    "independent_reading": "Niezależny odczyt PDF",
    "foreign_text": "Obce wstawki w treści przepisów",
    "edge_text": "Tekst pominięty przy krawędzi strony",
    "blank_page": "Strony bez warstwy tekstowej",
    # Not produced by `verify_text` or `verify_derived`, and not stored in
    # `import_checks` at all: assembled on read - by `visual.check.visual_check`
    # out of `page_visual` - and soft.  Named here because `/objasnienia` reads
    # this dictionary, and a check drawn on a page with no entry in the
    # vocabulary is a badge nobody can look up.  The checks a module assembles
    # the same way name themselves (`Module.vocabulary`).  "BETA" is part of the caption, not a badge
    # added by the template, so that every place that prints a check name
    # (the list, the drilldown, /objasnienia, an export) says so.
    "visual": "BETA · Zgodność z obrazem strony",
}

def _help(what: str, catches: str, misses: str, todo: str) -> str:
    """An explanation in the fixed four-part layout (Z4.1).

    The labels are the same on every check, so a reader learns where to look
    for the part that matters most - what a green result does *not* promise.
    """
    return (f"Co sprawdza: {what} Jaki błąd łapie: {catches} "
            f"Czego nie sprawdza: {misses} Co zrobić przy niezgodności: {todo}")


#: What each check actually asks, and how a person settles it.
#:
#: The labels alone were the whole explanation, and "Rozliczenie wierszy ⚠"
#: explains nothing: `/objasnienia` had a section for every other vocabulary in
#: the application - the kinds of document, the marks beside a provision, the states of a
#: job - and none for the findings a reader is actually asked to act on.  Each entry
#: says what was compared and where to look, because a check nobody can check
#: is a number asking to be trusted.
CHECK_HELP = {
    "coverage": _help(
        'czy do zapisanego tekstu trafiło prawie wszystko, co program odczytał z pliku PDF (co '
        'najmniej 98% liter i cyfr).',
        'urwany odczyt albo zgubiona cała strona, np. gdy w pliku zabrakło połowy ustawy.',
        'tego, czy wszystkie wiersze w ogóle zostały odczytane: wiersz uznany przez program za '
        'nagłówek strony nie liczy się po żadnej stronie. Nie sprawdza też treści, tylko długość: '
        'inne słowa o tej samej długości dają 100%. Te braki łapie „Kompletność tekstu — drugi '
        'odczyt”.',
        'jeśli wynik jest poniżej progu, otwórz „Wiersze nieprzypisane” i „Kompletność tekstu — '
        'drugi odczyt”, żeby zobaczyć, gdzie zniknął tekst.'),
    "coverage_independent": _help(
        "ile słów, które drugi program (PDFium) czyta na każdej stronie ustawy, ma "
        "odpowiednik w zapisanym tekście, osobno brakujące i osobno nadmiarowe.",
        "wiersz treści uznany przez program za nagłówek albo stopkę strony, który "
        "znika po cichu i nie zmienia wyniku zwykłej kontroli kompletności; strona "
        "z zaginionym akapitem, nawet gdy cały akt ma 99,5%.",
        "tego, czy litery są poprawne ani czy słowa trafiły do właściwego przepisu: "
        "liczy słowa dopasowane do tekstu, nie ich znaczenie. Słowa, które program "
        "sam umie wyjaśnić (stoją w przypisie lub nocie, to nagłówek strony), nie "
        "liczą się jako braki. Progi są wstępne i nie były jeszcze skalibrowane.",
        "otwórz wskazaną stronę i porównaj z zapisanym tekstem; jeśli brakuje treści "
        "ustawy, przypisz wiersz do przepisu w edytorze poprawek."),
    "bracket_closure": _help(
        "czy każdy nawias, w którym Kancelaria Sejmu drukuje brzmienie zmieniane — „[ ]” dla tego, które straci moc, „< >” dla tego, które dopiero wejdzie — "
        "jest domknięty, i czy przy każdym jest nota marginesowa z datą wejścia w życie.",
        "zgubiony koniec brzmienia, źle poprowadzona granica między dwoma przepisami albo nota, której nie odczytano; "
        "bez daty nie wiadomo, czy brzmienie w nawiasie obowiązuje dziś.",
        "tego, czy treść w nawiasie jest wierna: to robią kontrole zgodności z plikiem. "
        "Punkty wewnątrz nawiasu są objęte nawiasem i notą swojego przepisu nadrzędnego.",
        "otwórz wskazany przepis w pliku; jeśli nota stoi obok, ale nie została odczytana, popraw odczyt not."),
    "foreign_chars": _help(
        "czy w zapisanym tekście nie ma znaków, których polska ustawa nie zawiera: "
        "symbolu zamiast litery w środku wyrazu, wyrazu z mieszanką cyrylicy i łaciny "
        "ani niewidocznego miękkiego łącznika.",
        "czcionka odczytana źle („dzia∏alność” zamiast „działalność”), po której "
        "nie da się szukać ani cytować, oraz wyraz z cyrylicą w środku łaciny.",
        "obcych nazw własnych („François”, „Dvořák”) i liter greckich we wzorach: "
        "są prawidłowe i tylko zliczone. Nie sprawdza, czy litera polska jest "
        "właściwa, gdy została zastąpiona inną polską literą.",
        "otwórz wskazany przepis i porównaj z plikiem; jeśli litery są błędne, "
        "poprawa należy do odczytu, a wiersz można poprawić w edytorze poprawek."),
    "unit_match": _help(
        "czy każdy przepis zawiera dokładnie te słowa, które program odczytał z wierszy "
        "PDF-u przypisanych temu przepisowi.",
        "zgubione albo dopisane słowo (zgubione „nie”, dopisany akapit), zgubiony "
        "znak jak „§” czy „%”, liczba rozbita na cyfry, kreska złożenia zgubiona "
        "w środku wiersza.",
        "tego, czy program dobrze odczytał litery z pliku, ani czy wiersz trafił do "
        "właściwego przepisu: obie strony porównania pochodzą z tego samego odczytu. "
        "To łapią „Niezależny odczyt PDF”, „Kolejność czytania” i „Jednostki urwane”.",
        "otwórz różnicę, porównaj z plikiem otwartym w tym miejscu; zatwierdź, jeśli "
        "tekst jest wierny, a jeśli nie — popraw odczyt w edytorze poprawek. Różnice "
        "składu (przeniesienie wyrazu, indeks górny, odstępy) są wyjaśnione przez program "
        "i pokazane osobno."),
    "orphan_lines": _help(
        "czy każdy wiersz PDF-u trafił do jakiegoś przepisu, przypisu albo noty, "
        "a jeśli nie, czy program ma powód, żeby go pominąć.",
        "tekst, który zniknął przy imporcie bez śladu: tabela załącznika wzięta za "
        "przypisy bez numeru, wiersz przypisu, którego numeru nie rozpoznano, "
        "preambuła krótsza niż 40 znaków.",
        "wierszy, które program sam uznał za „wyjaśnione” i pominął celowo: nagłówek "
        "i stopka strony, tytuł ustawy, materia przed ustawą, podpis, pusty wiersz, "
        "nagłówek załączników, wiersz pominięty ręcznie. Jeśli taki wiersz był w "
        "rzeczywistości treścią ustawy, ta kontrola go nie zobaczy — patrz „Tekst "
        "pominięty przy krawędzi strony” i „Niezależny odczyt PDF”.",
        "obejrzyj wiersz w pliku; jeśli to treść ustawy, przypisz go do właściwego "
        "przepisu w edytorze poprawek, a jeśli ozdoba strony — zatwierdź."),
    "line_order": _help(
        "czy liczba zapisanych wierszy zgadza się z liczbą wierszy odczytanych z pliku "
        "i czy żaden numer wiersza się nie powtarza.",
        "wiersz zapisany dwa razy albo zgubiony w drodze z odczytu do bazy; jedna "
        "usterka bazy, nie usterka ustawy.",
        "tego, do którego przepisu wiersz trafił: wiersz pod złym przepisem ma ten sam "
        "numer i przechodzi. Tekst pod złym przepisem łapią „Kolejność czytania” "
        "i „Jednostki urwane”. Nie sprawdza też kolejności — wiersze są czytane z bazy "
        "już posortowane. To kontrola spójności programu: jeśli zawiedzie, błąd jest "
        "w programie, nie w odczycie ustawy.",
        "zgłoś błąd programu; ponowne wczytanie tekstu zwykle go usuwa."),
    "article_order": _help(
        'czy numery artykułów rosną w kolejności, w jakiej artykuły stoją w tekście.',
        'artykuł innej ustawy, przytoczony w treści przepisu i wzięty za artykuł tej '
        'ustawy (spadek numeracji, np. art. 140 po art. 14zo).',
        'tego, czy każdy artykuł z pliku jest w tekście (to robi „Niezależne zliczenie '
        'artykułów”) ani tego, czy artykuł nie jest zapisany dwa razy: brzmienie w nawiasach '
        '[stare] i <nowe> jest uznawane za jeden artykuł wydrukowany dwukrotnie.',
        'każdy spadek jest pokazany z wierszami pliku wokół nagłówka i z plikiem otwartym w tym '
        'miejscu; popraw odczyt w edytorze poprawek, jeśli nagłówek nie jest artykułem tej '
        'ustawy.'),
    "article_recount": _help(
        'czy każdy nagłówek artykułu, który stoi w wierszach pliku, ma w programie osobny '
        'artykuł.',
        'artykuł, którego nagłówek został zapisany jako tekst poprzedniego przepisu, np. 13 '
        'artykułów Ordynacji podatkowej (art. 86a–86o), których nie było w bazie.',
        'nagłówka ukrytego głęboko w zdaniu ani nagłówka w nawiasie, którego program nie rozpozna '
        'jako nagłówka; to szuka „Niezależny odczyt PDF” w tekście drugiego programu. Pomija '
        'nagłówki w cytacie innej ustawy, bo to nie są artykuły tej ustawy; ich liczbę '
        'i przykłady podaje w opisie wyniku, żeby pominięcie było widoczne.',
        'otwórz wskazany numer w pliku i sprawdź, czy to naprawdę artykuł tej ustawy; jeśli tak, '
        'dopisz go w edytorze poprawek.'),
    "unclosed_citation": _help(
        'czy każdy cytat w cudzysłowie „…” został w pliku zamknięty.',
        'jeden niedomknięty cudzysłów, który zjada nagłówki wszystkich następnych artykułów, bo '
        'wewnątrz cytatu program ich nie rozpoznaje (tak zniknęło 145 artykułów ustawy o VAT).',
        'czy cytat, który program przerwał na nagłówku własnego artykułu albo na końcu nawiasu '
        'zmiany, rzeczywiście niczego nie połknął przed przerwaniem; to widać dopiero po '
        'obejrzeniu wskazanych wierszy.',
        'obejrzyj wiersz, w którym cytat się zaczyna, i wiersz, na którym go przerwano; '
        'zatwierdź, jeśli między nimi nie ma nagłówków. Opis każdej pozycji mówi, ile wierszy '
        'cytat objął i ile nagłówków stłumił.'),
    "unit_text": _help(
        'czy żaden przepis najniższego poziomu nie jest pusty.',
        'tekst, który wpadł do sąsiedniego przepisu, albo oznaczenie odczytane tam, gdzie go nie '
        'było (np. pusty § 1 po odesłaniu do art. 52).',
        'przepisu, który ma treść, ale cudzą; to łapią kontrole kolejności czytania i urwanych '
        'jednostek.',
        'otwórz wskazany przepis i jego sąsiadów w pliku; popraw odczyt w edytorze poprawek.'),
    "footnote_refs": _help(
        'czy każdy odsyłacz do przypisu w treści ma przypis o tym numerze.',
        'zgubiony przypis albo indeks górny wzięty za odsyłacz (np. odsyłacz do przypisu 5, '
        'którego w bazie nie ma).',
        'tego, czy przypis ma właściwą treść. Przypis bez odsyłacza, lukę w numeracji, przypis '
        'rozdarty albo wydrukowany daleko od odsyłacza zgłaszają osobne znaleziska w grupie '
        '„Przypisy i noty marginesowe” (przypis do tytułu ustawy jest wyjaśniony).',
        'otwórz stronę z odsyłaczem i znajdź przypis w pliku; popraw odczyt, jeśli przypis został '
        'połączony z innym.'),
    "footnote_text": _help(
        "czy zapisany tekst każdego przypisu jest taki sam jak tekst wierszy PDF-u, "
        "które program złożył w ten przypis (przypisy bywają łamane przez granicę "
        "strony).",
        "przypis, którego tekst zapisano inaczej niż wiersze, z których go złożono, "
        "np. dwa przypisy sklejone pod jednym numerem.",
        "tego, czy do przypisu nie wpadł wiersz, który do niego nie należy, o ile leży "
        "na stronie niżej niż treść: wiersze przypisu wybiera ten sam mechanizm, który "
        "składa jego tekst, więc obca treść doklejona do przypisu w jego strefie "
        "przechodzi. Zgłasza tylko wiersz przypisu stojący wyżej niż najniższy wiersz "
        "treści strony. Nie widzi też przypisu, którego numer "
        "odczytano źle, ani przypisów bez odsyłacza w tekście.",
        "otwórz przypis w pliku i porównaj z zapisaną treścią; błędny numer albo "
        "doklejony wiersz popraw w edytorze poprawek."),
    "unique_paths": _help(
        'czy żadne dwa przepisy nie mają tego samego adresu w tekście.',
        'dwa przepisy o jednym oznaczeniu, z których jeden przykryłby drugi w odnośnikach i w '
        'historii.',
        'czy zmiana adresu na etapie wczytywania nie ukryła powtórzenia: program sam dopisuje '
        'przyrostek (~2) do powtórzonego adresu, więc ta kontrola prawie nie może zawieść. Każde '
        'takie przemianowanie zgłasza osobno grupa „Powtórzone oznaczenia przepisów” (dwa komplety '
        'załączników są wyjaśnione). To strażnik spójności programu.',
        'jeśli zawiedzie, zgłoś błąd programu.'),
    "page_ranges": _help(
        'czy zakres stron każdego przepisu mieści się w pliku i zgadza się ze stronami jego '
        'wierszy.',
        'przepis powołujący się na stronę, której w pliku nie ma, albo przepis nadrzędny, którego '
        'zakres nie obejmuje podrzędnych.',
        'tego, czy przepis stoi na właściwej stronie w sensie treści.',
        'jeśli zawiedzie, zgłoś błąd programu: zakresy liczy kod, nie plik.'),
    "corrections": _help(
        'czy ręczne poprawki tekstu nadal pasują do pliku i są naniesione.',
        'poprawkę, której kotwica zniknęła po ponownej publikacji pliku, albo taką, która czeka '
        'na przebudowę tekstu.',
        'tego, czy sama poprawka jest słuszna: to ocena człowieka.',
        'zajmij się poprawkami w kolejce „Poprawki”.'),
    "reattached": _help(
        'każdą decyzję, którą program podjął sam zamiast przepisać to, co stoi na stronie (wiersz '
        'przepięty do innego przepisu, nota odcięta od wiersza, tabela, nagłówek).',
        'decyzję dowodnie złą, np. datę druku zostawioną w tekście albo część wspólną dopiętą do '
        'ostatniego punktu.',
        'decyzji, których program nie podjął w ogóle; zła decyzja, która wygląda jak zwykła '
        'treść, nie ma tu śladu.',
        'obejrzyj wiersz i to, co z nim zrobiono; jeśli decyzja jest zła, cofnij ją w edytorze '
        'poprawek, jeśli dobra, zatwierdź.'),
    "reading_order": _help(
        'czy tekst przepisów czyta się w tej samej kolejności, w jakiej wiersze stoją w pliku.',
        'wiersz zapisany w złym przepisie, części wspólnej wciśniętej w środek wyliczenia, albo '
        'przepisy przeplecione ze sobą.',
        'wiersza przesuniętego o jedno miejsce na granicy dwóch przepisów; to pokazują „Jednostki '
        'urwane”.',
        'obejrzyj kolejność wierszy przy wskazanym przepisie; przenieś wiersz w edytorze '
        'poprawek.'),
    "unit_ending": _help(
        'czy żaden przepis najniższego poziomu nie urywa się w pół zdania.',
        'ciąg dalszy, który trafił do sąsiedniego przepisu, do stopki albo do nagłówka strony '
        '(tak w KKS znikały końcówki sankcji).',
        'przepisu urwanego na znaku interpunkcji („…, o którym mowa w ust. 2,”).',
        'obejrzyj wskazany przepis i następny wiersz pliku; popraw odczyt w edytorze poprawek.'),
    "split_tail": _help(
        'czy zdanie nie zostało rozcięte między ostatni element wyliczenia a część wspólną jego '
        'przepisu nadrzędnego.',
        'element, który urywa się w pół zdania („…osób prawnych oraz”), a ciąg dalszy stoi jako '
        'część wspólna.',
        'ogonów, które wyglądają jak zakończone zdanie.',
        'jeśli ogon należy do elementu, przenieś wiersz w edytorze poprawek.'),
    "swallowed_marker": _help(
        'czy wiersze zaczynające się jak nowy przepis („2)”, „§ 3.”) naprawdę go otworzyły.',
        'przepis, który jest w pliku, a w bazie jego treść wisi w cudzym przepisie.',
        'oznaczeń, które program uznał za końcówkę odesłania („poz. 1646);”) albo za odsyłacze do '
        'przypisów: takie wiersze są wyjaśnione i leżą na karcie „Wyjaśnione”.',
        'obejrzyj wiersz w pliku i powód odrzucenia; popraw odczyt w edytorze poprawek.'),
    "numbering_gap": _help(
        'czy numeracja punktów, liter, rozdziałów, oddziałów, działów i tytułów nie ma przerw, '
        'oraz czy każdy nagłówek ma numer.',
        'zgubiony punkt, litera albo rozdział (rozdział 1, a zaraz po nim rozdział 3).',
        'czy brakujący numer w ogóle był wydrukowany: jeśli pliku nie ma tego oznaczenia, przerwa '
        'jest wyjaśniona jako „Kancelaria pominęła go w druku”. Nie sprawdza ustępów, których '
        'uchylone numery bywają pomijane (to robi „Ciągłość ustępów”).',
        'dla przerwy z oznaczeniem w pliku: obejrzyj stronę wskazaną w opisie i dopisz przepis w '
        'edytorze poprawek.'),
    "section_sequence": _help(
        'czy ustępy artykułu biegną 1, 2, 3 i czy zaczynają się od 1.',
        'liczebnik porządkowy wzięty za oznaczenie ustępu („do końca 18. miesiąca”), który połyka '
        'ustępy po sobie.',
        'tego, czy przerwa jest stratą: uchylony ustęp bywa w druku pominięty. Gdy '
        'oznaczenia nie ma w pliku, przerwa jest wyjaśniona.',
        'obejrzyj stronę wskazaną w opisie; zatwierdź, jeśli ustęp został pominięty w druku.'),
    "sibling_order": _help(
        'czy numery przepisów tego samego poziomu rosną.',
        'numer powtórzony albo niższy od poprzedniego, np. przepis wstawiony w złym '
        'miejscu.',
        'pary [stare] i <nowe> brzmienie jednego przepisu: to dwa wydrukowane brzmienia, nie '
        'powtórzenie. Zgłasza też przepisy tego samego poziomu, których wiersze w pliku '
        'przeplatają się (wiersze jednego wciśnięte w drugi).',
        'obejrzyj oba przepisy i ich numery w pliku.'),
    "chapter_opening": _help(
        'czy rozdział, dział albo księga ma bezpośrednio pod sobą artykuły, a nie punkty.',
        'nagłówek artykułu przeczytany jako zwykły tekst, po którym wszystkie następne artykuły '
        'są odrzucane.',
        'tego, czy artykuły pod rozdziałem są kompletne.',
        'obejrzyj pierwszy wskazany rozdział i wiersz, od którego zaczęło się psucie; popraw w '
        'edytorze poprawek.'),
    "line_accounting": _help(
        'czy każdy wiersz, który program odczytał z pliku, gdzieś się zapisał (w przepisie, jako '
        'odłożony albo jako nieprzypisany).',
        'wiersz bez żadnego miejsca w bazie, który zniknął tak, że nie widzi go nawet kontrola '
        'wierszy nieprzypisanych, oraz wiersz zapisany inaczej, niż dziś odczytany.',
        'wiersza, którego program nie zobaczył w ogóle (glif bez wiersza, słowo zgubione przy '
        'zwijaniu wzoru) oraz tego, czy wiersz trafił do właściwego przepisu. To strażnik '
        'spójności programu.',
        'jeśli zawiedzie, zgłoś błąd programu; po zmianie parsera pomaga ponowne wczytanie '
        'tekstu.'),
    "atypical_content": _help(
        "czy plik zawiera coś, czego program nie umiał zamienić na tekst; osobno, w "
        "zakładce „Wyjaśnione”, wypisuje do wglądu każdy wzór zwinięty do jednego wiersza "
        "i każdą stronę załącznika zapisanego dosłownie.",
        "grafikę albo inny element, który nie ma tekstu i nie trafił do żadnego przepisu.",
        "grafik (obrazów) jako takich: lista obejmuje wzory i załączniki, nie rysunki. "
        "Wierszy drobnego druku bez numeru przypisu nie zgłasza, bo to robią „Wiersze "
        "nieprzypisane”.",
        "obejrzyj fragment na stronie pliku; jeśli to tabela lub wzór zapisane "
        "dosłownie, zatwierdź, a jeśli tekst ustawy — przypisz go w edytorze poprawek."),
    "parser_freshness": _help(
        'czy tekst wczytano bieżącą wersją programu.',
        'tekst wczytany starszym odczytem, który mógł mieć już naprawione błędy: starsza wersja '
        'jest wtedy wskazana jako przyczyna, a nie bieżący kod.',
        'tego, czy bieżąca wersja czyta dobrze. Wynik jest liczony przy każdym otwarciu strony. '
        'Tekst wczytany wersją nowszą niż program jest oznaczony „nowsza niż program” i nie '
        'należy go wczytywać ponownie.',
        'dla tekstu starszego wczytaj go ponownie na karcie „Stan i działania” (Przetwarzanie od '
        'nowa); „nieznana” znaczy, że nie wiadomo, co go odczytało.'),
    "identity": _help(
        'czy dopasowania przepisów tej wersji do przepisów wersji poprzedniej są pewne albo '
        'potwierdzone.',
        'przepis przypisany do niewłaściwego odpowiednika w poprzedniej wersji, przez co historia '
        'przepisu się plącze.',
        'poprawności samego odczytu tekstu; dotyczy historii wersji.',
        'rozstrzygnij niepewne pary w kolejce „Tożsamość”.'),
    "articles_lost": _help(
        'czy tej wersji nie brakuje artykułów, które miała wersja tuż przed nią.',
        'artykuł, który zniknął, bo odczyt urwał się w połowie pliku, najczęściej na cytacie, '
        'który się nie domknął.',
        'strat, które ma za sobą nagłówek w pliku, gdy kontrola niezależnego zliczenia nie '
        'była uruchomiona (tekst bez pliku): wtedy każdy brak jest stratą. Artykuł pominięty w '
        'druku (nagłówka nie ma w pliku) jest wymieniony w opisie, ale nie jest stratą; poprzednik '
        'z mniej niż połową artykułów tej wersji unieważnia porównanie.',
        'sprawdź w pliku, czy nagłówek brakującego artykułu w ogóle jest wydrukowany; jeśli tak, '
        'popraw odczyt.'),
    "chain": _help(
        'czy przepisy tej wersji dopasowano do wersji, która dziś bezpośrednio ją poprzedza.',
        'wydania wczytane w innej kolejności niż chronologiczna, przez co dopasowanie dotyczy nie '
        'tej wersji, co trzeba.',
        'tego, czy dopasowania są trafne. To strażnik spójności programu.',
        'przetwórz akt ponownie na karcie „Stan i działania”; jeśli nie pomaga, zgłoś błąd '
        'programu.'),
    "basis_note": _help(
        'tylko dla tekstu ogłoszonego w brzmieniu z dnia ogłoszenia: czy nota „Opracowano na podstawie” nie wymienia aktów '
        'innych niż ta ustawa.',
        'wydanie, które nie jest stanem z dnia wejścia w życie, tylko późniejszym.',
        'tekstów ujednoliconych: tam nota jest oczekiwana, a kontrola zawsze „nie dotyczy”.',
        'wersja i tak jest zapisana; to ostrzeżenie, od czego zaczyna się historia.'),
    "independent_reading": _help(
        'porównuje słowo po słowie tekst zapisany w programie z drugim odczytem tego samego '
        'pliku, wykonanym innym programem (PDFium, tym z przeglądarki Chrome).',
        'zdanie wycięte jako nagłówek strony, nota marginesowa wklejona w przepis, nagłówek '
        'rozdziału niezapisany jako nagłówek i litery zapisane źle przez pierwszy odczyt.',
        'tego, co oba odczyty widzą tak samo źle (np. ten sam błędnie zakodowany font) oraz '
        'tekstu narysowanego jako obraz; to szuka kontrola wizualna. Jest czuła na szum: każde '
        'zgłoszenie ma etykietę z tym, czym najpewniej jest.',
        'obejrzyj zgłoszenie w kontekście i na stronie pliku; zatwierdź, jeśli tekst jest wierny, '
        'odznacz wyjaśnienie, jeśli się z nim nie zgadzasz.'),
    "foreign_text": _help(
        'czy w treści przepisu nie stoi coś, czego przepis nie mówi: słowa noty marginesowej, '
        'nagłówek rozdziału wklejony w środek albo komunikat błędu edytora tekstu.',
        'wyraz sklejony z oznaczeniem („określonychust. 6a”) i fragment zapisanej noty wciśnięty '
        'w przepis.',
        'wstawek o kształcie, którego nikt nie wpisał na listę i które nie są fragmentem '
        'zapisanej noty. Tekst cytowany w „…” jest pomijany, bo ustawa cytująca inną cytuje '
        'jej nagłówki.',
        'obejrzyj przepis i wiersz pliku; popraw odczyt w edytorze poprawek.'),
    "edge_text": _help(
        'czy wiersze przy górnej i dolnej krawędzi strony, które program pominął jako nagłówek '
        'albo stopkę, naprawdę nimi są.',
        'zdanie kończące przepis („podlega karze grzywny…”) albo nagłówek rozdziału, który '
        'otwierał stronę i zniknął po cichu.',
        'wierszy o kształcie numeru strony, daty druku albo pieczątki Kancelarii: te są uznane za '
        'stopkę z góry.',
        'otwórz wskazany wiersz w pliku; jeśli to treść ustawy, przypisz go do przepisu w '
        'edytorze poprawek.'),
    "blank_page": _help(
        'czy każda strona pliku ma jakąkolwiek warstwę tekstową.',
        'skan bez tekstu: to, co na nim wydrukowano, w programie nie istnieje (tak brakowało art. '
        '1 i 2 ustawy o ryczałcie z 1998 r.).',
        'treści stron, które mają tekst, ale błędny.',
        'obejrzyj stronę wskazaną w opisie i dopisz jej treść ręcznie.'),
    "visual": _help(
        'strona jest rysowana jako obraz i sprawdzane jest, czy na niej nie zostaje tusz, którego '
        'nie tłumaczy żaden wiersz tekstu, oraz (przy OCR) czy słowa i liczby z obrazu są w '
        'tekście.',
        'tekst narysowany jako obraz oraz znaki, które oba czytniki czytają źle w ten sam sposób.',
        'pieczątki, podpisu i ozdoby, które dają fałszywy alarm, oraz stron, dla których nie '
        'uruchomiono OCR. Zwykle to tylko podpowiedź i nie wpływa na wynik wersji; wyjątek: gdy '
        'PDFium i OCR zgodnie czytają co innego niż program, wynik idzie do przeglądu jako '
        'wymagający uwagi (poziom „potwierdzone”), choć decyduje o nim człowiek. Tak samo litera '
        'zapisana źle: gdy PDFium też ją czyta inaczej niż program, to wynik do przeglądu; gdy '
        'inaczej czyta ją tylko OCR, to wskazówka. To, co program uznał za pomyłkę samego OCR '
        '(np. „1b” przeczytane jako „lb”), stoi na zakładce „OCR” i czeka '
        'na zatwierdzenie człowieka. Żaden z tych wyników nie zmienia zapisanego tekstu.',
        'otwórz wskazaną stronę z zaznaczonym tuszem i porównaj z tekstem.'),
}

#: The checks the modules assemble on read rather than store
#: (`ASSEMBLED_ON_READ` of their vocabulary), so that their absence from
#: `import_checks` says nothing - see `evidence.checks_with_items`.
ASSEMBLED_ON_READ: set[str] = set()

#: The checks of the modules that guard the code rather than judge an act
#: (`GUARDIAN_CHECKS` of their vocabulary); see `CHECK_KIND`.
GUARDIANS_OF_MODULES: set[str] = set()


def _add_what_the_modules_name() -> None:
    """Take in the checks a module assembles itself (`Module.vocabulary`).

    Their captions and help are plain data in the module (`CHECK_LABELS`,
    `CHECK_HELP` as `(what, catches, misses, todo)`), read here once, so that
    the core's tables name no check that is not the core's.  From every module
    present: a result recorded while the module was on still names itself when
    it is off.
    """
    from .. import modules

    for _module, spec in modules.contributions("vocabulary"):
        extra = modules.load(spec)
        CHECK_LABELS.update(getattr(extra, "CHECK_LABELS", {}))
        ASSEMBLED_ON_READ.update(getattr(extra, "ASSEMBLED_ON_READ", ()))
        GUARDIANS_OF_MODULES.update(getattr(extra, "GUARDIAN_CHECKS", ()))
        CHECK_HELP.update({name: _help(*parts) for name, parts
                           in getattr(extra, "CHECK_HELP", {}).items()})


_add_what_the_modules_name()

#: Two kinds of check (Z5).  `akt`: it looks for faults in how this act was
#: read, so a failure is about the act.  `program`: it asks whether the program
#: is consistent with itself - a guardian - so a failure is a bug in the code,
#: not a fault in the act.  Guardians have never failed on any act and
#: practically cannot; the page folds them into one line.
CHECK_KIND = {name: "akt" for name in CHECK_LABELS}
CHECK_KIND.update({name: "program" for name in (
    "line_order", "line_accounting", "page_ranges", "unique_paths", "chain",
    "parser_freshness")})
# And the ones a module adds are its own to sort (`GUARDIAN_CHECKS`).
CHECK_KIND.update({name: "program" for name in GUARDIANS_OF_MODULES})

#: The checks that compare a stored text against the PDF it came from.  A
#: version nobody printed has no PDF, so none of them can be asked.
NEEDS_A_PDF = (
    "coverage", "coverage_independent", "unit_match", "orphan_lines", "line_order",
    "footnote_refs", "page_ranges", "article_recount", "unclosed_citation",
    # The structural checks read the act's own provenance - which lines fed
    # which unit - so a version nobody printed cannot be asked them either.
    "reattached", "reading_order", "unit_ending", "split_tail",
    "swallowed_marker", "line_accounting", "footnote_text", "atypical_content",
    # Both read the file itself: the one reads it again, the other asks
    # which of its lines the reader set aside.
    "independent_reading", "edge_text", "blank_page",
    # Reads the file's pixels.  Not stored in `import_checks`, but named here
    # so a derived version's page says it cannot be asked.
    "visual",
)
