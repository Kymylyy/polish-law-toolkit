"""What a background job *is*, in words a reader can act on.

The interface used to say "w toku — DU/2025/775" and nothing else, which is
the one thing a person watching does not need to be told: they know which act
they asked about.  What they cannot see is which of eleven jobs is running on
it - fetching one PDF, reading a whole library again, or reconciling
metadata with the API - and those differ by two orders of magnitude in what
they cost and what they change.

Keyed by the **name of the form field that starts the job**, because that key
already exists three times over and nothing else joins them up:

  `web/routes/imports.py`   dispatches `POST /aktualizuj` on exactly these names
  `completeness.Gap`        carries one in `action_field`
  `cards.MaterialCard`      carries one in `action_field`

So `touches` - the states a job will answer once it finishes - is what lets a
badge stop saying "nie sprawdzono" about something that is queued.  The
vocabulary there is `full_import.stage_names()` plus the `Gap.key`s, which are the
same words the rest of the interface already uses for these artefacts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .. import modules

#: Every state a job can be about.  The union of `full_import.stage_names()` and the
#: `key`s `completeness.assess` hands out, so a job and a gap can be matched by
#: name rather than by a second table nobody remembers to update.  The modules'
#: own states are added to it (`_add_what_the_modules_name`).
ALL: tuple[str, ...] = (
    "tekst", "ujednolicony",
    # Which version each provision was paired with in the version before it.
    # A `provenance` stage but not a `Gap` - nothing on the import screen is
    # missing when it is stale, it is merely old - so anything iterating this
    # to draw badges has to tolerate a name with no gap behind it.
    "tozsamosc",
    "kontrola", "zmieniony", "wznowiony",
    # The visual check is deliberately not a `provenance` stage, so this is a
    # name for a badge to wait on and nothing more.
    "wizualna",
)


@dataclass(frozen=True, slots=True)
class Job:
    """One kind of work, named the way the queue names it.

    `title` is a noun phrase - "Pobieranie jednego pliku PDF", not "pobierz
 wydanie" - because it is read as a description of what is happening,
    not as a button.  `detail` says what the job does and roughly what it
    costs, which is the difference between a queue somebody can wait out and a
    queue that looks stuck.
    """

    title: str
    detail: str
    #: What this job will answer, most central first.  The order matters:
    #: `primary` reads the head of it, and that is what joins a button to the
    #: job that button starts - a job touching a state only incidentally (a
    #: stage that fetches a list on its way) must not
    #: claim to be the answer to a question about that state alone.
    touches: tuple[str, ...]


#: A run's status, in words and in a badge class.  Four templates each had
#: their own version of this and they had already drifted - `cancelled` read
#: "nie udało się" on /zadania and as the bare English word on /importy and
#: /eksport.  One table, because which of these a run is, is a fact about the
#: row and not about the page looking at it.
#: Neuter throughout, because the noun they agree with is "zadanie": the
#: table used to mix "gotowe" with "wstrzymany", and the pages that did not
#: use it said "zakończony" - three words for one state, in two genders.
RUN_STATUS: dict[str, tuple[str, str]] = {
    "running": ("w toku", "warn"),
    "ok": ("zakończone", "ok"),
    "error": ("nie udało się", "warn"),
    "suspended": ("wstrzymane", "warn"),
    "cancelled": ("anulowane", ""),
    "stopped": ("zatrzymane", ""),
}


def run_status(status: str | None) -> tuple[str, str]:
    """What to call a run in that state, and which badge to call it in."""
    return RUN_STATUS.get(status or "", (status or "—", "warn"))


#: Failures the run log records as `"<ExceptionClass>: <English message>"`,
#: matched on the message and said again in Polish.  The worker has to write
#: the exception as it came - it is the only trace of what broke - but the
#: queue and the report printed exactly that, "ActIdError: Cannot parse act
#: identifier", to a reader who had typed an address and wanted to know what
#: to do about it.  Unmatched text passes through unchanged: a sentence nobody
#: has translated yet is still better than one guessed at.
_ERRORS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"Cannot parse act identifier '(?P<raw>.*?)'"),
     "Nie rozpoznano adresu aktu „{raw}”. Wpisz go np. tak: "
     "Dz.U. 1992 nr 21 poz. 86."),
    (re.compile(r"Unknown publisher: '(?P<raw>.*?)'"),
     "Nie rozpoznano dziennika urzędowego „{raw}”. Wpisz adres np. tak: "
     "Dz.U. 1992 nr 21 poz. 86."),
    (re.compile(r"Empty act identifier"), "Nie podano adresu aktu."),
    (re.compile(r"HTTP 404 for "),
     "Serwer ELI nie ma takiego dokumentu (błąd HTTP 404)."),
    (re.compile(r"HTTP (?P<code>\d+) for "),
     "Serwer ELI odmówił (błąd HTTP {code}). Spróbuj ponownie później."),
    (re.compile(r"Giving up on .* after (?P<n>\d+) attempts"),
     "Serwer ELI nie odpowiada (próbowano {n} razy). Spróbuj ponownie później."),
    (re.compile(r"Rendition .* not available"),
     "ELI nie udostępnia tego rodzaju tekstu dla tego aktu."),
    (re.compile(r"Act has no downloadable text"),
     "ELI nie udostępnia dla tego aktu żadnego pliku do pobrania."),
    (re.compile(r"did not return a PDF"), "ELI nie zwróciło pliku PDF."),
    (re.compile(r"Could not read the PDF"),
     "Nie udało się odczytać pliku PDF. Plik może być uszkodzony albo być skanem bez tekstu."),
    (re.compile(r"Only (?P<n>\d+) editorial unit\(s\) recognised"),
     "Z pliku rozpoznano tylko {n} jedn. redakcyjnych, za mało, by uznać odczyt. "
     "Nic nie zapisano."),
)


def run_error(error: str | None) -> str:
    """A run's recorded failure, as a sentence for the page that shows it.

    The pages keep the recorded text in a tooltip, so the translation costs
    nobody the detail they would need to report the fault.
    """
    if not error:
        return ""
    for pattern, sentence in _ERRORS:
        found = pattern.search(error)
        if found:
            return sentence.format(**found.groupdict())
    return error


#: The catalogue.  One entry per `jobs.start_*_job`, plus the two entry points
#: that are not buttons on `/aktualizuj` (`POST /import` and the runs the modules add).
JOBS: dict[str, Job] = {
    "wszystko": Job(
        "Pobieranie całego aktu",
        "Wszystko, co ELI podaje dla tego aktu, etap po etapie. Dla długiej "
        "ustawy godziny.",
        ALL),
    "import": Job(
        "Pierwszy import aktu",
        "Pierwszy import: wszystko, co ELI podaje dla tego aktu. Dla długiej "
        "ustawy godziny.",
        ALL),
    "wczytaj_wszystko": Job(
        "Aktualizacja albo wczytanie całej biblioteki",
        "To samo co pierwszy import, dla każdego aktu po kolei. Przy "
        "wczytaniu od nowa każdy plik jest pobierany z ELI jeszcze raz, nawet "
        "jeśli kopia na dysku wygląda na aktualną; przy aktualizacji tylko to, "
        "co nowe. Do końca nie ruszy żadne inne zadanie, ale można je "
        "przerwać w kolejce zadań — akty wczytane do tej pory zostają. Dla "
        "całej biblioteki godziny.",
        ALL),
    "tekst": Job(
        "Pobieranie jednego pliku PDF",
        "Jeden PDF, bez dalszych etapów. Zwykle minuta.",
        ("tekst", "ujednolicony", "kontrola", "zmieniony")),
    "eksport_wszystkich": Job(
        "Eksport wszystkich tekstów ujednoliconych",
        "Przygotowuje tekst ujednolicony każdego aktu — tekst, wynik "
        "kontroli, cały akt na jednej stronie i PDF — w jednym archiwum. Dla "
        "dużej biblioteki godziny.",
        # Deliberately empty: an export changes nothing, so it must never be
        # the reason a badge stops saying "nie sprawdzono".
        ()),
    "eksport_aktu": Job(
        "Eksport tekstu aktu do pliku ZIP",
        "Składa stronę tekstu, stronę kontroli ze wszystkimi widokami, do "
        "których z niej prowadzą linki, obrazy stron PDF i sam PDF w jednym "
        "archiwum do otwarcia bez serwera. Nic nie jest pobierane do bazy ani "
        "zmieniane. Od kilkudziesięciu sekund do kilku minut.",
        # Deliberately empty, like the library-wide export: it changes nothing.
        ()),
    "paczka_eksport": Job(
        "Tworzenie paczki przetworzonych aktów",
        "Zbiera w jednym pliku to, co baza i dysk wiedzą o wybranych dokumentach "
        "(aktach polskich, a gdzie są moduły: aktach prawa UE, umowach): "
        "wszystkie ich tabele w rdzeniu i modułach oraz pliki, z których teksty "
        "odczytano. Nic się nie zmienia w bazie. Od kilkunastu sekund do kilku "
        "minut, zależnie od liczby dokumentów.",
        # Deliberately empty: a package changes nothing in the database.
        ()),
    "paczka_import": Job(
        "Wczytywanie paczki przetworzonych aktów",
        "Zastępuje wskazane akty ich wersją z paczki, jeden po drugim, każdy w "
        "osobnej transakcji; pozostałych aktów nie rusza. Przerwane zadanie "
        "zostawia gotowe akty, a niedokończony akt wraca do stanu sprzed. "
        "Pamięciooszczędne, ale przy dużej paczce to minuty.",
        ALL),
    "sprawdz_ujednolicone": Job(
        "Sprawdzanie tekstów ujednoliconych u źródła",
        "Pobiera tekst ujednolicony każdego aktu z ELI i porównuje go z "
        "poprzednim. Nowy plik trafia do archiwum i jest odczytywany; "
        "niezmieniony tylko przedłuża okres, w którym źródło go udostępniało. "
        "Kilkaset MB ruchu, zwykle kilkanaście minut plus odczyty.",
        ("ujednolicony", "zmieniony")),
    "sprawdz_ujednolicony": Job(
        "Sprawdzanie tekstu ujednoliconego u źródła",
        "Pobiera tekst ujednolicony tego aktu z ELI i porównuje go z "
        "poprzednim; nowy plik jest archiwizowany i odczytywany.",
        ("ujednolicony", "zmieniony")),
    "pobierz_ujednolicone": Job(
        "Pobieranie tekstów ujednoliconych z listy",
        "Pobiera od źródła tekst ujednolicony każdego aktu, którego brakowało "
        "na liście z innej maszyny, jeden po drugim. Akt, którego nie da się "
        "pobrać, jest odnotowany i nie zatrzymuje reszty. Około minuty na akt.",
        ("ujednolicony", "zmieniony")),
    "odczytaj_ujednolicone": Job(
        "Odczytywanie zarchiwizowanych tekstów ujednoliconych",
        "Odczytuje pliki, które sprawdzenie zarchiwizowało, ale nikt jeszcze "
        "nie rozebrał na jednostki. Nic nie jest pobierane.",
        ("ujednolicony", "zmieniony")),
    "odczytaj_ponownie_ujednolicone": Job(
        "Ponowny odczyt tekstów ujednoliconych",
        "Czyta zapisane pliki tekstów ujednoliconych aktualną wersją programu — "
        "ulubionych albo wszystkich. Pomija akty, których tekst odczytano już "
        "tą wersją. Nic nie jest pobierane, akt po akcie.",
        ("tekst", "tozsamosc", "kontrola")),
    "poprawka": Job(
        "Nanoszenie poprawek na wydanie",
        "Odczytuje ten jeden plik jeszcze raz, z Twoimi poprawkami ręcznymi — "
        "przepisy, wiersze źródłowe, kontrole i różnice powstają od nowa. Nic "
        "nie jest pobierane. Zwykle 1–3 minuty.",
        ("kontrola",)),
    "ujednolicony": Job(
        "Pobieranie tekstu ujednoliconego",
        "Bieżący tekst ujednolicony ustawy. Jeden PDF, zwykle 1–3 minuty.",
        ("ujednolicony", "kontrola", "zmieniony", "wznowiony")),
    "przetworz_tekst": Job(
        "Przetwarzanie jednej wersji",
        "Odczytuje ponownie zapisany plik tej jednej wersji: jej przepisy, "
        "tożsamość przepisów i kontrole powstają od nowa. Nic nie pobiera. "
        "Zwykle 1–3 minuty.",
        ("tekst", "tozsamosc", "kontrola")),
    "wizualna": Job(
        "OCR",
        "Renderuje strony zapisanych plików PDF, szuka tuszu, którego odczyt "
        "nie pokrył, i czyta strony OCR-em - po imporcie sam dokańcza OCR "
        "stron, które import zostawił w kolejce. Nic nie pobiera ani nie "
        "zmienia tekstu. OCR to ok. 1,5 s na stronę, plik na 400 stron to "
        "kilkanaście minut.",
        ("wizualna",)),
    "moduly": Job(
        "Zmiana modułów",
        "Instaluje moduł, aktualizuje jego schemat albo usuwa jego dane - "
        "zawsze po kopii bazy. Nie rusza żadnego aktu poza danymi modułu. "
        "Kopia to kilka minut, sama zmiana schematu kilka sekund.",
        # A change of modules answers no question about any act.
        ()),
    "przetworz": Job(
        "Przetwarzanie od nowa",
        "Ponownie odczytuje zapisane pliki aktualną wersją programu: tekst "
        "z PDF-ów, tożsamość przepisów i kontrole. Nic nie pobiera. Dla "
        "długiej ustawy godziny.",
        ("tekst", "tozsamosc", "kontrola")),
    "przetworz_wszystko": Job(
        "Przetwarzanie całej biblioteki",
        "To samo dla każdego aktu po kolei — i tylko tam, gdzie wynik powstał "
        "starszą albo nieznaną wersją programu. Do końca nie ruszy żadne inne "
        "zadanie, ale można je przerwać w kolejce zadań: gotowe akty zostają, "
        "a przerwany etap zostanie oznaczony jako niepełny w zakładce Stan "
        "i działania.",
        ("tekst", "tozsamosc", "kontrola")),
}


#: Where `job` was never recorded - every run started before this column
#: existed - `kind` is all there is.  Deliberately vaguer than the entries
#: above: it is the truth about an old row, and inventing a precise label for
#: it would be worse than saying less.
KINDS: dict[str, Job] = {
    "full": JOBS["import"],
    "single": JOBS["tekst"],
    "update": Job("Aktualizacja aktu",
                  "Pobranie albo ponowny odczyt jednej części tego aktu.",
                  ()),
}

#: The last resort, so nothing ever renders an empty cell.
UNKNOWN = Job("Zadanie w tle", "", ())


#: The prose `cards._update_variant` writes into `stats_json`, mapped back to
#: the job it describes.  Every run finished before the `job` column existed has
#: this and nothing else, and the run log is mostly such rows - so reading it
#: turns a shelf of identical "Aktualizacja aktu" into the different
#: things those runs actually were.  Exact strings, because they are exactly
#: what that function returns.
FROM_VARIANT: dict[str, str] = {
    "pobierz wszystko": "wszystko",
    "pobierz tekst ujednolicony": "ujednolicony",
    "przetwórz od nowa": "przetworz",
    "przetwórz wszystko od nowa": "przetworz_wszystko",
}

#: The variants that carry an address in them, so they cannot be matched
#: whole - and, read back by `item_of`, the only record an older run left of
#: *which* item it was about.  Order matters: a prefix that is a prefix of
#: another must come after it.
FROM_VARIANT_PREFIX: tuple[tuple[str, str], ...] = (
    # Before the bare "przetwórz od nowa:", which is a prefix of it.
    ("przetwórz od nowa wersję:", "przetworz_tekst"),
    ("przetwórz od nowa:", "przetworz"),
    ("przetwórz wszystko od nowa:", "przetworz_wszystko"),
)


def _add_what_the_modules_name() -> None:
    """Take the modules' own jobs, run kinds, variants and failures in.

    A module that runs work of its own (`Module.vocabulary`) names it in a
    module of plain data, which is read here once, while this one is still
    being built, and added to what the core says: the jobs it starts, the
    states it has artefacts for (`STATES`), what its work touches in the jobs
    the core names (`TOUCHES`, `DETAIL_NOTES`).  From every module *present*:
    a run recorded while a module was on is still described when it is off.  A
    module's failures go first, because the core's last two patterns match any
    `HTTP <code> for` and would claim them.
    """
    global _ERRORS, ALL, FROM_VARIANT_PREFIX
    for spec in (spec for _module, spec in modules.contributions("vocabulary")):
        extra = modules.load(spec)
        ALL = ALL + tuple(state for state in getattr(extra, "STATES", ()) if state not in ALL)
        JOBS.update({name: Job(*fields) for name, fields in getattr(extra, "JOBS", {}).items()})
        for name, states in getattr(extra, "TOUCHES", {}).items():
            if name in JOBS:
                job = JOBS[name]
                JOBS[name] = Job(job.title, job.detail,
                                 job.touches + tuple(s for s in states if s not in job.touches))
        for name, note in getattr(extra, "DETAIL_NOTES", {}).items():
            if name in JOBS:
                JOBS[name] = Job(JOBS[name].title, f"{JOBS[name].detail} {note}",
                                 JOBS[name].touches)
        KINDS.update({kind: JOBS[name] for kind, name in getattr(extra, "KINDS", {}).items()})
        FROM_VARIANT.update(getattr(extra, "FROM_VARIANT", {}))
        FROM_VARIANT_PREFIX = tuple(getattr(extra, "FROM_VARIANT_PREFIX", ())) + FROM_VARIANT_PREFIX
        _ERRORS = tuple((re.compile(pattern), sentence) for pattern, sentence
                        in getattr(extra, "RUN_ERRORS", ())) + _ERRORS


_add_what_the_modules_name()


def from_variant(variant: str | None) -> str:
    """Which job an older run's `stats_json['variant']` was describing."""
    if not variant:
        return ""
    if variant in FROM_VARIANT:
        return FROM_VARIANT[variant]
    for prefix, job in FROM_VARIANT_PREFIX:
        if variant.startswith(prefix):
            return job
    return ""


