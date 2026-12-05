"""The front page, the search box, and the page explaining the parser's rules.

The list of acts that used to be the front page is a module's now
(`Module.home`).

One of the routers `create_app` mounts; `web/deps.py` says why they are
built by a factory rather than declared at module level.
"""

from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ... import modules
from ...db._row import Row
from ...ids import ActIdError, parse_act_id
from ...verify import CHECK_HELP, CHECK_LABELS
from ..deps import Deps
from ..navigation import search_scope, viewing


def router(deps: Deps) -> APIRouter:
    templates = deps.templates
    get_db = deps.get_db
    router = APIRouter()

    @router.get("/")
    def front_page(request: Request):
        """The front page: where each kind of text of the modules switched on is read.

        A card for each area that has a `blurb` (`modules.Area`), grouped as the
        header's pills are, and the other areas as links below them, so that a
        reader sees at once which options are about the tekst ujednolicony and
        which about the other texts of an act.  With no area on there is nothing
        to read, and the modules panel is where that is put right; with no
        module that asks for a card it is the first area's page, as it was.
        """
        areas_on = modules.declared_areas()
        if not areas_on:
            tools_on = modules.declared_tools()
            return RedirectResponse(tools_on[0].path if tools_on else "/ustawienia/moduly",
                                    status_code=303)
        # One area in all - the first release has only the texts of the register - makes a
        # front page of one card that only repeats the list one click away: open the list.
        if len(areas_on) == 1 or not any(area.blurb for area in areas_on):
            return RedirectResponse(areas_on[0].path, status_code=303)
        groups: dict[str, dict] = {}
        others = []
        with get_db() as db:
            for area in areas_on:
                if not area.blurb:
                    others.append(area)
                    continue
                group = groups.setdefault(area.group[0] if area.group else area.key,
                                          {"label": area.group[1] if area.group else area.label,
                                           "cards": []})
                try:
                    numbers = modules.load(area.summary)(db) if area.summary else ""
                except Exception:
                    # A counter that fails costs the card its line, not the page.
                    db.conn.rollback()
                    numbers = ""
                group["cards"].append({"area": area, "numbers": numbers})
        return templates.TemplateResponse(request, "start.html",
                                          {"groups": list(groups.values()), "others": others})

    @router.get("/reguly")
    def rules_view_moved(request: Request):
        """`/reguly` renamed `/objasnienia` - the page stopped being only a
        catalogue of operations and became the one glossary for the whole
        interface (the former `_legend.html`, inlined into six pages, moved
        here too)."""
        query = f"?{request.url.query}" if request.url.query else ""
        return RedirectResponse(f"/objasnienia{query}", status_code=308)


    @router.get("/ustawienia")
    def settings_start():
        """`/ustawienia` itself: the first tab, where the header's "Ustawienia" already leads."""
        return RedirectResponse(settings_tabs()[0]["path"], status_code=303)

    @router.get("/licencje", response_class=HTMLResponse)
    def licences_view(request: Request):
        """The licence of the core and of every module in *this* installation.

        The licence is the module's property (`Module.license`), so the footer
        only links here, and this page lists each one with the owner, the
        description and the text a module carries in its directory.  A module
        that is not on is not listed: a reader is told about the code they
        actually run.
        """
        return templates.TemplateResponse(request, "licencje.html",
                                          {"entries": modules.licence_entries()})

    @router.get("/objasnienia", response_class=HTMLResponse)
    def rules_view(request: Request):
        """What the words, marks and states of the interface mean.

        One page explaining the vocabulary once, rather than assuming it known
        everywhere it is shown.  What a module adds to the interface it
        explains itself (`Module.glossary`, and the slots of the template).
        """
        return templates.TemplateResponse(
            request, "objasnienia.html",
            {
                # Whether anything places versions in time; without it the
                # official text and the kinds of document are not described.
                "dated": "os" in modules.area_keys(),
                # What the modules explain of their own vocabulary
                # (`Module.glossary`).
                **{key: value for provide in modules.loaded("glossary")
                   for key, value in provide().items()},
                # Every import check there is, in the order `CHECK_LABELS`
                # lists them.  Every other vocabulary in the interface had a
                # section here; the one a reader is actually asked to act on
                # had none, so "Rozliczenie wierszy ⚠" was a verdict with
                # nowhere to find out what it meant.  Counted off the table
                # rather than written out, because a number in this comment is
                # wrong the first time anybody adds a check and nothing fails.
                "checks": [(name, label, CHECK_HELP.get(name, ""))
                           for name, label in CHECK_LABELS.items()
                           if name not in modules.dormant_keys("CHECK_LABELS")],
            },
        )


    @router.get("/search", response_class=HTMLResponse)
    def search(request: Request, q: str = Query(""), act: str | None = None,
               limit: int = Query(60, ge=1, le=500), wersja: str = "", na: str | None = None):
        """Full-text search, saying which text it searched.

        It has to say, because "the act" is two different texts.  Reading opens
        at the **tekst ujednolicony** - the Kancelaria's current text, later
        than any dated version - while this search defaulted to
        `act_texts.is_primary`, the dated version in force.  For the VAT act
        those differ by about 150 provisions, so a phrase present only in the
        current text returned nothing at all and the page gave no hint why.

        With one act chosen, the default is now the same text the act page
        opens at (and `?na=` reads it as at a date, exactly as everywhere
        else).  Across all acts it stays one version per act - fourteen
        consolidated texts hold fourteen copies of every unchanged provision -
        and `wersja=wszystkie` lifts that for anyone who wants the duplicates.
        """
        # Whether any module places versions in time; without one an act has a
        # single text, and the choice of "one version or all" is not a choice.
        dated = "os" in modules.area_keys()
        with get_db() as db:
            results: list[Row] = []
            error = None
            act_row = None
            view = None
            if act:
                try:
                    parsed = parse_act_id(act)
                    act_row = db.get_act(parsed.eli)
                    if act_row is not None:
                        view = viewing(db, parsed.publisher, parsed.year,
                                        parsed.position, na)
                except (ActIdError, HTTPException):
                    act_row, view = None, None
            every = wersja == "wszystkie"
            text_id = (view.text["id"]
                       if view is not None and not every else None)
            widened = None
            if q.strip():
                # One more than asked for, purely to know whether there is a
                # next page: without it the list simply stops at 60 with no
                # way of telling a complete answer from a truncated one.
                # There is no "the query could not be run" any more: what was
                # typed is read into a query that always parses (see
                # `_prepare_fts_query`), so a stray quote finds what it finds.
                def run(query: str) -> list[Row]:
                    return db.search(
                        query, act_id=act_row["id"] if act_row else None,
                        text_id=text_id, every_version=every, limit=limit + 1)
                results = run(q)
                # The words are matched as written, and Polish declines them:
                # "amortyzacja" found nothing in an act that says "amortyzacji"
                # thirty times.  So an empty answer to plain words is asked
                # again with their endings left open, and the page says so.
                if not results and (widened := any_ending(q)):
                    results = run(widened)
            more = len(results) > limit
            return templates.TemplateResponse(
                request, "search.html",
                {"q": q, "results": results[:limit], "error": error, "act": act_row,
                 "acts": db.list_acts(), "limit": limit, "more": more,
                 "view": view, "wersja": wersja, "na": na or "", "widened": widened,
                 "dated": dated,
                 "scope": search_scope(view, every, dated)},
            )

    return router


