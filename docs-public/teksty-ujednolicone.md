# Moduł tekstów ujednoliconych — jak czyta akt i co z nim robi

Ten dokument opisuje moduł `unified` (w programie: „Teksty ujednolicone”) prostym
językiem: skąd bierze akt, jak zamienia plik PDF w przepisy, co potem sprawdza i
co poprawia sam. Jest pisany z kodu, nie z pamięci; przy każdej części podaję,
gdzie szukać szczegółów.

**Najważniejsza zasada:** program niczego nie przepisuje po cichu. Jeśli czytnik
albo parser zmienia to, co jest na stronie PDF-a, zmiana trafia na listę do
przejrzenia, razem z wierszem pliku, z którego powstała. Zielone sprawdzenie
znaczy „nic podejrzanego nie znaleziono”, a nie „tekst jest na pewno wierny”;
każde sprawdzenie ma na stronie `/objasnienia` opis w układzie: co sprawdza,
jaki błąd łapie, czego **nie** sprawdza, co zrobić przy niezgodności.

## 1. Skąd pochodzi tekst

Źródłem jest [API ELI](https://api.sejm.gov.pl/eli_pl.html) Kancelarii Sejmu.
Moduł czyta wyłącznie **tekst ujednolicony** (wydanie `U`) — jeden plik PDF na
akt, który Kancelaria podmienia po każdej nowelizacji, cały czas pod tą samą
nazwą. To nie jest tekst z dnia ogłoszenia, tylko akt „w stanie na dziś” (dla
starych aktów to jedyna postać zawierająca późniejsze zmiany).

Serwer PDF nie podaje ani `ETag`, ani daty modyfikacji, ani rozmiaru, więc jedyny
sposób, żeby zauważyć nową wersję, to **pobrać plik i porównać sumę kontrolną**
(sha256). Dlatego sprawdzanie to pobranie i porównanie, nie zapytanie o datę.

## 2. Co się dzieje z aktem, krok po kroku

1. **Pobranie i sprawdzenie.** Plik trafia do pamięci podręcznej. Suma
   kontrolna jest porównywana z tym, co już mamy: wynik to `bez zmian`, `nowa`
   wersja, `powrót` do wersji znanej wcześniej, `brak U` u źródła albo `błąd`.
   Każde sprawdzenie ma wiersz w dzienniku (zakładka *Źródło*).
2. **Archiwum.** Każdy odrębny PDF jest zachowany w
   `data/ujednolicone/…` i dostaje numer wersji (1, 2, 3…). Poprzednia wersja
   nie ginie: zostaje jako archiwalna, z własnym odczytem i kontrolą, ale nie
   pokazuje się jako „tekst aktu”. Rejestr zapisuje też okresy, w których źródło
   *było widziane* jako serwujące dany plik — to nie są daty publikacji, a
   dokładność jest taka, jak odstęp między sprawdzeniami (domyślnie 12 godzin).
3. **Odczyt pliku** (ten sam plik, który sprawdzono — nie ponowne pobranie, bo
   źródło mogło się już zmienić). Opis niżej, w punkcie 3.
4. **Zapis** w jednej transakcji: akt, tekst, jednostki (przepisy), przypisy,
   noty marginesowe oraz tabela „który wiersz PDF-a trafił do którego
   przepisu”. Ta ostatnia tabela jest podstawą wszystkich późniejszych
   sprawdzeń.
5. **Sprawdzenia** (punkt 4) i zapis wyników.

Odczyt jest oddzielony od sprawdzania celowo: sprawdzenie to pobranie i suma,
tanie dla całej biblioteki; odczyt PDF-a bywa kosztowny w pamięci. Wersja, której
nie dało się jeszcze odczytać (np. za mało pamięci), czeka zarejestrowana, a
następny przebieg ją podejmie.

**Kiedy to się dzieje.** Serwer sam sprawdza źródło co
`POLISH_LAW_TOOLKIT_SPRAWDZAJ_U_CO_GODZIN` godzin (domyślnie 12, `0` wyłącza),
a w danej chwili działa tylko jeden przebieg. Ręcznie:
`python -m polish_law_toolkit ujednolicone sprawdz [akt…]` albo przycisk
„Sprawdź teraz” na stronie „Zarządzanie biblioteką” (`/ujednolicone/zarzadzanie`). Ulubione akty są sprawdzane w pierwszej kolejności.
Pierwszym etapem pełnego importu jest też ten sam odczyt, żeby akt dało się
czytać po minucie.

## 3. Jak PDF zamienia się w przepisy

**Wiersze.** Program (biblioteka pdfplumber) zbiera znaki w wiersze, rozpoznaje
kolumny, margines z notami i szpalty, wyjmuje odsyłacze do przypisów z indeksu
górnego i zwija ułamki i wzory piętrowe do jednej linii.

**Co jest treścią, a co „meblami” strony.** Każdy wiersz dostaje rolę: treść,
przypis, nota marginesowa, nagłówek strony, stopka. Nagłówek dziennika
(„Dziennik Ustaw — Poz. 535”) i numery stron są rozpoznawane po tym, że powtarzają
się w tym samym miejscu na wielu stronach, albo po kształcie. To rozpoznanie jest
pierwszą z automatycznych redakcji — i dlatego jest sprawdzane osobno (punkt 4).

**Drzewo przepisów.** Z wierszy powstaje drzewo jednostek redakcyjnych zgodnych z
zasadami techniki prawodawczej: część, księga, tytuł, dział, rozdział, oddział,
artykuł, paragraf, ustęp, punkt, litera, tiret. Numery zachowują postać prawną
(`art. 24a`, `art. 505¹`). Treść jednej jednostki to: wprowadzenie do wyliczenia,
własny tekst i część wspólna. Parser prowadzi ścisłą księgę: **każdy wiersz
musi mieć rolę**, więc wiersz, który zniknął, jest widoczny jako „sierota”,
a nie jako cisza.

**Skany bez dobrej warstwy tekstowej.** Najstarsze pliki Dziennika Ustaw to obrazy
stron z kiepską warstwą tekstową. Program ocenia ją na próbce stron i, jeśli jest
zła (albo jej nie ma), czyta całość Tesseractem (język polski, 300 dpi). Wynik
jest czyszczony wyłącznie w pewnych przypadkach (punkt 5, OCR), a każdy odczyt
z OCR jest oznaczony i pokazany na osobnej zakładce *OCR*.

## 4. Jakie sprawdzenia są stosowane

Po zapisie program czyta zapis z powrotem i porównuje go z plikiem. Nieudane
sprawdzenie **nie cofa importu**, tylko zapala znacznik przy akcie. Sprawdzeń
jest kilkadziesiąt; grupami:

| co jest badane | sprawdzenia (nazwy z `/kontrola`) |
|---|---|
| zgodność z plikiem | *Zgodność przepisów z odczytanymi wierszami* (każdy przepis ma dokładnie słowa swoich wierszy), *Rozliczenie wierszy* (żaden wiersz nie zniknął bez roli), *Wiersze nieprzypisane*, *Kolejność i kompletność*, *Kolejność czytania* |
| kompletność | *Kompletność tekstu* (co najmniej 98% liter i cyfr), *Kompletność — drugi odczyt*, *Strony bez warstwy tekstowej* |
| niezależny odczyt | *Niezależny odczyt PDF*: drugi program (PDFium, silnik Chrome’a) czyta ten sam plik, a jego słowa są układane naprzeciw zapisanych; resztę po obu stronach pokazuje jako „jest w PDF-ie, brak w programie” i odwrotnie. Etykiety (np. „to przypis”, „to nagłówek strony”) podpowiadają, czym reszta najpewniej jest |
| numeracja i struktura | *Numeracja artykułów*, *Niezależne zliczenie artykułów*, *Ciągłość numeracji* (też rozdziały i działy), *Ciągłość ustępów*, *Kolejność przepisów tego samego poziomu*, *Rozdziały otwarte artykułem*, *Niepowtarzalne oznaczenia przepisów*, *Zakresy stron* |
| urwane i połączone | *Jednostki urwane* (przepis kończy się w pół zdania), *Ogony odcięte od jednostek*, *Pominięte oznaczenia* (numer przepisu wzięty za zwykły tekst), *Niedomknięty cytat*, *Jednostki bez treści* |
| zawartość | *Znaki spoza polskiego alfabetu*, *Obce wstawki w treści przepisów*, *Tekst pominięty przy krawędzi strony*, *Nietypowa treść* (tabele, wzory), *Domknięcie nawiasów zmian* (`[ ]` i `< >` z notą o dacie wejścia w życie), *Podstawa opracowania* |
| przypisy | *Odsyłacze do przypisów*, *Treść przypisów* |
| stan programu | *Aktualna wersja programu (odczyt PDF)*: czy tekst odczytano dzisiejszą wersją czytnika |
| obraz strony (BETA) | *Zgodność z obrazem strony*: strona jest renderowana do obrazu; sprawdza się, czy po zamalowaniu odczytanych wierszy zostaje „tusz”, i czy Tesseract widzi słowa, których zapis nie ma. To sprawdzenie nie wpływa na żaden znacznik ani werdykt |

Dwa niezależne źródła w tej tabeli (drugi czytnik i obraz strony) są
celowe: sprawdzenie, które używa tego samego odczytu co importer, zgadza się z
nim samo ze sobą. Znaleziska z audytu 2026-09 — wiersze treści wycięte jako
„meble”, noty wplecione w przepisy, tytuły wzięte za nagłówki — przechodziły
wcześniej przy zielonych kontrolach, dlatego jest drugi czytnik.

**Co robi człowiek.** Każda niezgodność to „różnica” z kartą: wiersz PDF-a z
otoczeniem, przepis, do którego trafił, i przyciski *Zatwierdź* (jest w
porządku) albo *Popraw odczyt*. Zatwierdzenie i sprzeciw przeżywają ponowny
import (są powiązane z treścią, nie z numerem wiersza w bazie). Zakładki
*Kontroli*: *Różnice z PDF*, *Pominięte* (wiersze, których program nie uznał za
treść), *Urwane cytaty*, *Poprawki użytkownika* (tylko dla bieżącej wersji) i
*OCR*.

**Testy samego programu** (nie mylić z kontrolą aktu). Pakiet testów jest
offline wobec internetu i wymaga lokalnego PostgreSQL. Dla modułu tekstów
ujednoliconych są to testy w `polish_law_toolkit/modules/unified/tests/`
(rejestr publikacji i okresy widzenia, sprawdzanie u źródła, harmonogram,
ulubione, wyszukiwanie po nazwie, lista do przeniesienia, ponowny odczyt, strony
`/ujednolicone`), a razem z nimi testy rdzenia: parser (znaczniki, budowniczy
drzewa, układ stron i kolumn, noty, bloki i ułamki, OCR skanów), każda kontrola
na przykładzie, który ma ją zapalić, oraz test, że archiwalna wersja jest
niewidoczna we wszystkich zapytaniach o „tekst aktu”. Poprawka błędu dostaje
test, który bez niej nie przechodzi. Dodatkowo `python -m polish_law_toolkit
regresja` robi migawkę odczytu na całej pamięci podręcznej PDF-ów i pokazuje,
które akty zmieniły się po zmianie w parserze.

## 5. Automatyczne redakcje — co program zmienia sam

Wszystko poniżej jest zmianą tego, co „samo wychodzi” z wiersza PDF-a. Decyzje
parsera (nagłówki, przypisanie wierszy, zakresy, podpis, noty odcięte od wiersza
i podobne) trafiają na listę do przejrzenia — sprawdzenie „Zmiany wprowadzone
przez program” — i czekają na potwierdzenie. Pozostałe (usuwanie „mebli” strony,
mapa czcionki, OCR) mają własne sprawdzenia lub zakładki, wskazane w ostatniej
kolumnie.

| redakcja | co dokładnie | gdzie widać |
|---|---|---|
| nagłówki i stopki stron | wiersz powtarzający się w tym samym miejscu na ≥ 3 stronach i ≥ 40% stron, albo w kształcie nagłówka dziennika, jest odkładany jako „mebel strony”, nie treść | *Pominięte*; *Tekst pominięty przy krawędzi strony* |
| przypisy i noty | odsyłacze z indeksu górnego są wyjmowane z tekstu i przypisywane do przypisu; noty marginesowe są odcinane od wiersza | *Odsyłacze do przypisów*; grupa „noty marginesowe” |
| wiersz powtarzający się przy krawędzi | zostawiony w treści, bo nie wygląda jak mebel (zbyt mało stron) | *Różnice z PDF*, grupa „granice tekstu” |
| strony cudzej pozycji | strona innej pozycji Dziennika, przy której kończy się akt, odłożona na bok | j.w. |
| podpis pod ustawą | pominięty w treści | j.w. |
| nagłówki | nagłówek za znakiem `<` albo `[` otwarty jako jednostka; wiersz w kształcie nagłówka bez numeru czytany jako tytuł; powtórzony nagłówek artykułu | grupa „nagłówki” |
| przypisanie wierszy | wiersz zabrany przepisowi wskazanemu przez wcięcie; druga połowa wyrazu z powtórzonym dywizem („badawczo-/-rozwojowej”) | grupa „przypisanie wierszy” |
| zakresy | „4h)–4j) (uchylone)” rozpisane na osobne jednostki | grupa „wyliczenia i zakresy” |
| komunikaty Worda | komunikat pola, które nie zostało zaktualizowane („Nie znaleziono żadnych pozycji spisu treści.”), odcięty z początku wiersza; lista fraz jest jawna | grupa „artefakty źródła” |
| tabele i wzory | ramka tabeli nie jest brana za kreskę ułamkową, gdy nad i pod nią stoją wiersze tabeli | grupa „tabele i wzory” |
| czcionka z błędnym kodowaniem | w starych plikach litery z ogonkami mają kody Mac Roman („w∏oskà” → „włoską”); mapa jest stosowana **tylko** do pliku, który wygląda jak taki (dużo obcych znaków, prawie brak „ł”), nigdy na podstawie jednego znaku | *Różnice z PDF*, „litery podmienione” |
| OCR skanu | czyszczone jest tylko to, co pewne: plamki w postaci cudzysłowów, `$` przed cyfrą → `§`, brakująca kropka w „Art 18.”, przesunięcie kolumn na wspólny margines, numer artykułu błędnie przeczytany między dwoma zgodnymi sąsiadami (do 2 cyfr różnicy), słowo odczytane z wahaniem zastępowane jedynym słowem, które plik sam co najmniej 5 razy używa (jedna litera różnicy); słowa z aktualnego HTML-a serwisu, jeśli sąsiedzi się zgadzają | zakładka *OCR*; lista poprawek zapisana przy odczycie |