def item_of(variant: str | None) -> str:
    """Which single item a run is about, or "" for one about the whole act.

    Read out of the variant rather than stored, so it works on the rows
    already in the log: `FROM_VARIANT_PREFIX` above is every variant that
    names an address, and the address is what follows the colon.  A run that
    knows better writes `stats_json['pozycja']` and `status.describe_run`
    prefers that; this is the fallback and the reason no variant string may
    ever be rewritten.

    It exists so a per-row button can tell "the job holding this act is about
    *this* row" from "it is about another one".  Without that the suppression
    is per *question* - `Nav.job_for_field` resolves a field to what it
    answers - and one queued fetch blanks the button on every sibling row.
    """
    if not variant:
        return ""
    for prefix, _job in FROM_VARIANT_PREFIX:
        if variant.startswith(prefix):
            return variant[len(prefix):].strip()
    return ""


def describe(job: str | None, kind: str | None = None) -> Job:
    """What this run is, by its job name, falling back to its kind.

    Never raises and never returns `None`: this is read while rendering a page
    that is about something else, and an unrecognised job must cost a vaguer
    sentence rather than a traceback.
    """
    if job and job in JOBS:
        return JOBS[job]
    if kind and kind in KINDS:
        return KINDS[kind]
    return UNKNOWN


def primary(job: str | None) -> str:
    """The state this job is chiefly about, or "" for one we cannot name.

    Used to match an offer against the work already queued: the button field
    names a job, that job's first `touches` entry names the question, and
    anything already answering that question makes the button pointless -
    `claim_run` would refuse it anyway.
    """
    found = JOBS.get(job or "")
    return found.touches[0] if found and found.touches else ""


def touches(job: str | None, kind: str | None, key: str) -> bool:
    """Whether this run will answer the question `key` asks.

    The whole point of the catalogue: a badge that says "nie sprawdzono" about
    something a queued job is about to check is telling the reader nobody
    asked, when they just did.
    """
    return key in describe(job, kind).touches
