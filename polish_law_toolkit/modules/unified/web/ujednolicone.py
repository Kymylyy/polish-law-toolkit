"""Every act's current text, side by side: what we hold and how sound it is.

The tekst ujednolicony - the `U` fetched from an act's own address, the state of the law now rather than a moment in its history - was until now visible
only from inside one act: as a card on `/stan`, and as `?wydanie=ujednolicony`
in the version bar.  "Which current texts do we hold, what state are they in,
and which of them still owe somebody an answer" could be worked out only by
opening acts one at a time and reading three different pages of each.

So: one row per act, and nothing on it that is not about that one text.  The
checks are counted for the tekst ujednolicony's own row rather than for the
act, which is the whole reason this page has a query of its own - see
`db/queries/unified_inventory.sql`.

The export link is the last column rather than a page of its own: it is the
same `export.zip?wydanie=ujednolicony` the act's own Eksport tab offers,
reached without opening the act.  There is no bulk export on this page.
"""

from __future__ import annotations

import csv
import io

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from starlette.datastructures import QueryParams

from polish_law_toolkit import PARSER_VERSION, act_type, jobs
from polish_law_toolkit.ids import ActIdError, parse_act_id
from polish_law_toolkit.eli_client import EliClient, EliError
from polish_law_toolkit.modules.unified import find
from polish_law_toolkit.modules.unified import jobs as unified_jobs
from polish_law_toolkit.modules.unified.schedule import schedule_state
from polish_law_toolkit.modules.unified.web.cards import _source_state, _unified_state
from polish_law_toolkit.modules import hooks
from polish_law_toolkit.modules.unified.hooks import LIST_GAPS, LIST_MARKS, ActRef
from polish_law_toolkit.modules.unified.web.filtry import (
    FORMS, PAGE_SIZES, PUBLISHERS, SORT_NAMES, SOURCES, STATES, ActFilters, _count,
    document_total, in_force)
from polish_law_toolkit.modules.unified.web.view import asked_of_a_person
from polish_law_toolkit.web.deps import Deps
from polish_law_toolkit.web.paging import Page


#: How many acts one click may act on, and what a click on "all that match" is
#: refused above: the queue is one job per act for a download.
BULK_LIMIT = 200
BULK_ACTIONS = ("sprawdz", "odczytaj", "odczytaj-ponownie", "pobierz", "ulubione", "nieulubione")


def _with_notice(address: str, key: str, count: int, skipped: int = 0) -> str:
    """The list's address with a one-line notice about what a bulk action did.

    The notice is a key and numbers, not text: the page words it itself, so
    a link cannot make the page say something else.
    """
    path, _sep, query = address.partition("?")
    pairs = [p for p in query.split("&") if p and not p.startswith(("zrobione=", "ile=", "pominieto="))]
    pairs += [f"zrobione={key}", f"ile={count}"] + ([f"pominieto={skipped}"] if skipped else [])
    return path + "?" + "&".join(pairs)


def row_needs(row) -> dict[str, bool]:
    """Which bulk actions would really do something to this act.

    One place for the rule, used twice: by the page, to say before the click
    how many acts each button will touch, and by the endpoint, to hand the
    jobs only those.  "Odczytaj ponownie" skips an act read by today's parser,
    "Odczytaj czekające" an act with nothing waiting, "Pobierz" an act that has
    its text, a star is not set twice.  Checking at the source needs a text to
    compare with.
    """
    has_text = bool(row["text_id"])
    return {
        "sprawdz": has_text,
        "odczytaj": bool(row["waiting"]),
        "odczytaj-ponownie": has_text and row["parser_version"] != PARSER_VERSION,
        "pobierz": not has_text,
        "ulubione": not row["favorite"],
        "nieulubione": bool(row["favorite"]),
    }


def bulk_effect(rows) -> dict[str, int]:
    """How many of `rows` each bulk action will work on; the rest it leaves alone."""
    totals = dict.fromkeys(BULK_ACTIONS, 0)
    for row in rows:
        for action, needed in row_needs(row).items():
            totals[action] += needed
    return totals


NOTICES = {
    "nic": "Nic nie zaznaczono.",
    "za-duzo": "Za dużo aktów naraz ({ile}; najwięcej {limit}). Zawęź filtry.",
    "bez-tekstu": "Żaden z tych aktów nie ma tekstu ujednoliconego do sprawdzenia.",
    "nic-do-zrobienia": "Nic do zrobienia: żaden z {ile} aktów tego nie potrzebuje.",
    "ulubione": "Dodano do ulubionych: {ile}.",
    "nieulubione": "Zdjęto z ulubionych: {ile}.",
    "pobierz": "Zlecono pobranie tekstu: {ile}{pominieto}.",
}


