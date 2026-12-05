"""`/ustawienia/kolejka`: how many jobs the queue runs at once; `/ustawienia/pliki`: where the downloaded files are kept.

These were environment variables, so changing them meant restarting the
server from a shell - on a laptop that is shared with other work, or on a
machine with the memory to spare, the number is exactly the thing a person
wants to try and take back.  The environment variable stays as the starting
value (`Settings`); what is stored here wins, and applies to the next job at
once - `import_lock` is reconfigured on the spot, jobs already running are not
touched.

Written only from a server listening on loopback, like the rest of the
settings: changing how much of the machine the queue may take because of a
request from the network would be worse than writing a token.
"""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ...config import read_overrides, save_overrides
from ...offline import is_offline
from ...filestore import FileStore
from ...jobs import import_lock
from ..deps import Deps

#: The largest queue the form accepts.  Each place is a process holding a PDF
#: and its page images, so a typo of `80` for `8` should be refused, not
#: obeyed until the machine runs out of memory.
MAX_PARALLEL_JOBS = 32
MAX_API_SLOTS = 32


def _whole(raw: str, caption: str, low: int, high: int) -> tuple[int | None, str | None]:
    try:
        value = int(raw)
    except ValueError:
        return None, f"Pole „{caption}” musi być liczbą całkowitą."
    if not low <= value <= high:
        return None, f"Pole „{caption}” przyjmuje liczby od {low} do {high}."
    return value, None


def router(deps: Deps) -> APIRouter:
    settings = deps.settings
    templates = deps.templates
    router = APIRouter()

    @router.get("/ustawienia/kolejka", response_class=HTMLResponse)
    def queue_view(request: Request, zapisano: str | None = None,
                   blad: str | None = None):
        stored = read_overrides(settings)
        return templates.TemplateResponse(
            request, "kolejka.html",
            {"settings": settings, "stored": stored,
             "editable": deps.can_change, "offline_on": is_offline(settings),
             "max_jobs": MAX_PARALLEL_JOBS, "max_api": MAX_API_SLOTS,
             "zapisano": zapisano, "blad": blad})

    @router.post("/ustawienia/kolejka")
    def queue_save(parallel_jobs: str = Form(...), api_slots: str = Form(...)):
        if not deps.can_change:
            raise HTTPException(403, (
                "Kolejkę zmienia się tylko z serwera nasłuchującego na tym "
                "komputerze. Poza nim: zmienne POLISH_LAW_TOOLKIT_ROWNOLEGLE_ZADANIA "
                "i POLISH_LAW_TOOLKIT_API_ROWNOLEGLE."))
        jobs, problem = _whole(parallel_jobs, "Zadania naraz", 1, MAX_PARALLEL_JOBS)
        if problem is None:
            api, problem = _whole(api_slots, "Żądania do API naraz", 0, MAX_API_SLOTS)
        if problem:
            return RedirectResponse("/ustawienia/kolejka?blad=" + quote(problem),
                                    status_code=303)
        save_overrides(settings, {"parallel_jobs": jobs, "api_slots": api})
        import_lock.configure(settings.parallel_jobs)
        return RedirectResponse("/ustawienia/kolejka?zapisano=" + quote("Zapisano. Nowe ustawienie obowiązuje od następnego zadania."), status_code=303)

    @router.post("/ustawienia/kolejka/offline")
    def offline_save(offline: str = Form(...)):
        """The one switch of working without the network (`offline.py`).

        Applied at once and for every server on this data directory: the value
        is read from the stored settings each time it is asked for.
        """
        if not deps.can_change:
            raise HTTPException(403, (
                "Tryb offline zmienia się tylko z serwera nasłuchującego na tym "
                "komputerze. Poza nim: zmienna POLISH_LAW_TOOLKIT_OFFLINE."))
        if offline not in ("0", "1"):
            return RedirectResponse("/ustawienia/kolejka?blad=" + quote(
                "Wybierz, czy tryb offline ma być włączony."), status_code=303)
        save_overrides(settings, {"offline": int(offline)})
        return RedirectResponse("/ustawienia/kolejka?zapisano=" + quote(
            "Tryb offline włączony. Zadania wysyłające zapytania na zewnątrz nie ruszają i nie blokują "
            "kolejki; reszta pracuje dalej." if int(offline) else
            "Tryb offline wyłączony. Zadania z zapytaniami na zewnątrz znów mogą ruszać, "
            "a kolejki pobierania wrócą do pracy przy następnym przebiegu."),
            status_code=303)

    @router.get("/ustawienia/pliki", response_class=HTMLResponse)
    def files_view(request: Request, zapisano: str | None = None, blad: str | None = None):
        counts = None
        try:
            counts = FileStore(settings).count()
        except Exception as exc:        # noqa: BLE001 - the page must still open so the setting can be fixed
            blad = blad or f"Nie udało się policzyć plików: {type(exc).__name__}: {exc}"
        return templates.TemplateResponse(
            request, "pliki.html",
            {"settings": settings, "stored": read_overrides(settings), "counts": counts,
             "editable": deps.can_change, "zapisano": zapisano, "blad": blad})

    @router.post("/ustawienia/pliki")
    def files_save(files_in_postgres: str = Form(...)):
        if not deps.can_change:
            raise HTTPException(403, (
                "Miejsce plików zmienia się tylko z serwera nasłuchującego na tym "
                "komputerze. Poza nim: zmienna POLISH_LAW_TOOLKIT_PLIKI_W_POSTGRES."))
        if files_in_postgres not in ("0", "1"):
            return RedirectResponse("/ustawienia/pliki?blad=" + quote(
                "Wybierz dysk albo Postgres."), status_code=303)
        save_overrides(settings, {"files_in_postgres": int(files_in_postgres)})
        return RedirectResponse("/ustawienia/pliki?zapisano=" + quote(
            "Zapisano. Nowe pliki trafią " + ("do Postgresa" if int(files_in_postgres) else "na dysk")
            + "; te, które już są, zostają tam, gdzie leżą (przenosi je polecenie `pliki przenies`)."),
            status_code=303)

    @router.post("/ustawienia/pliki/usun-z-postgresa")
    def files_delete_from_postgres(scope: str = Form(...), confirm: str = Form("")):
        if not deps.can_change:
            raise HTTPException(403, (
                "Pliki z Postgresa usuwa się tylko z serwera nasłuchującego na tym komputerze "
                "albo jako administrator."))
        if scope not in ("with-disk-copy", "all"):
            return RedirectResponse("/ustawienia/pliki?blad=" + quote(
                "Wybierz, które pliki usunąć."), status_code=303)
        if scope == "all" and confirm != "1":
            return RedirectResponse("/ustawienia/pliki?blad=" + quote(
                "Usunięcie wszystkich plików jest nieodwracalne: zaznacz potwierdzenie."), status_code=303)
        try:
            moved = FileStore(settings).delete_from_postgres(only_with_disk_copy=scope == "with-disk-copy")
        except Exception as exc:        # noqa: BLE001 - say what failed instead of a bare 500
            return RedirectResponse("/ustawienia/pliki?blad=" + quote(
                f"Nie udało się usunąć plików z Postgresa: {type(exc).__name__}: {exc}"), status_code=303)
        return RedirectResponse("/ustawienia/pliki?zapisano=" + quote(
            f"Usunięto z Postgresa {moved.files} plików ({moved.bytes / 1048576:.1f} MB); "
            f"{moved.skipped} zostawiono, bo nie mają takiej samej kopii na dysku."), status_code=303)

    return router