#: The words `any_ending` leaves alone: the box's own syntax, which says the
#: reader already chose how to match.
_SYNTAX = re.compile(r'["*()]|\b(?:AND|OR|NOT|NEAR)\b')


def any_ending(query: str) -> str | None:
    """The same words with their endings left open, or `None` if that changes nothing.

    A Polish noun has a dozen forms and the index matches the one typed, so
    "amortyzacja" misses "amortyzacji".  Cutting a long word by two letters
    and a shorter one by one, then matching any ending (`amortyzac*`), finds
    the forms a reader means without a dictionary of the language.  Numbers
    and words of three letters or fewer are kept whole: "art. 7" must not
    become "ar* 7*".  A query using the box's own syntax is left as typed.
    """
    if _SYNTAX.search(query):
        return None
    words = []
    for word in query.split():
        if word.isalpha() and len(word) >= 6:
            word = word[:-2] + "*"
        elif word.isalpha() and len(word) >= 4:
            word = word[:-1] + "*"
        words.append(word)
    widened = " ".join(words)
    return widened if widened != " ".join(query.split()) else None


def areas() -> list[dict]:
    """The pills of the bar on every page: the areas of the modules switched
    on, in the order they ask for, those of one `group` drawn as one pill.

    A pill leads to the area of its group with the lowest `order`; `lit_in`
    are the areas it is lit in.  What the modules ask for is only arranged
    here - no module is named.
    """
    pills: list[dict] = []
    by_group: dict[str, dict] = {}
    for area in modules.declared_areas():
        if area.group and area.group[0] in by_group:
            by_group[area.group[0]]["lit_in"].append(area.key)
            continue
        pill = {"path": area.path, "area": area.key, "lit_in": [area.key],
                "group": area.group[0] if area.group else "",
                "title": area.title, "badge": area.badge,
                "label": area.group[1] if area.group else (area.label or area.key)}
        pills.append(pill)
        if area.group:
            by_group[area.group[0]] = pill
    return pills


def badges(pill: dict, status) -> list[tuple[str, str]]:
    """The counters beside one pill, from the page's status strip.  A badge
    function that fails costs the page its counter, not the page."""
    if not pill["badge"]:
        return []
    try:
        return list(modules.load(pill["badge"])(status or {}))
    except Exception:
        return []