#: The sources a favorite mark comes from (`unified_favorites.source`).
FAVORITE_SOURCES = {"reczne": "ręcznie (gwiazdką albo poleceniem)",
                    "seed": "pierwsze uruchomienie pobierania masowego"}
CHECK_ROWS = 40


def _check_problems(db) -> tuple[list[dict], int]:
    """The acts whose last look at the source was an error, never happened or awaits reading.

    What `ujednolicone stan` prints for every act, cut to the lines somebody
    has to act on: the other few hundred "ok" lines are the schedule's good
    news and would bury them.
    """
    waiting = {r["act_id"] for r in db.pending_unified_reads()}
    problems, checked = [], 0
    for act in db.list_acts():
        last = db.last_unified_check(act["id"])
        if last:
            checked += 1
        error = bool(last and last["error"])
        if last and not error and act["id"] not in waiting:
            continue
        problems.append({
            "eli": act["eli"], "title": act["title"],
            "when": last["checked_at"][:16].replace("T", " ") if last else None,
            "what": ("błąd: " + last["error"]) if error else
                    "czeka na odczyt" if act["id"] in waiting else "nie sprawdzano"})
    problems.sort(key=lambda p: (p["what"] == "nie sprawdzano", p["eli"]))
    return problems, checked


def _tab_counts(db, text_id: int) -> dict:
    """`{"uwaga": n, "zatwierdzone": k, "wyjasnione": m}` as /roznice prints them on its tabs."""
    from polish_law_toolkit.web.routes.review import _tabs
    return _tabs(db.diff_verdicts(text_id), None)["karty"]


def _version_key(row) -> tuple:
    """Order rows by the parser that read their text, as numbers rather than as text.

    "2.9.0" must come before "2.12.0", which a plain string comparison gets
    wrong.  A row with no text sorts as the oldest of all (nothing was read),
    and a text with no stamp just after it: both are "not read by a known
    parser", and in a list sorted to find what to read again they belong
    together at one end.  A stamp that is not dotted numbers (`stara`) sorts
    with them rather than raising.
    """
    if not row["text_id"]:
        return (0, ())
    version = row["parser_version"]
    if not version:
        return (1, ())
    try:
        return (3, tuple(int(part) for part in version.split(".")))
    except ValueError:
        return (2, ())


def _sorters() -> dict:
    """What each column of the list orders on.

    Python rather than SQL: the parser's version is text and ordering it by
    number is not worth a regular expression in the query, and `sorted` being
    stable keeps acts that tie in the order the query gave.  A missing value
    sorts as the smallest, so that "newest first" puts acts without a date last.
    """
    return {
        "zmiana": lambda r: r["change_date"] or "",
        "adres": lambda r: (r["publisher"] or "", int(r["year"] or 0), int(r["position"] or 0)),
        "tytul": lambda r: (r["title"] or "").lower(),
        "dokumenty": lambda r: (_count(r, "u") + _count(r, "o") + _count(r, "t") + _count(r, "z")),
        "parser": _version_key,
        # Favorites first when ascending: the star is what a reader wants at the top.
        "ulubione": lambda r: not r["favorite"],
    }


def _library_state(db, settings) -> dict:
    """What the list's status line and the library page both show about the library.

    One place for it, so that the line above the list and the page it links to
    cannot count the waiting reads or the stale texts differently.
    """
    sweeps = db.runs_for_job("sprawdz_ujednolicone", limit=1)
    return {
        "schedule": schedule_state(db, settings),
        "waiting": len(db.pending_unified_reads()),
        "outdated": {scope: db.count_outdated_unified_texts(
                         PARSER_VERSION, favorites_only=scope == "ulubione")
                     for scope in unified_jobs.REPARSE_SCOPES},
        "last_sweep": sweeps[0] if sweeps else None,
        "running": db.running_run_for_target(unified_jobs.LIBRARY_TARGET, None),
    }


