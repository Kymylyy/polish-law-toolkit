# Jak napisać moduł

Moduł to katalog w `polish_law_toolkit/modules/`, który dokłada funkcję do rdzenia, a rdzeń
nie zna go z nazwy. Ten poradnik opisuje mechanizm, nie żaden z istniejących
modułów: na jego podstawie dodasz moduł o nazwie `example`.

## Czym jest moduł

* **Znajdowany po katalogu.** Moduł jest, jeśli istnieje
  `polish_law_toolkit/modules/<nazwa>/module.py`. Usunięcie katalogu zmniejsza instalację,
  nic poza tym się nie zmienia.
* **Zainstalowany, aktualny, aktywny.** Trzy osobne fakty. *Zainstalowany*: jego
  historia schematu ma tabelę wersji w bazie. *Aktualny*: ta tabela trzyma głowę
  historii, którą niesie kod. *Aktywny*: mówi o tym jego wiersz w `app_modules`.
  Zmieniają to panel modułów (Ustawienia → Moduły) i `python -m polish_law_toolkit moduly`.
* **Zależność w jedną stronę.** Rdzeń nigdy nie importuje modułu. Moduł może
  importować rdzeń, a inny moduł tylko wtedy, gdy go zadeklaruje (niżej).
* **Awarie zostają lokalne.** Moduł, który się nie importuje albo nazywa się inaczej
  niż jego katalog, `moduly lista` pokazuje jako uszkodzony i pomija; reszta działa.

## Układ katalogu

```
polish_law_toolkit/modules/example/
  module.py          # deskryptor: `MODULE = Module(...)`
  __init__.py
  migrations/
    env.py           # trzy linie, zob. niżej
    versions/e0001_start.py
  web/               # routery i szablony
  tests/             # własne testy modułu
  README.md          # komendy, etapy, tabele, ręczne kontrole
```

## 1. Deskryptor

`module.py` trzyma jeden obiekt `Module` (każde pole opisuje
`polish_law_toolkit/modules/__init__.py`):

```python
from polish_law_toolkit.modules import Module

MODULE = Module(
    name="example",                      # równa się katalogowi
    label="Przykład",                    # nazwa w interfejsie, po polsku
    description="Jedno zdanie do panelu modułów.",
    requires=(),                         # moduły, bez których nie działa
    enhances=(),                         # moduły, z którymi się łączy, gdy są
    tables=("example_items",),           # co zabierze „usuń dane modułu”
    routers=((60, "polish_law_toolkit.modules.example.web.pages"),),
    jobs=("polish_law_toolkit.modules.example.jobs:JOBS",),
    cli=("polish_law_toolkit.modules.example.cli:register",),
)
```

Wszystko za `tables` to krotki napisów `"pakiet.moduł:atrybut"`, rozwiązywane
leniwie, gdy rdzeń pierwszy raz ich potrzebuje. Pusta krotka to zwykły przypadek:
deklarujesz tylko to, co moduł ma. Pola grupują się tak:

| chcesz dodać | pole |
|---|---|
| strony | `routers` `(kolejność, moduł)`, każdy z `router(deps) -> APIRouter`; do nawigacji `areas`, `tools`, `settings_pages`, `task_tabs` (zakładka obszaru „Zadania” dla pracy, którą się uruchamia i obserwuje: `(kolejność, ścieżka, nazwa)`, między „Automatami” (20) a „Rytmem i limitami” (90)) (starsze `home`, `header_links` i `area_prefixes` działają jeszcze w tej wersji) |
| zapytania do bazy | `db_mixins`: klasy, z których składa się `Database` |
| prace w tle | `jobs`, `job_api`, `aftermath`, `after_import`, `no_follow_up`, `shared_jobs` |
| komendy | `cli`: funkcje `register(sub)` dodające podkomendy |
| ustawienia | `settings`: dataclassy dołączane do `config.Settings` |
| etapy importu i kontroli | `import_stages`, `import_epilogue`, `reprocess_stages`, `provenance_stages`, `fileless_checks`, `soft_checks` |
| treść na stronach rdzenia | `fragments` `(miejsce, szablon)`; `text_extras`, `state_extras`, `check_page_extras` dla kontekstu |
| nazwy własnych prac | `vocabulary`: same dane, żeby przebieg zapisany przy włączonym module miał nazwę także po jego wyłączeniu |
| praca przy starcie serwera | `on_startup`, `stop_threads`, `request_observers` |
| kto w ogóle wchodzi | `request_gates`: funkcje `(app, deps, settings)`, które dokładają middleware przed całą aplikacją (logowanie); rdzeń zna zalogowaną osobę tylko z `web/person.py` |
| harmonogram | `schedules`: plany (`plans.spec.Plan`) widoczne na `/harmonogram`; `schedules_fetching`, gdy moduł sam pilnuje świeżości dokumentów |

