# API HTTP

Moduł `api` zbiera w jednym miejscu to, co program udostępnia innym programom po
HTTP, i opisuje to w spisie. Sam nie ma danych: montuje **usługi**, które zgłaszają
inne moduły, pod adresem `/api/<usługa>`.

## Spis

`GET /api` zwraca JSON: usługi (`uslugi`), a w każdej jej trasy (metoda, ścieżka,
opis z pierwszego wiersza docstringu obsługi, parametry ścieżki i zapytania).
Trasy rdzenia (`/api/acts`, `/api/search`) są w usłudze `rdzen`. Pełny opis w
OpenAPI: `/api/openapi.json`, strona `/api/docs` (Swagger, ładuje skrypty z internetu).
Przeglądarka, która prosi o HTML, dostaje pod `/api` ten sam spis jako stronę programu
(link „API dla programistów” w menu); program dostaje JSON jak dotąd. Usługa modułu, który jest
wyłączony, znika ze spisu, a jej trasy odpowiadają 404.

## Usługi dostępne w publicznym drzewie

| usługa | trasy |
|---|---|
| `rdzen` | `GET /api/acts`, `/api/acts/{wydawca}/{rok}/{pozycja}`, `…/unit/{ścieżka}`, `GET /api/search` |
| `unified` | `GET /api/unified/{wydawca}/{rok}/{pozycja}` (publikacje), `…/html` (tekst jako jeden plik HTML) |
| `eksport` | `GET /api/eksport` (akty), `…/{wydawca}/{rok}/{pozycja}` (akt.json), `…/jednostki` (JSONL), `…/tekst` (Markdown); `GET`/`POST /api/eksport/archiwa`, `GET …/archiwa/{id}`, `GET …/archiwa/{id}/plik`, `DELETE …/archiwa/{id}` |

## Jak zgłosić usługę z własnego modułu

W deskryptorze modułu (`module.py`):

```python
enhances=("api",),
contributes=(("api.services", "polish_law_toolkit.modules.przyklad.service:services"),),
```

`service.py` modułu odpowiada listą usług. Import kontraktu jest wewnątrz funkcji,
żeby moduł działał także tam, gdzie modułu `api` nie ma:

```python
def services():
    from polish_law_toolkit.modules.api.hooks import Service

    return [Service(name="przyklad", label="Przykład", description="Co to daje.",
                    router="polish_law_toolkit.modules.przyklad.web.api")]
```

`router` to moduł z funkcją `router(deps)` zwracającą `APIRouter`, jak w
`Module.routers`. Ścieżki w nim są **względne** wobec `/api/przyklad`, a korzeń
usługi to `""`. Pierwszy wiersz docstringu obsługi trafia do spisu jako opis trasy,
więc każda trasa powinna go mieć. Nazwa usługi to mała litera i do 30 małych liter,
cyfr lub myślników; nazwy zajęte przez rdzeń (`acts`, `search`, `docs`) i nazwy
już użyte przez inny moduł są odrzucane i wymienione w `pominiete` spisu.

Bez modułu `api` moduł nie ma API, ale poza tym działa bez zmian.