def enrich_rows(db, rows) -> tuple[list[dict], dict, dict]:
    """The inventory's rows with what the other modules say the acts also hold.

    One call to the modules for the whole list, and every row gets one number
    more per kind (`n_<key>`).  Returns the rows as dicts, the marks by act, and
    the extra forms the filters offer.  The page of one act (`/dokumenty`) takes
    its row through here too, so the list and the act cannot count differently.
    """
    got = hooks.gather(LIST_MARKS, db, [ActRef(r["act_id"], r["eli"]) for r in rows])
    marks: dict[str, dict] = {}
    for _module, answer in got:
        for eli, items in answer.items():
            for mark in items:
                marks.setdefault(eli, {})[mark.key] = mark
    out = []
    for r in rows:
        row = {**dict(zip(r.keys(), r)),
               **{f"n_{key}": mark.count for key, mark in marks.get(r["eli"], {}).items()}}
        for mark in marks.get(r["eli"], {}).values():
            row.update(dict(mark.extra))
        out.append(row)
    extra_forms = {mark.key: (mark.key, mark.form or mark.label, mark.label)
                   for per_act in marks.values() for mark in per_act.values()}
    return out, marks, extra_forms


def gap_defs(db) -> list:
    """What an act can lack, as the modules that add a kind of document say it (`unified.lista_braki`)."""
    return [gap for _module, answer in hooks.gather(LIST_GAPS, db, []) for gap in answer]


def bulk_rows(db, zakres: str, eli: list[str], query: str = "") -> list[dict]:
    """The acts a bulk action is about: the ticked ones, or all the filters of `query` match.

    Shared with the modules that add a bulk action of their own, so that "all that
    match" means the same for them.
    """
    if zakres == "filtr":
        filtry = ActFilters.from_params(QueryParams(query), gap_defs(db))
        everything = db.list_unified_texts(filtry.q or None, favorites_only=filtry.ulubione)
        everything, _marks, _forms = enrich_rows(db, everything)
        return filtry.apply(everything, _sorters())
    wanted = set()
    for reference in eli:
        try:
            wanted.add(parse_act_id(reference).eli)
        except ActIdError as exc:
            raise HTTPException(400, str(exc)) from exc
    everything, _marks, _forms = enrich_rows(db, db.list_unified_texts(None))
    return [r for r in everything if r["eli"] in wanted]


