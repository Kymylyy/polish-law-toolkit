# Eksport tekstów ujednoliconych dla AI

Moduł `eksport` zapisuje teksty ujednolicone, które program już ma w bazie, w
postaci łatwej do przetwarzania maszynowego i do wklejenia modelowi: każda
jednostka redakcyjna (artykuł, ustęp, punkt, litera) jest osobnym rekordem z
własnym pełnym cytatem i wskazaniem rodzica. Moduł niczego nie pobiera z sieci
i nie ma własnych tabel; czyta to, co zapisał moduł `unified`.

## Polecenie

```bash
python -m polish_law_toolkit eksport ai                          # wszystkie akty z tekstem ujednoliconym
python -m polish_law_toolkit eksport ai "Dz.U. 1992 nr 21 poz. 86"   # wybrane akty
python -m polish_law_toolkit eksport ai --ulubione --do ./dla-ai     # tylko ulubione, do wskazanego katalogu
python -m polish_law_toolkit eksport ai --format jsonl               # tylko JSONL (domyślnie jsonl,md)
```

Archiwum ZIP, takie jak z strony „Eksport dla AI” w menu, składa `python -m polish_law_toolkit eksport zamow [--ulubione] [--format jsonl]`
(kod 2, gdy taki przebieg już trwa), a `eksport stan` pokazuje zamówione archiwa.

Domyślny katalog to `eksporty/ai` w katalogu danych. Akty zapisują się po kolei,
jeden po drugim, więc zużycie pamięci zależy od największego aktu, nie od liczby
aktów. Akt, którego nie da się zapisać, trafia do `nieudane` w manifeście i nie
zatrzymuje reszty.

## Co powstaje

```
manifest.json            schemat, czas, formaty, lista aktów (jedna pozycja na akt)
akty.jsonl               te same pozycje, po jednej w wierszu
DU-1992-86/akt.json      metadane aktu, skąd pochodzi tekst, przypisy, noty na marginesie
DU-1992-86/jednostki.jsonl   jednostki redakcyjne, jedna w wierszu
DU-1992-86/tekst.md      cały akt jako Markdown
DU-1992-86/tekst-pierwotny.md, tekst-jednolity-<data>.md   pozostałe teksty aktu, jeśli program je ma
```

Nazwa katalogu to adres ELI z `/` zamienionym na `-`.

## Rekord jednostki

Klucze są polskie i bez znaków diakrytycznych. Dodanie klucza nie zmienia numeru
`schemat`; zmiana nazwy lub znaczenia klucza go podnosi.

| klucz | znaczenie |
|---|---|
| `id` | stały adres jednostki: `DU/1992/86#art_4-1/ust_2` |
| `rodzic` | `id` jednostki nadrzędnej albo `null` |
| `typ` | `article`, `paragraph`, `point`, `letter`, `tiret`, `chapter`, `annex`, `interlude` itd. |
| `numer`, `etykieta` | numer jednostki (`4¹`) i jak jest drukowany (`Art. 4¹.`, `3)`) |
| `cytat` | pełny cytat: `art. 4¹ ust. 2 pkt 3` |
| `naglowek` | tytuł jednostki systematyzującej (rozdział, dział) |
| `wprowadzenie`, `tresc`, `czesc_wspolna` | słowa jednostki: wprowadzenie do wyliczenia, treść, część wspólna po wyliczeniu |
| `tekst` | te trzy pola razem; własne słowa jednostki bez jej dzieci |
| `status` | `in_force`, `repealed` (akt drukuje „uchylony”), `removed` |
| `brzmienie` | `obowiazujace`, `traci_moc` albo `wejdzie_w_zycie` (niżej) |
| `zmiana` | jedno zdanie o zmianie i jej dacie, jeśli jednostka ma zapowiedziane zmiany |
| `zmienione_slowa` | `true`, gdy zmieniają się tylko słowa w nawiasach wewnątrz jednostki |
| `poziom`, `kolejnosc` | głębokość w drzewie i miejsce w akcie |
| `strony`, `przypisy` | strony PDF `[od, do]` i numery przypisów (treść w `akt.json`) |

## Brzmienie obecne i przyszłe

Kancelaria Sejmu drukuje w tekście ujednoliconym brzmienie, które przestanie
obowiązywać, w nawiasach `[ ]`, a to, które dopiero wejdzie w życie, w `< >`.
Eksport zachowuje to tak samo jak plik `plain.html` z eksportu jednego aktu:

* słowa zostają w nawiasach, jak w druku, więc tekst czyta się poprawnie nawet bez
  żadnego oznaczenia;
* jednostka drukowana dwa razy (stare i nowe brzmienie) to **dwa rekordy** o tym samym
  cytacie, z `brzmienie` równym `traci_moc` i `wejdzie_w_zycie`; identyfikator
  nowego kończy się `@wejdzie_w_zycie`;
* w `tekst.md` brzmienie tracące moc jest przekreślone (`~~[stare]~~`), nowe
  pogrubione (`**<nowe>**`), a przed jednostką stoi wiersz kursywą
  (`*Zmiana od 26.12.2026 r. (Dz. U. 2026 poz. 846): nowe brzmienie ust. 1 w art. 1*`).

Program, który chce tekst obowiązujący dziś, bierze rekordy z `brzmienie` równym
`obowiazujace` albo `traci_moc`. Dla stanu po wejściu zmian: `obowiazujace` i
`wejdzie_w_zycie`.

## API

Gdy jest moduł `api` (`docs-public/api.md`), to samo jest pod `/api/eksport`:
`GET /api/eksport` (akty), `GET /api/eksport/{wydawca}/{rok}/{pozycja}` (`akt.json`),
`…/jednostki` (JSONL), `…/tekst` (Markdown, `?download=true` daje załącznik),
`POST /api/eksport/archiwa` z `{"ulubione": false, "format": "jsonl,md"}` (zamówienie,
202 albo 200, gdy taki przebieg już trwa), `GET …/archiwa`, `GET …/archiwa/{id}` (stan),
`GET …/archiwa/{id}/plik` (ZIP) i `DELETE …/archiwa/{id}`.

## Uwaga prawna

Tekst ujednolicony nie ma mocy urzędowej; wiążący jest tekst ogłoszony w
dzienniku urzędowym. Eksport powstaje z odczytu pliku PDF i może zawierać błędy,
co mówi pole `uwaga` w `manifest.json` i `akt.json`. Kod jest na licencji Apache 2.0.
