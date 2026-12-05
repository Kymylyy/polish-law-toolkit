# polish-law-toolkit

**Program do pobierania i ekstrakcji danych o polskim prawie.**
*A tool for downloading and extracting structured data on Polish law.*

Pobiera akty z oficjalnego [API ELI Sejmu](https://api.sejm.gov.pl/eli_pl.html),
wydobywa z nich tekst i strukturę (artykuł, ustęp, punkt, litera), zapisuje
w bazie PostgreSQL i eksportuje do dalszego przetwarzania. Ma też interfejs
do czytania i kontroli wyniku.

```
źródło (API ELI, PDF)  →  pobieranie  →  ekstrakcja  →  baza PostgreSQL  →  eksport
                                         (jednostki      (wyszukiwanie,     (HTML, JSONL,
                                          redakcyjne,     kontrola,          Markdown dla
                                          kontrola)       czytanie)          programów i AI)
```

> **Bez mocy urzędowej.** To narzędzie do czytania i przetwarzania, nie źródło
> prawa. Tekst aktu program odczytuje z pliku PDF tekstu ujednoliconego i może
> się pomylić. Wiążące są wyłącznie teksty ogłoszone w Dzienniku Ustaw i
> Monitorze Polskim. Kontrolę odczytu wykonuje program, ale o tym, czy
> wynik jest wierny, rozstrzyga człowiek porównujący go z PDF-em.

## Do czego to służy

To narzędzie dla tych, którzy chcą mieć polskie prawo jako dane, a nie jako PDF-y:
badaczy, programistów, twórców narzędzi prawniczych i modeli językowych.

Kancelaria Sejmu publikuje tekst ujednolicony ustawy (aktualne brzmienie ze
wszystkimi zmianami) wyłącznie jako PDF. Z PDF-a trudno cytować, szukać i
przetwarzać. `polish_law_toolkit`:

* pobiera akt i jego tekst ujednolicony z API ELI,
* czyta PDF i dzieli tekst na jednostki redakcyjne według zasad techniki
  prawodawczej (część, księga, tytuł, dział, rozdział, oddział, artykuł,
  paragraf, ustęp, punkt, litera, tiret),
* sprawdza, czy odczyt jest wierny: pokazuje każdą różnicę względem PDF-a obok
  oryginału i niczego nie ukrywa,
* co kilkanaście godzin sprawdza u źródła, czy Kancelaria nie opublikowała
  nowszego tekstu, i archiwizuje każdy pobrany PDF,
* serwuje stronę do czytania aktu, wyszukiwania w przepisach i przeglądania
  tego, co wymaga uwagi.

Cytat każdej jednostki jest pełny i jednoznaczny, np. `art. 1 ust. 3 pkt 1a lit. b`.

## Szybki start

Potrzebujesz Pythona 3.11 lub nowszego i PostgreSQL (baza i rola: niżej).

```bash
pip install -r requirements.txt
cp .env.example .env                          # uzupełnij adres bazy
python -m polish_law_toolkit migrate                    # zakłada schemat bazy
python -m polish_law_toolkit import "Dz.U. 1992 nr 21 poz. 86"   # ustawa o CIT
python -m polish_law_toolkit serve                      # http://127.0.0.1:8000
```

### Baza danych

Raz, ręcznie, załóż rolę z prawem tworzenia baz (testy tworzą własne) i dwie
bazy. Sortowanie `C` daje stabilny porządek `ORDER BY`, a ustawienia
znakowe decydują o tym, jak `lower()` składa polskie litery i jak wyszukiwanie
dzieli słowa, więc podaj polskie (`pl_PL.UTF-8` w Linuksie,
`Polish_Poland.1250` w Windows):

```sql
CREATE ROLE sejm LOGIN CREATEDB PASSWORD '...';
CREATE DATABASE sejm      OWNER sejm TEMPLATE template0 ENCODING 'UTF8'
    LC_COLLATE 'C' LC_CTYPE 'pl_PL.UTF-8';
CREATE DATABASE sejm_test OWNER sejm TEMPLATE template0 ENCODING 'UTF8'
    LC_COLLATE 'C' LC_CTYPE 'pl_PL.UTF-8';
```

Adresy trafiają do pliku `.env` (jest ignorowany przez git):

```
POLISH_LAW_TOOLKIT_DATABASE_URL=postgresql+psycopg://sejm:HASLO@127.0.0.1:5432/sejm
POLISH_LAW_TOOLKIT_TEST_DATABASE_URL=postgresql+psycopg://sejm:HASLO@127.0.0.1:5432/sejm_test
```

Kiedy polecenie kończy się komunikatem „Nie można połączyć się z bazą”, zwykle
nie działa serwer PostgreSQL, a nie adres jest zły.

## Najczęstsze polecenia

```bash
python -m polish_law_toolkit find "podatek"                  # szukaj aktów w API ELI
python -m polish_law_toolkit import "Dz.U. 1992 nr 21 poz. 86"   # pobierz i przetwórz akt
python -m polish_law_toolkit list                            # co jest w bazie
python -m polish_law_toolkit search "stawka podatku"         # wyszukiwanie w przepisach
python -m polish_law_toolkit show "Dz.U. 1992 nr 21 poz. 86" # akt albo jego gałąź
python -m polish_law_toolkit verify                          # ponowna kontrola odczytu
python -m polish_law_toolkit ujednolicone sprawdz            # czy u źródła jest nowszy tekst
python -m polish_law_toolkit export DU/1992/86 --zip         # akt jako statyczny HTML
python -m polish_law_toolkit kopia                           # kopia bazy (pg_dump)
python -m polish_law_toolkit --help                          # wszystkie polecenia
```

Opis każdego polecenia, etapów importu i działania odczytu PDF-a jest w
[referencji technicznej](docs-public/referencja.md) (po angielsku). Jak program czyta akt,
co sprawdza i co poprawia sam, opisuje [osobny dokument](docs-public/teksty-ujednolicone.md).

## Interfejs

`python -m polish_law_toolkit serve` uruchamia stronę pod adresem `http://127.0.0.1:8000`:

* **Teksty ujednolicone** — bieżący tekst każdego aktu i lista plików PDF, które
  źródło opublikowało,
* **akt na jednej stronie** ze spisem treści i odnośnikami do jednostek,
* **Stan i działania** — co program ma z aktu, czego brakuje i jeden przycisk,
  który pobiera albo odtwarza daną część,
* **Do przejrzenia** — kolejki rzeczy wymagających człowieka,
* **Kontrola** — każda różnica względem PDF-a obok oryginału, z możliwością
  zatwierdzania i poprawiania odczytu,
* **wyszukiwarka** po przepisach i **kolejka zadań** pobierania,
* **Ustawienia** — moduły, kopie bazy, pamięć.

## Eksport

* `export` zapisuje akt razem z kontrolą jako statyczny HTML do przeglądania
  bez serwera.
* `eksport ai` (moduł `eksport`) zapisuje teksty ujednolicone jako JSONL,
  Markdown i manifest: jednostka redakcyjna to jeden rekord z pełnym cytatem
  i wskazaniem jednostki nadrzędnej, gotowy do przetwarzania maszynowego albo
  do wklejenia modelowi językowemu ([opis formatu](docs-public/eksport-dla-ai.md)).
* `/api` (moduł `api`) udostępnia akty, wyszukiwanie i eksport innym programom
  po HTTP; spis tras jest pod `/api` ([opis](docs-public/api.md)).

## Moduły

Program to rdzeń i moduły. Rdzeń odczytuje PDF do jednostek redakcyjnych,
zapisuje je, kontroluje i serwuje. Moduł dokłada własną funkcję: tabele, strony,
polecenia i etapy importu, i mieszka w jednym katalogu pod `polish_law_toolkit/modules/`.
Rdzeń nie zna modułów z nazwy: pyta rejestr, co jest w katalogu, więc instalacja
bez któregoś modułu po prostu go nie ma, bez błędu i bez pustych stron.

W podstawowej instalacji działa moduł **unified** (tekst ujednolicony tak, jak
serwuje go źródło: sprawdzany według harmonogramu i archiwizowany). Pozostałe
moduły instaluje się świadomie:

```bash
python -m polish_law_toolkit moduly lista
python -m polish_law_toolkit moduly zainstaluj <nazwa>
python -m polish_law_toolkit moduly wlacz <nazwa>
python -m polish_law_toolkit moduly wylacz <nazwa>      # schemat i dane zostają
```

To samo robi panel w Ustawienia → Moduły. Każda zmiana schematu poprzedza kopia
bazy. Jak napisać własny moduł, opisuje [poradnik](docs-public/pisanie-modulow.md).

## Znane ograniczenia

* **Załączniki nie są rozbijane.** To najczęściej tabele, nie proza; każdy
  „Załącznik nr N” jest jedną jednostką z zachowanymi podziałami wierszy.
* **Noty na marginesie są przybliżone.** Kancelaria drukuje w wąskiej kolumnie
  uwagi o zmianach, które jeszcze nie weszły w życie. Program je odczytuje,
  ale kolejność wierszy bywa niedokładna, gdy dwie kolumny leżą obok siebie.
* **Kodeksy dają tysiące rutynowych różnic**, głównie przez indeksy górne
  (`[1]` w PDF-ie, `¹` w bazie). Zatwierdza się je rodzajami, nie pojedynczo.
* **Jeden podział wiersza na tysiąc bywa niejednoznaczny**, zwłaszcza łącznik
  na końcu wiersza (`po-uczeniem`).
* **Skład źródła bywa błędny**, np. brak spacji po numerze ustępu. Parser to
  toleruje, ale takie usterki znajduje się czytając wynik.
* **HTML starszych aktów jest odrzucany, nie importowany po cichu**, bo niesie
  tekst pierwotny, a nie obowiązujący.

## Testy

```bash
python -m pytest                  # cała suita
python -m pytest -m "not slow"    # bez testów uruchamiających procesy potomne
```

Suita nie korzysta z internetu, ale wymaga lokalnego PostgreSQL:
`POLISH_LAW_TOOLKIT_TEST_DATABASE_URL` wskazuje serwer, a każdy przebieg tworzy na nim
własną bazę i usuwa ją po sobie. Brak adresu jest błędem, nie pominięciem.
Oczekiwania co do struktury są sprawdzane na prawdziwym brzmieniu przepisów
trzech aktów zbudowanych bardzo różnie: ustawy o CIT, ustawy o VAT i Kodeksu
postępowania cywilnego. Fragmenty ich PDF-ów leżą w `tests/fixtures/`.

## Licencje i źródło danych

Licencja jest przypisana do **modułu**, nie do całego repozytorium (zob. [COPYRIGHTS.md](COPYRIGHTS.md)):

| część | licencja |
| --- | --- |
| rdzeń | [Apache 2.0](LICENSE) |
| `unified`, teksty ujednolicone | [Apache 2.0](LICENSE) |
| `eksport`, eksport dla AI | [Apache 2.0](LICENSE) |
| `api`, spis usług API | [Apache 2.0](LICENSE) |

Informacja o autorstwie, którą Apache 2.0 każe zachować, jest w pliku [NOTICE](NOTICE). Moduły spoza tego
repozytorium, jeśli ktoś je do programu dołoży, mają własne licencje. Licencje obejmują kod. Nie obejmują tekstów aktów prawnych,
które program pobiera ani które leżą w `tests/fixtures/` jako fragmenty: akty
prawne i inne urzędowe dokumenty nie podlegają prawu autorskiemu (art. 4 pkt 2
ustawy o prawie autorskim i prawach pokrewnych). Dane pochodzą z API ELI Sejmu
Rzeczypospolitej Polskiej i podlegają regulaminowi tej usługi.