Reguły, które oszczędzają popołudnie:

* **Nazywaj tylko to, co twoje.** Kod, szablony i SQL modułu wspominają tylko jego
  tabele. Testy granic (`tests/test_module_boundaries.py`) padają na imporcie,
  nazwie tabeli w SQL-u albo metodzie `Database` modułu, którego nie zadeklarowałeś.
* **`requires` a `enhances`.** `requires`: moduł jest bezużyteczny bez drugiego i nie da się
  go włączyć, gdy tamten jest wyłączony. `enhances`: moduł jest cały bez drugiego, a
  łączenie robi *własnym kodem*, gdy drugi jest. Oba ustalają kolejność w rejestrze:
  moduł idzie po tym, co wymaga albo z czym współpracuje.
* **`base=True`** czyni schemat częścią świeżego `migrate`. Zostaw wyłączone: moduły
  opcjonalne instaluje się z panelu albo `moduly zainstaluj <nazwa>`.

## 2. Schemat

Każda część ma własną historię Alembica i własną tabelę wersji
(`alembic_version_<nazwa>`), więc kopia kodu bez twojego modułu nadal się migruje.
Nie ruszaj historii rdzenia i nie dodawaj klucza obcego z tabel rdzenia do swoich;
twoje mogą odwoływać się do rdzenia.

`migrations/env.py`:

```python
from alembic import context
from polish_law_toolkit.db.schema import run_env

run_env(context, part="example")
```

`migrations/versions/e0001_start.py` to ręczny SQL przez `op.execute`:

```python
revision = "e0001"
down_revision = None
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.execute("CREATE TABLE example_items (id bigserial PRIMARY KEY, ...)")

def downgrade() -> None:
    op.execute("DROP TABLE example_items")
```

* Identyfikatory rewizji zaczynają się od litery modułu i rosną. Zmiana schematu to
  **nowa rewizja**, nigdy edycja zastosowanej. Dwie głowy w jednej historii to błąd
  testu `test_every_history_of_the_schema_has_exactly_one_head`.
* Moduł, który niczego nie przechowuje, i tak ma pierwszą, pustą rewizję: dzięki niej
  da się go zainstalować.
* Każda tabela tworzona przez historię musi być w `tables`, a `downgrade` cofa `upgrade`.
* Moduł, który potrzebuje kolumny w tabeli rdzenia, deklaruje ją w `placement_columns`
  (dla zapisanych tekstów), zamiast dodawać ją z zewnątrz.
* Zapytania to surowy SQL z placeholderami `%s` przez `db.conn`. `Conn` zachowuje się jak
  `sqlite3`: transakcja otwiera się przy pierwszym zapisie, `with db.conn:` robi commit
  albo rollback i nie zamyka połączenia; po błędnym zapytaniu zrób rollback, zanim
  użyjesz połączenia znowu.

## 3. Strony, zadania i komendy

* **Router.** `router(deps)` dostaje `deps.settings`, `deps.templates`, `deps.get_db`.
  Bazę otwieraj przez `with get_db() as db:`. Strony nieaktywnego modułu odpowiadają
  przez bramkę modułów (`web/gate.py`) czytelnym komunikatem; sam go nie piszesz.
* **Szablony** leżą w `web/templates/` modułu i są szukane po nazwie; nazywaj je inaczej
  niż szablony rdzenia.