**Reguły, których program nie stosuje.** Nie zgaduje poza powyższym: w danych
około 1600 wierszy dopiętych „po wcięciu” stoi w środku wyliczenia i prawie
wszystkie są poprawne, więc heurystyka „po wierszu wraca kolejny punkt”
zepsułaby setki dobrych odczytów. Brakującej strony skanu (bez żadnej warstwy
tekstowej) program nie odtworzy — zgłasza ją wprost jako *Strony bez warstwy
tekstowej*, zamiast przechodzić na zielono z brakującymi artykułami.

**Wyjaśnione przez program.** Część znalezisk drugiego czytnika program potrafi
wyjaśnić sam (słowa stoją w przypisie lub nocie, to nagłówek strony, to skutek
zmiany z listy wyżej). Są zatwierdzone już przy zapisie i oznaczone — widać je w
osobnej grupie. Przycisk *Odznacz* zdejmuje zatwierdzenie i zapamiętuje
sprzeciw, więc następne sprawdzenie go nie wróci.

**Poprawki użytkownika.** Gdy zły odczyt trzeba naprawić ręcznie (pominąć
wiersz, wczytać odłożony, zmienić rolę wiersza: tekst/nagłówek/podpis,
dopisać wrzutkę w środku wyliczenia, poprawić brzmienie jednostki), poprawka
jest zapisywana **obok** odczytu, wiązana z treścią wiersza, i odtwarzana przy
każdym ponownym imporcie. Odczyt programu pozostaje do wglądu.

