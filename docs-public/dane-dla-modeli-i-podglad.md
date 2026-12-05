# Dane statyczne dla modeli AI i podgląd na GitHub Pages

Moduł `eksport` potrafi zapisać teksty ujednolicone jako **zwykłe pliki**, które da się
czytać bez serwera i bez bazy: człowiek (strona HTML), model językowy (`llms.txt`,
Markdown, JSON) albo program (indeksy JSON). Te same pliki obsługuje mały serwer MCP.

## Czym jest GitHub Pages

Darmowy hosting **statycznej** strony prosto z repozytorium. GitHub Actions buduje
katalog plików i wystawia go pod adresem `https://<konto>.github.io/<repozytorium>/`.
Nie ma tam serwera, bazy ani Pythona: strona to wygenerowany z góry zrzut. Dlatego
nie ma wyszukiwania w treści (jest tylko filtr po tytułach) i dlatego wszystkie linki
są względne. Limity: strona do ok. 1 GB, pliki wydań (Releases) do 2 GB.

## Układ plików

```
llms.txt                       krótki opis i mapa plików, od niego zaczyna model
DANE.md, LICENSE, schema.json  warunki użycia i znaczenie kluczy
indeks/akty.json               wszystkie akty, każdy z ścieżkami swoich plików
indeks/akty-<rok>.json         to samo, podzielone według roku
indeks/wersje.json             wersje każdego aktu i różnice między nimi
akty/<publikator>/<rok>/<poz>/
    akt.md  akt.json  jednostki.jsonl      tekst, którego akt używa teraz
    wersje/<n>.md  <n>.jsonl               starsze teksty ujednolicone
    roznice/<od>_<do>.md  .json  .html     co zmieniło się między sąsiednimi wersjami
index.html, podglad.css        strona podglądu (po `--podglad`)
```

Pliki aktu są te same co w `eksport ai` (`akt.json`, `jednostki.jsonl`, `tekst.md` →
tutaj `akt.md`); dochodzą indeksy, wersje i różnice.

**Wersja** to kolejny tekst ujednolicony opublikowany przez źródło, w kolejności, w jakiej
program go zobaczył. Różnica jest liczona między dwoma takimi tekstami, według
identyfikatora jednostki; jednostka, której publikator zmienił numer, wygląda jak
usunięta i dodana. To nie jest wykładnia prawa. Każdy plik powtarza zastrzeżenie, że
tekst nie ma mocy urzędowej i może zawierać błędy odczytu.

## Polecenia

```bash
python -m polish_law_toolkit dane budowa --lista dane/akty.txt --do dane-statyczne --podglad
python -m polish_law_toolkit dane budowa "Dz.U. 1992 nr 21 poz. 86" --bez-wersji
python -m polish_law_toolkit dane podglad dane-statyczne     # same strony HTML, bez bazy
python -m polish_law_toolkit dane mcp --zrodlo dane-statyczne   # serwer MCP
```

`--adres-bazowy URL` robi linki w `llms.txt` bezwzględne (przydatne, gdy plik czyta model,
który nie zna adresu strony). Akty z `--lista` to plik z jednym aktem w linii; `#` zaczyna komentarz.

## Serwer MCP

Czyta pliki z katalogu (klon repozytorium z danymi) albo spod adresu URL (Pages lub
`raw.githubusercontent.com/...`). Nie ma żadnych zależności poza tym pakietem. Dopisz go klientowi MCP, np.:

```json
{ "mcpServers": { "polskie-ustawy": {
    "command": "python",
    "args": ["-m", "polish_law_toolkit", "dane", "mcp", "--zrodlo", "https://konto.github.io/repozytorium"] } } }
```

Narzędzia: `lista_aktow` (wyszukanie po słowach tytułu), `pobierz_akt`, `pobierz_jednostke`
(np. `art. 4 ust. 2` z podrzędnymi), `szukaj_w_akcie` (fraza w jednym akcie),
`wersje_aktu`, `roznice`. Wyszukiwanie jest proste: tytuły z indeksu i przeszukanie
jednostek jednego aktu. Pełnotekstowego indeksu całej bazy tu nie ma.

## Automatyzacja

Główne repozytorium nie ma workflowów GitHub Actions: odświeżanie danych i budowę podglądu
uruchamia się ręcznie komendami `dane budowa` i `dane podglad` (albo w osobnym repozytorium
danych, jeśli kiedyś powstanie).

## Licencje

Kod modułu: Apache 2.0 (plik `LICENSE` w module). Akty normatywne nie są przedmiotem
prawa autorskiego (art. 4 pkt 1 ustawy o prawie autorskim i prawach pokrewnych); układ,
znaczniki zmian, indeksy i różnice to opracowanie programu, udostępnione na Apache 2.0.
Wiążący jest tekst z dziennika urzędowego. Generator kopiuje `LICENSE` i `DANE.md` do katalogu danych.