* **Komunikaty.** Błędu, ostrzeżenia, potwierdzenia ani informacji nie wypisuj w szablonie
  własnym `<p class="err">`: karta na samej górze każdej strony (`web/komunikaty.py`) pokazuje je
  jednakowo i raz. Strona tylko *mówi*: przekierowanie po kliknięciu niesie `?blad=…`,
  `?ostrzezenie=…`, `?zapisano=…` albo `?info=…` (`?zapisano=1` znaczy „Zapisano.”), a strona
  renderowana wprost podaje te same nazwy w kontekście albo listę `komunikaty_strony` par
  `(poziom, tekst)`. Akcję, której wyjątków nie przewidujesz, owiń w `komunikaty.reporting(...)`,
  żeby zamiast błędu 500 człowiek zobaczył „Nie udało się: …”.
* **Zadania.** Zadanie to nazwa i fabryka budująca funkcję, którą uruchamia worker.
  Praca, która może trwać, idzie przez kolejkę, nie przez żądanie. Zadanie albo komenda
  modułu wyłączonego lub niezainstalowanego jest odrzucane od razu.
* **Komendy.** `register(sub)` dodaje podkomendy; komenda należy do modułu, którego `cli`
  ją rejestruje, i jest odrzucana ze wskazaniem na `moduly`, gdy moduł nie jest aktywny.

* **Harmonogram.** Własnego wątku z zegarem nie uruchamiaj. Praca, która rusza sama,
  ręcznie albo jako następstwo innej, jest *planem*: `Plan(key, title, detail, mode, state,
  tick, start, cyclable, link, ...)` z `polish_law_toolkit.plans.spec`, ogłoszonym w
  `Module.schedules`. `mode` to `AUTO`, `MANUAL` albo `AFTER`; `state(db, settings)` mówi,
  na czym plan stoi (i dlaczego nie rusza); `tick(settings)` dla planu `AUTO` mówi, czy przebieg
  jest należny (jedyny wątek rdzenia pyta co najwyżej co `every_s`); `start(settings, manual)`
  zajmuje i uruchamia jeden przebieg (`manual` to kliknięcie człowieka, które pomija okno godzin).
  Ustaw `cyclable=True` tylko dla pracy, którą bezpiecznie powtarzać bez nadzoru: wtedy człowiek
  może na `/harmonogram` dodać do niej cykl w stylu cron.

## 4. Dokładanie do stron innego modułu

Nie importuj wnętrza cudzego modułu. Użyj punktów rozszerzeń
(`polish_law_toolkit/modules/hooks.py`).

**Właściciel** ogłasza, co wolno dodać:

```python
hook_points=(("summary", "data", "polish_law_toolkit.modules.owner.hooks"),)
```

i trzyma kontrakt (same dataclassy, bez importów z pakietu) w swoim `hooks.py`.

**Wkładający** deklaruje, co dokłada, mając właściciela w `requires` albo `enhances`:

```python
contributes=(("owner.summary", "polish_law_toolkit.modules.example.hooks:summary"),)
```

Trzy rodzaje punktów, adresowanych `<właściciel>.<nazwa>`:

* **data**: właściciel woła `hooks.gather(punkt, db, podmioty)`; wkład dostaje **listę**
  podmiotów i odpowiada słownikiem dla wszystkich naraz, jednym zapytaniem na moduł,
  nigdy jednym na podmiot. Rekordy niosą tekst `plain` dla eksportów, które nie rysują
  znaczników.
* **slot**: właściciel pisze `{{ slot('właściciel.miejsce') }}`; wkładem jest nazwa
  szablonu wkładającego.
* **event**: właściciel woła `hooks.notify(punkt, **dane)`.

Brak właściciela albo wkładającego to zwykły stan (nic się nie ładuje). Wkład, który
rzuci wyjątek, jest pominięty i nazwany na stronie; nigdy nie przewraca strony. Wkład
czyta bazę i nic poza nią: render strony nie może czekać na usługę. Nie importuj
właściciela na górze pliku wkładającego: kopia kodu bez właściciela musi nadal ten plik
wczytać, więc kontrakt importuj wewnątrz funkcji.