def router(deps: Deps) -> APIRouter:
    settings = deps.settings
    router = APIRouter()
    templates, get_db = deps.templates, deps.get_db

    @router.get("/ujednolicone", response_class=HTMLResponse)
    def unified_view(request: Request, error: str | None = None):
        """The list of acts: every act with the documents the program holds of it.

        Everything that narrows or orders the list is read from the address by
        `ActFilters` (see `web/filtry.py`), so a view can be linked, saved and
        reached with the back button.  `q` filters as the front page's box does -
        through `list_unified_texts` - so a phrase that narrows one list narrows
        the other to the same acts.

        One query for the page, the sidebar's counts and the states worked out
        from its rows in Python: nothing here asks the database a second time
        per row except the checks' counts of the acts on the page shown.
        """
        with get_db() as db:
            gaps = gap_defs(db)
            filtry = ActFilters.from_params(request.query_params, gaps)
            everything = db.list_unified_texts(filtry.q or None, favorites_only=filtry.ulubione)
            everything, marks, extra_forms = enrich_rows(db, everything)
            counts = filtry.counts(everything)
            found = filtry.apply(everything, _sorters())
            years = sorted({int(r["year"]) for r in everything if r["year"]}, reverse=True)
            # One page of the list: what is worked out for each row below (the
            # checks' counts, the stages) is worked out for these only.
            page = Page(total=len(found), number=filtry.strona, size=filtry.na_stronie)
            rows = found[page.offset:page.offset + page.size]
            views = db.saved_views()
            effect_all = bulk_effect(found)
            library = _library_state(db, settings)
            # What each text asks of a person, as the one number its own
            # "Kontrola" tab shows (`asked_of_a_person`).  The cards of
            # /roznice are kept for the cell's tooltip.
            tabs = {row["act_id"]: _tab_counts(db, row["text_id"])
                    for row in rows if row["text_id"]}
            asked = {act_id: sum(asked_of_a_person(db, act_id, row["text_id"],
                                                   cards=tabs[act_id]).values())
                     for row in rows if (act_id := row["act_id"]) in tabs}
        totals = {"open": sum(asked.values()),
                  "acts_open": sum(1 for n in asked.values() if n)}

        def paged(number: int, size: int | None = None) -> str:
            return filtry.url(strona=number, **({"na_stronie": size} if size else {}))

        key = request.query_params.get("zrobione", "")
        ile = request.query_params.get("ile", "")
        skipped = request.query_params.get("pominieto", "")
        notice = NOTICES[key].format(
            ile=ile if ile.isdigit() else 0, limit=BULK_LIMIT,
            pominieto=f", pominięto (trwa już zadanie): {skipped}" if skipped.isdigit() else ""
        ) if key in NOTICES else None
        return templates.TemplateResponse(
            request, "ujednolicone.html",
            {"notice": notice, "rows": rows, "q": filtry.q, "error": error, "totals": totals, "karty": tabs,
             "stronicowanie": page, "paged": paged, "f": filtry, "counts": counts,
             "chips": filtry.chips({k: v[2] for k, v in extra_forms.items()}), "lata": years, "total_all": len(everything),
             "documents_shown": document_total(rows), "forms": FORMS + tuple(extra_forms.values()), "marks": marks, "gaps": gaps,
             "sources": SOURCES, "states": STATES, "publishers": PUBLISHERS,
             "kinds": act_type.KINDS, "sort_names": SORT_NAMES, "page_sizes": PAGE_SIZES,
             "do_przejrzenia": asked, "widoki": views,
             "efekt_wszystkie": effect_all,
             "potrzeby": {row["eli"]: row_needs(row) for row in rows},
             "stany": {row["act_id"]: _unified_state(row) for row in rows},
             "zrodlo": {row["act_id"]: _source_state(row) for row in rows},
             **library},
        )

    @router.post("/ujednolicone/zbiorczo")
    def bulk(akcja: str = Form(...), zakres: str = Form("zaznaczone"),
             eli: list[str] = Form(default=[]), adres: str = Form("/ujednolicone")):
        """One action on many acts: the ticked rows, or every act the filters match.

        The list's address is the whole state of the list, so "all that match"
        is answered by reading the filters out of that address again here,
        not by trusting a list of acts the browser sends (which for a long
        list would not even fit in a form).  The number is capped: a click
        that queues thousands of downloads is a mistake, and the cap is
        said on the page that refuses it rather than applied silently.
        """
        if akcja not in BULK_ACTIONS:
            raise HTTPException(400, "Nieznane działanie.")
        back = adres if adres.startswith("/ujednolicone") and not adres.startswith("//") else "/ujednolicone"
        path, _sep, query = back.partition("?")
        with get_db() as db:
            rows = bulk_rows(db, zakres, eli, query)
            if not rows:
                return RedirectResponse(_with_notice(back, "nic", 0), status_code=303)
            # Only the acts the action is for: the rest are left alone, however they got
            # into the selection (ticked by hand, or all that the filters match).
            needed = [r["eli"] for r in rows if row_needs(r)[akcja]]
            if not needed:
                return RedirectResponse(_with_notice(back, "nic-do-zrobienia", len(rows)), status_code=303)
            if akcja in ("ulubione", "nieulubione"):
                with db.conn:
                    for reference in needed:
                        if akcja == "ulubione":
                            db.add_unified_favorite(reference)
                        else:
                            db.remove_unified_favorite(reference)
                return RedirectResponse(_with_notice(back, akcja, len(needed)), status_code=303)
            if akcja == "sprawdz":
                claim = unified_jobs.claim(db, needed)
                if not claim.started:
                    return RedirectResponse(f"/importy/{claim.run_id}?juz_trwa=1", status_code=303)
                unified_jobs.start_check_job(settings, claim.run_id, needed)
                return RedirectResponse(f"/importy/{claim.run_id}", status_code=303)
            if akcja == "odczytaj-ponownie":
                claim = unified_jobs.claim_reparse(db)
                if not claim.started:
                    return RedirectResponse(f"/importy/{claim.run_id}?juz_trwa=1", status_code=303)
                unified_jobs.start_reparse_job(settings, claim.run_id, "wszystkie", needed)
                return RedirectResponse(f"/importy/{claim.run_id}", status_code=303)
            if akcja == "odczytaj":
                claim = unified_jobs.claim(db, needed, reading=True)
                if not claim.started:
                    return RedirectResponse(f"/importy/{claim.run_id}?juz_trwa=1", status_code=303)
                unified_jobs.start_read_job(settings, claim.run_id, needed)
                return RedirectResponse(f"/importy/{claim.run_id}", status_code=303)
            # "pobierz": one run for the whole batch, a loop under the queue, so that no
            # number of acts needs a cap (a job per act did).
            claim = db.claim_run(unified_jobs.FETCH_TARGET, None, "U", kind="update",
                                 target=unified_jobs.FETCH_TARGET, job="pobierz_ujednolicone")
            if not claim.started:
                return RedirectResponse(f"/importy/{claim.run_id}?juz_trwa=1", status_code=303)
            unified_jobs.start_fetch_job(settings, claim.run_id, needed)
            return RedirectResponse(f"/importy/{claim.run_id}", status_code=303)

    @router.get("/ujednolicone/zarzadzanie", response_class=HTMLResponse)
    def library_tools(request: Request):
        """The tools that act on the whole library rather than on one act.

        Checking at the source and reading the PDFs again were panels above the
        list, and closed or open they stood between a reader and the acts.  They
        are a page of their own now, and the list keeps one line saying whether
        anything here wants attention.
        """
        with get_db() as db:
            library = _library_state(db, settings)
            held = len(db.list_unified_texts(None))
            favorite_rows = db.unified_favorites()
            favorites = len(favorite_rows)
            by_source: dict[str, int] = {}
            for row in favorite_rows:
                by_source[row["source"]] = by_source.get(row["source"], 0) + 1
            check_problems, checked = _check_problems(db)
        return templates.TemplateResponse(
            request, "u_zarzadzanie.html",
            {**library, "held": held, "favorites": favorites, "by_source": by_source,
             "source_names": FAVORITE_SOURCES, "check_problems": check_problems[:CHECK_ROWS],
             "check_problem_total": len(check_problems), "checked_acts": checked,
             "notice": request.query_params.get("zrobione")})

    @router.post("/ujednolicone/ulubione/zdejmij-zrodlo")
    def unstar_source(zrodlo: str = Form(...)):
        """Take the star off every act that got it from one source - the terminal's `usun --zrodlo`."""
        if zrodlo not in FAVORITE_SOURCES:
            raise HTTPException(400, "Nieznane źródło oznaczenia.")
        with get_db() as db:
            with db.conn:
                removed = db.remove_unified_favorites_from(zrodlo)
        return RedirectResponse(f"/ujednolicone/zarzadzanie?zrobione=zdjeto-{removed}", status_code=303)

    @router.get("/ujednolicone/lista.csv")
    def list_as_csv(request: Request):
        """The list as it stands - every filter and the order of the address - as a spreadsheet file.

        The same `ActFilters` read of the same query as the page, so the file
        holds exactly the acts the page counts, not only the page shown.
        """
        with get_db() as db:
            gaps = gap_defs(db)
            filtry = ActFilters.from_params(request.query_params, gaps)
            everything = db.list_unified_texts(filtry.q or None, favorites_only=filtry.ulubione)
            everything, _marks, extra_forms = enrich_rows(db, everything)
            found = filtry.apply(everything, _sorters())
        out = io.StringIO()
        writer = csv.writer(out, delimiter=";")
        # One column for every kind of document another module adds (how many the act holds)
        # and one for each thing an act can lack (how many are missing).
        forms = list(extra_forms.values())
        writer.writerow(["adres", "tytuł", "w mocy", "stan prawny na", "tekst ujednolicony",
                         *(form[1].lower() for form in forms), *(g.label for g in gaps), "ulubiony"])
        for r in found:
            writer.writerow([
                r["display_address"] or r["eli"], r["title"],
                "tak" if in_force(r) is True else "nie" if in_force(r) is False else "",
                (r["change_date"] or "")[:10], "tak" if r["text_id"] else "nie",
                *(_count(r, form[0]) for form in forms),
                *(r.get(g.column) or 0 for g in gaps), "tak" if r["favorite"] else "nie"])
        # A byte-order mark, so that a spreadsheet reads the Polish letters as UTF-8.
        return Response("\ufeff" + out.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="akty.csv"'})

    @router.post("/ujednolicone/widoki")
    def save_view(nazwa: str = Form(...), adres: str = Form(...)):
        """Keep the list as it is under a name, for every machine on this database.

        Only an address of this list is kept: a form field is not a place to take a
        redirect from, and a view that leads elsewhere is not a view of the list.
        """
        name = nazwa.strip()[:80]
        if not name or not (adres == "/ujednolicone" or adres.startswith("/ujednolicone?")):
            raise HTTPException(400, "Widok to nazwa i adres listy aktów.")
        with get_db() as db:
            with db.conn:
                db.save_view(name, adres)
        return RedirectResponse(adres, status_code=303)

    @router.post("/ujednolicone/widoki/{view_id}/usun")
    def remove_view(view_id: int, wroc: str = Form("/ujednolicone")):
        with get_db() as db:
            with db.conn:
                db.remove_view(view_id)
        target = wroc if wroc.startswith("/ujednolicone") else "/ujednolicone"
        return RedirectResponse(target, status_code=303)

    @router.get("/ujednolicone/akty")
    def old_act_list(request: Request):
        """The list of acts was a second page for a day: it is this page's list now."""
        query = request.url.query
        return RedirectResponse("/ujednolicone" + (f"?{query}" if query else ""), status_code=307)

    @router.post("/ujednolicone/ulubione")
    def toggle_favorite(eli: str = Form(...), wroc: str = Form("/ujednolicone")):
        """Star or unstar one act; the address may belong to an act we do not hold yet.

        The address is read through `parse_act_id` so that every spelling of an
        act lands on one row, and `wroc` is sent back only when it stays on
        this site: a form field is not a place to take a redirect from.
        """
        try:
            canonical = parse_act_id(eli).eli
        except ActIdError as exc:
            raise HTTPException(400, str(exc)) from exc
        with get_db() as db:
            with db.conn:
                if db.is_unified_favorite(canonical):
                    db.remove_unified_favorite(canonical)
                else:
                    db.add_unified_favorite(canonical)
        target = wroc if wroc.startswith("/") and not wroc.startswith("//") else "/ujednolicone"
        return RedirectResponse(target, status_code=303)

    @router.get("/ujednolicone/szukaj", response_class=HTMLResponse)
    def find_by_name(request: Request, nazwa: str = "", wszystkie: str = ""):
        """Acts with a tekst ujednolicony whose title matches a phrase, each with an add button.

        The button is the form `/ujednolicone` already has for an address -
        the same `POST /import` of the one text - so adding from here and
        adding by Dz.U. cannot differ.  A failure to ask the source is shown
        on this page rather than raised: the person typed a phrase, not a
        request the server can refuse.
        """
        hits, problem = [], None
        phrase = nazwa.strip()
        if phrase:
            try:
                hits = find.search_unified(EliClient(settings), phrase, limit=30,
                                           only_unified=not wszystkie)
            except EliError as exc:
                problem = f"Nie udało się zapytać źródła: {exc}"
        with get_db() as db:
            held = {hit.eli: db.get_act(hit.eli) is not None for hit in hits}
        return templates.TemplateResponse(
            request, "ujednolicone_szukaj.html",
            {"nazwa": phrase, "wszystkie": bool(wszystkie), "hits": hits, "held": held, "problem": problem})

    @router.post("/ujednolicone/sprawdz")
    def check_library():
        """Look at the source for every act now, as the schedule does twice a day.

        Claimed under the library's own target, so a click while the schedule's
        sweep (or another server's) is running goes to watch that one.
        """
        with get_db() as db:
            claim = unified_jobs.claim(db)
        if not claim.started:
            return RedirectResponse(f"/importy/{claim.run_id}?juz_trwa=1", status_code=303)
        unified_jobs.start_check_job(settings, claim.run_id)
        return RedirectResponse(f"/importy/{claim.run_id}", status_code=303)

    @router.post("/ujednolicone/odczytaj")
    def read_library():
        """Read every archived publication still waiting, across the library."""
        with get_db() as db:
            claim = unified_jobs.claim(db, reading=True)
        if not claim.started:
            return RedirectResponse(f"/importy/{claim.run_id}?juz_trwa=1", status_code=303)
        unified_jobs.start_read_job(settings, claim.run_id)
        return RedirectResponse(f"/importy/{claim.run_id}", status_code=303)

    @router.post("/ujednolicone/odczytaj-ponownie")
    def reparse_library(zakres: str = Form("ulubione")):
        """Read the held texts again with today's parser - the favorites or all of them.

        Only the acts whose text was read by another version of the parser are
        read: one already read by today's is passed over, so pressing this twice
        costs the second time nothing.  Nothing is downloaded.
        """
        if zakres not in unified_jobs.REPARSE_SCOPES:
            raise HTTPException(400, "Zakres to „ulubione” albo „wszystkie”.")
        with get_db() as db:
            claim = unified_jobs.claim_reparse(db)
        if not claim.started:
            return RedirectResponse(f"/importy/{claim.run_id}?juz_trwa=1", status_code=303)
        unified_jobs.start_reparse_job(settings, claim.run_id, zakres)
        return RedirectResponse(f"/importy/{claim.run_id}", status_code=303)

    return router