def tools(path: str = "") -> list[dict]:
    """The entries of the "Narzędzia" menu, the same on every page; `on` marks
    the one whose pages `path` is on."""
    return [{"href": tool.path, "label": tool.label, "title": tool.title,
             "on": bool(path) and path.startswith(tool.prefixes or (tool.path,))}
            for tool in modules.declared_tools()]


def area_css() -> str:
    """The accents the modules give their areas, as the rules that tint a
    page of the area (`body.obszar-<key>`) in both themes.  The colours are
    checked to be `#rrggbb`, since they end up in a stylesheet."""
    import re
    ok = re.compile(r"#[0-9a-fA-F]{6}")
    light, dark = [], []
    for area in modules.declared_areas():
        if not area.accent or not all(ok.fullmatch(c) for c in area.accent) \
                or not re.fullmatch(r"[A-Za-z0-9_-]+", area.key):
            continue
        accent, soft, accent_dark, soft_dark = area.accent
        light.append(f"body.obszar-{area.key} {{ --accent: {accent}; --accent-soft: {soft}; }}")
        dark.append(f"body.obszar-{area.key} {{ --accent: {accent_dark}; --accent-soft: {soft_dark}; }}")
    # Dark twice: under the system's dark unless the reader chose light, and
    # whenever the reader chose dark (`data-theme`, the header's switch).
    themed = [rule.replace("body.", ':root:not([data-theme="light"]) body.', 1) for rule in dark]
    chosen = [rule.replace("body.", ':root[data-theme="dark"] body.', 1) for rule in dark]
    return ("\n".join(light) + "\n@media (prefers-color-scheme: dark) {\n" + "\n".join(themed)
            + "\n}\n" + "\n".join(chosen) + "\n")


def task_tabs(path: str = "") -> list[dict]:
    """The tabs of the "Zadania" area: what runs now (`Kolejka`), who moves each text on
    (`Automaty`), the tabs the modules bring (`Module.task_tabs`, e.g. mass download), and the
    rhythm and limits last, since a newcomer rarely needs them.

    One list for every page of the area, so that the bar looks the same wherever you are.
    `on` marks the tab `path` belongs to: its own page, a page below it, or - for the rhythm
    - the page of the limit on parallel jobs, which lives under the settings' address.
    """
    core = [(10, "/zadania", "Kolejka", "co program robi teraz", ()),
            (20, "/automaty", "Automaty", "czy wszystko dzieje się samo", ()),
            (90, "/harmonogram", "Rytm i limity", "kiedy program pracuje sam",
             ("/ustawienia/kolejka",))]
    # A module's tab may bring a fourth item, the few words the bar shows under its name.
    entries = core + [(tab[0], tab[1], tab[2], tab[3] if len(tab) > 3 else "", ())
                      for _module, tab in modules.contributions("task_tabs")]
    return [{"path": tab_path, "label": label, "title": title,
             "on": any(path == own or path.startswith(own + "/") for own in (tab_path, *more)),
             "here": path == tab_path or path.startswith(tab_path + "/")}
            for _order, tab_path, label, title, more in sorted(entries, key=lambda e: e[0])]


def settings_tabs() -> list[dict]:
    """The settings' tabs: each module's own, then the core's modules, packages and queue panels.
    The first is where the bar's "Ustawienia" leads."""
    tabs = [{"path": path, "label": label}
            for _module, (_order, path, label) in sorted(
                modules.contributions("settings_pages"), key=lambda pair: pair[1][0])]
    # The core's own in the order a newcomer needs them: what is installed
    # first, the tuning of the queue - environment variables, memory - last.
    # Where no module brings a tab, the first is where "Ustawienia" opens.
    tabs += [{"path": "/ustawienia/moduly", "label": "Moduły"},
             {"path": "/ustawienia/pliki", "label": "Pliki"}]
    # The journals' pages belong to the core but their tabs do not: they serve
    # reviewers who move decisions between computers and people comparing
    # parser versions, which a reader of the public release is not.  A module
    # that serves them offers the tabs as `settings_pages`; the pages stay
    # reachable by address.
    return tabs


def sub_areas(current: str) -> list[dict]:
    """The second row under the header: the areas that share a pill, when `current` is in one
    that has more than one.  Where a group has a single area - the first release has no module
    of base texts - there is nothing to choose between, and the row is not drawn."""
    mine = next((area for area in modules.declared_areas() if area.key == current and area.group), None)
    if mine is None:
        return []
    members = [area for area in modules.declared_areas()
               if area.group and area.group[0] == mine.group[0]]
    if len(members) < 2:
        return []
    return [{"key": area.key, "label": area.label or area.key, "path": area.path,
             "title": area.title, "on": area.key == current} for area in members]