Reszta tego, co wystawia rdzeń (`fragments`, `text_extras`, …), służy do dokładania do
stron **rdzenia**. Gdy każdy moduł ma móc o coś zapytać, nie wiedząc, kto odpowie, użyj
pola usługi, np. `favorites`, i odpowiadającej mu funkcji w `polish_law_toolkit.modules`.

## 5. Testy

* Testy modułu leżą w `polish_law_toolkit/modules/<nazwa>/tests/`, nie w `tests/`. Nazwy plików nie
  mogą powtarzać nazw z `tests/` (pytest importuje po samej nazwie). Fixtury wspólne z
  testami rdzenia importuj stamtąd (`from test_web import client`); fixtury autouse modułu
  to `plugin_*.py`.
* Nazwy testów to zdania opisujące zachowanie. Testy wymagają PostgreSQL
  (`POLISH_LAW_TOOLKIT_TEST_DATABASE_URL`), a internetu nie. `Database` otwieraj przez `with`.
* Test, który startuje prawdziwy proces potomny, dostaje marker `slow`.
* Po teście na każdy z przypadków: moduł jest, modułu nie ma (`POLISH_LAW_TOOLKIT_MODULY` zawęża to,
  co jest wykrywane), wkład, który rzuca, oraz `downgrade` schematu.
* Marker części (`core`, `<nazwa>`) test dostaje sam z położenia pliku. Nowy moduł wpisujesz
  do tabeli, z której czytają testy granic (`tests/helpers/parts.py`: jego pliki,
  zależności i tabele).

## 6. Publikacja

O tym, czy moduł trafia do publicznego drzewa, decyduje się przy jego budowaniu
(`python -m polish_law_toolkit publikacja KATALOG --bez <nazwa>`), nie w deskryptorze. Moduł, który
wolno pominąć, nie może być nazwany przez nic, co zostaje: żadnego importu, szablonu, SQL-a
ani słowa w komentarzu publicznego pliku. Zbudowaną kopię sprawdza test
`test_a_copy_without_the_private_modules_names_them_nowhere`; przy zmianach granicy
uruchom `tests/test_publication.py`.

## Lista kontrolna

1. `module.py` z `MODULE`; nazwa równa katalogowi.
2. `migrations/env.py` i pierwsza rewizja; `tables` wypełnione.
3. Strony, zadania, komendy, jeśli potrzebne; nic nie importowane z modułu, którego nie zadeklarowano.
4. Wkłady do cudzych stron przez `contributes`, importy wewnątrz funkcji.
5. Testy w `tests/` modułu; tabela granic zaktualizowana.
6. `README.md` modułu: komendy, etapy, tabele, ręczne kontrole.
7. `python -m polish_law_toolkit moduly lista` go pokazuje; `moduly zainstaluj example` migruje.


## Miejsce w pasku u góry

Moduł sam mówi, gdzie stoi w pasku. Rdzeń tylko układa to, co dostał, i nie zna
nazw modułów.

- `Area(order, path, key, label, title, prefixes, group, accent, badge)` to miejsce,
  w którym się czyta prawo: jedna pigułka w pasku. Obszary kilku modułów z tą samą
  `group` (`(klucz, napis)`) są jedną pigułką, która prowadzi do obszaru o najniższym
  `order` i świeci się na stronach każdego z nich. `prefixes` to ścieżki stron obszaru,
  `accent` to cztery kolory `#rrggbb` (akcent i tło w jasnym motywie, potem w ciemnym),
  a `badge` to `"pakiet.moduł:funkcja"`, `funkcja(status) -> [(tekst, podpowiedź)]`,
  dla liczników przy pigułce.
- `Tool(order, path, label, title, prefixes, area)` to pozycja menu „Narzędzia”:
  coś, co pobiera, eksportuje albo udostępnia dane. Menu jest takie samo na każdej
  stronie. `area` podaje się tylko wtedy, gdy strony narzędzia pracują na stronach
  jednego obszaru i mają nosić jego barwę.

Bez żadnego modułu pasek nie ma ani pigułek, ani menu.
