# Prawa autorskie i licencje

© 2026 Mikołaj Kondej, Poznań.

Licencja jest przypisana do **modułu**, nie do całego repozytorium. Aplikacja wypisuje, który moduł z tych, które
w danej instalacji działają, jest na jakiej licencji (stopka i strona „Objaśnienia”, sekcja „Licencje oprogramowania”).

| część | licencja |
| --- | --- |
| rdzeń (`polish_law_toolkit/`, poza katalogiem `modules/`) | Apache 2.0 |
| `modules/unified` (teksty ujednolicone) | Apache 2.0 |
| `modules/eksport` (eksport dla AI) | Apache 2.0 |
| `modules/api` (spis usług API) | Apache 2.0 |
| `modules/harvest` (pobieranie masowe) | Apache 2.0 |

Każdy moduł ma też własny plik `LICENSE` w swoim katalogu, a stopka każdej strony i strona `/licencje` pokazują licencję rdzenia i
każdego działającego modułu osobno.

Pełny tekst licencji: [LICENSE](LICENSE); informacja wymagana przez jej punkt 4(d): [NOTICE](NOTICE).

Apache 2.0 pozwala używać, zmieniać i rozpowszechniać kod, także w produktach komercyjnych, pod warunkiem zachowania
informacji o autorstwie (NOTICE) i oznaczenia zmian. Oprogramowanie jest dostarczane bez gwarancji.

Moduły, których w tym repozytorium nie ma, nie są objęte żadną z tych licencji: do nich autor zastrzega wszelkie prawa.

Licencje **nie obejmują tekstów aktów prawnych** ani fragmentów PDF-ów w `tests/fixtures/`: akty prawne i inne
urzędowe dokumenty nie podlegają prawu autorskiemu (art. 4 pkt 2 ustawy o prawie autorskim i prawach pokrewnych). Dane
pochodzą z API ELI Sejmu i podlegają regulaminowi tej usługi.