## 6. Ponowne przetwarzanie i wersje

Każdy etap zapisuje wersję skryptu, który go wykonał (`PARSER_VERSION`, wersja
sprawdzeń). Pusta wersja znaczy „nie wiemy”, nie „w porządku”. Po zmianie
parsera polecenie `python -m polish_law_toolkit reparse` albo przycisk
„odczytaj ponownie” na `/ujednolicone` czyta zapisany PDF nowym parserem, bez
pobierania (przycisk pomija akty już odczytane aktualną wersją).
`ujednolicone odczytaj` to coś innego: odczytuje pobrane wersje, które czekały.

## 7. Inne rodzaje tekstu aktu

Obok tekstu ujednoliconego program może przechowywać o akcie: **tekst pierwotny**
(akt, jak wszedł w życie), **teksty jednolite** ogłaszane obwieszczeniami w
Dzienniku Ustaw oraz **listę aktów zmieniających**. Pobiera je import całego aktu
(etapy `eli`, `pierwotny`, `teksty-jednolite`) i pobieranie masowe (zakres 3
dotyczy aktów, które nie mają własnego tekstu ujednoliconego). Każdy z tych
tekstów ma podgląd pod adresem aktu z parametrem `?tekst=`, a akt bez tekstu
ujednoliconego otwiera się na najlepszym, jaki ma. Lista `/ujednolicone`
pokazuje każdy akt raz, z jego dokumentami i tym, czego brakuje.

## Gdzie szukać szczegółów

* [referencja techniczna](referencja.md) — polecenia, etapy importu, odczyt PDF-a;
* `/objasnienia` w programie — opis każdego sprawdzenia i rodzaju różnicy;
* README modułu (`polish_law_toolkit/modules/unified/README.md`) — tabele,
  harmonogram, rejestr publikacji i komendy.
