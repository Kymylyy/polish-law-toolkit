"""The tekst-ujednolicony area: which publication is read, and the bar around it.

The same handlers as the core's, mounted a second time under
`/ujednolicone/{publisher}/{year}/{position}` (`routes/unified_act`).  What
makes them answer for this area is two functions in `navigation` that look at
`AREA` and come here: `viewing` resolves a `?wersja=` to a stored text instead
of a date or a rendition, and `nav` builds the bar of this area rather than
the core's.  Nothing else in a handler knows which area it is in.

The register (`unified.registry`) is what makes "version k of n" mean
something; an act that has never been looked at has no publications and is
read as its one current text, without a version bar to say otherwise.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace

from fastapi import HTTPException

from polish_law_toolkit import modules
from polish_law_toolkit.modules import hooks
from polish_law_toolkit.modules.unified.hooks import ACT_FORMS, ACT_TABS, ActRef
from polish_law_toolkit.db import Database
from polish_law_toolkit.identity.dated import Resolution
from polish_law_toolkit.kinds import UNIFIED_ARCHIVE_KIND
from polish_law_toolkit.web.navigation import AREA, Area, Nav, Tab, Viewing, unified_url
from polish_law_toolkit.web.status import describe_run

#: The second row of the bar, while one of these is the page: what is asked
#: of the text being read, as against the act around it.
REVIEW_TABS = (
    ("/kontrola", "Podsumowanie"),
    ("/roznice", "● Różnice z PDF"),
    ("/pominiete", "Pominięte"),
    ("/cytaty", "Urwane cytaty"),
    ("/poprawki", "Poprawki użytkownika"),
    ("/wizualna", "OCR"),
)


@dataclass(frozen=True, slots=True)
class UnifiedArea(Area):
    """The tekst-ujednolicony area, as `navigation.viewing` and `nav` see it."""

    #: `?wersja=`: the ordinal of the publication asked for, `None` for the
    #: current one.
    wersja: int | None = None
    #: `?tekst=`: the id of another stored text of the act - the original, an
    #: announced consolidated text - asked for in place of the tekst
    #: ujednolicony.  Also what an act with no tekst ujednolicony is read as.
    tekst: int | None = None

    def viewing(self, db, publisher: str, year: int, position: int) -> Viewing:
        return unified_viewing(db, publisher, year, position, self.wersja, self.tekst)

    def nav(self, db, view: Viewing, active: str = "") -> Nav:
        return unified_nav(db, view, active)


async def unified_area(wersja: int | None = None, tekst: int | None = None):
    """The router-level dependency that puts a request in this area.

    A generator, so the variable is put back when the request ends.  `async`
    on purpose: a synchronous dependency runs on a pool thread with a copy of
    the context, and what it set would never reach the handler.
    """
    token = AREA.set(UnifiedArea(wersja or None, tekst or None))
    try:
        yield
    finally:
        AREA.reset(token)


def _current_ordinal(publications, current_text) -> int:
    """Which publication the act's current `U` row was read from, 0 if none is registered to it."""
    for pub in publications:
        if pub["text_id"] == current_text["id"]:
            return int(pub["ordinal"])
    return 0


def other_forms(db: Database, act) -> list:
    """The act's stored texts that are not its tekst ujednolicony, as the modules that store them offer them.

    Oldest first, the order in which the law was made.  Texts a module built out of
    others and the archived readings of the tekst ujednolicony are not offered: the
    first are that module's to show, the second are versions.
    """
    got = hooks.gather(ACT_FORMS, db, [ActRef(act["id"], act["eli"])])
    return [form for _module, answer in got for form in answer.get(act["eli"], [])]


def form_label(text, forms=()) -> str:
    """What a stored text is called on the bar: the module's own word, or the tekst ujednolicony."""
    form = next((f for f in forms if int(f.text_id) == int(text["id"])), None)
    return form.label if form is not None else "Tekst ujednolicony"


#: Where the tekst ujednolicony came from, in the words the "Tekst aktu" strip says them: a
#: file the source served, which the program only read.
ORIGIN = {
    "unified": "Pobrany ze źródła: PDF tekstu ujednoliconego z serwisu Sejmu. "
               "Program go tylko odczytał i podzielił na jednostki, treści nie zmieniał.",
}


def text_axis(db: Database, act, view, base: str, chosen, current, forms=()) -> list:
    """The act's source texts in the order the law was made, for the "Tekst aktu" strip.

    The other forms the modules offer by date, then the tekst ujednolicony last: it is
    the newest state, and the one an act opens at.  Each node says what it is, when,
    where it came from and whether it is the one on screen, so that a reader never has
    to infer the kind of text from the page around it.
    """
    on_screen = int(view.text["id"])
    nodes = []
    for form in forms:
        nodes.append(SimpleNamespace(
            kind=form.kind, label=form.short, date=form.date, title=form.title,
            origin=form.origin, official=form.official,
            href=unified_url(base, 0, 0, "", tekst=form.text_id), active=int(form.text_id) == on_screen))
    if current is not None:
        seen = (chosen["first_seen_at"][:10] if chosen is not None and current["id"] == view.text["id"]
                else "")
        nodes.append(SimpleNamespace(
            kind="unified", label="Ujednolicony", date=f"u źródła od {seen}" if seen else "",
            title="Tekst ujednolicony Kancelarii Sejmu", origin=ORIGIN["unified"], official=False,
            href=base, active=int(current["id"]) == on_screen or (
                chosen is not None and int(view.text["id"]) == int(chosen["text_id"] or 0))))
    return nodes


def unified_viewing(db: Database, publisher: str, year: int, position: int,
                    wersja: int | None, tekst: int | None = None) -> Viewing:
    """The act's tekst ujednolicony - the current one, or the numbered publication asked for.

    Any other stored text of the act can be read the same way (`?tekst=`), and
    an act that has no tekst ujednolicony is opened at the best it has: the
    newest announced consolidated text, else the original.  The page used to
    answer such an act with "no text", although the program held the law as
    it was passed.
    """
    act = db.get_act(f"{publisher.upper()}/{year}/{position}")
    if act is None:
        raise HTTPException(404, "Tego aktu nie ma jeszcze w programie. Dodaj go na stronie "
                                 "„Polskie akty prawne”, podając jego adres.")
    current = db.unified_text(act["id"])
    others = other_forms(db, act)
    text = None
    if tekst:
        form = next((f for f in others if int(f.text_id) == int(tekst)), None)
        text = db.get_text(form.text_id) if form is not None else None
        if text is None and current is not None and int(current["id"]) == int(tekst):
            text = current
        if text is None:
            raise HTTPException(404, "Ten akt nie ma takiego tekstu.")
    elif current is None:
        if not others:
            raise HTTPException(404, "Ten akt nie ma pobranego żadnego tekstu. Dodaj go na "
                                     "stronie „Polskie akty prawne”.")
        preferred = [f for f in others if f.fallback]
        text = db.get_text((preferred[-1] if preferred else others[0]).text_id)
    if text is None:
        text = current
        if wersja:
            publication = db.unified_publication(act["id"], wersja)
            if publication is None:
                raise HTTPException(404, f"Ten akt nie ma wersji {wersja} tekstu ujednoliconego.")
            if publication["text_id"] is None or db.get_text(publication["text_id"]) is None:
                raise HTTPException(
                    404, f"Wersja {wersja} jest zarchiwizowana, ale jeszcze nieodczytana. "
                         "Odczytaj ją na stronie „Aktualność u źródła”.")
            text = db.get_text(publication["text_id"])
    return Viewing(
        act=act, text=text, resolution=Resolution(None, None, "exact"), versions=[],
        current=True, outstanding_checks=db.outstanding_checks(text["id"]),
        wydanie="", placed=False)


#: The parts of `asked_of_a_person` in words, for the breakdown beside the one
#: number: one, few, many.
PART_WORDS = {
    "/roznice": ("różnica z PDF", "różnice z PDF", "różnic z PDF"),
    "/kontrola": ("sprawdzenie", "sprawdzenia", "sprawdzeń"),
    "/poprawki": ("poprawka", "poprawki", "poprawek"),
    "/wizualna": ("miejsce OCR", "miejsca OCR", "miejsc OCR"),
}


def asked_of_a_person(db: Database, act_id: int, text_id: int, archival: bool = False,
                      cards: dict | None = None) -> dict[str, int]:
    """What each part of one text's kontrola asks of a person, by the tab that shows it.

    Counted once and shown everywhere a number about the text is: on each tab,
    summed on "Kontrola", in the version bar, on the list of publications and
    on the inventory of every act.  It used to be counted four ways in as many
    places - outstanding checks in one, open differences in another, the
    provisions they mark in a third - so a reader saw 6, 17, 18 and 33 about
    the same text and could only conclude the program was wrong.  Now the sum
    of this is the one number, and the tabs say what it is made of.

    The summary leaves out the checks settled by approving differences, which
    the differences tab already counts.  An archived publication is never
    rebuilt, so corrections are not asked of it.  `cards` are the counts of
    the differences tabs when the caller has them already.
    """
    from polish_law_toolkit.verify.structural import DIFF_BACKED_CHECKS
    from polish_law_toolkit.visual.check import ocr_attention
    from polish_law_toolkit.web.routes.review import _tabs
    return {
        "/kontrola": db.outstanding_checks(text_id, without=sorted(DIFF_BACKED_CHECKS)),
        "/roznice": (cards or _tabs(db.diff_verdicts(text_id), None)["karty"])["uwaga"],
        "/poprawki": 0 if archival else db.correction_summary(act_id)["open"],
        "/wizualna": ocr_attention(db, act_id, text_id),
    }


def unified_nav(db: Database, view: Viewing, active: str = "") -> Nav:
    """The bar of the area: Treść, Wersje, Kontrola, Eksport, Aktualność u źródła."""
    act = view.act
    base = f"/ujednolicone/{act['publisher']}/{act['year']}/{act['position']}"
    area = AREA.get()
    publications = db.unified_publications(act["id"])
    current = db.unified_text(act["id"])
    current_ordinal = _current_ordinal(publications, current) if current else 0
    chosen = next((p for p in publications if p["text_id"] == view.text["id"]), None)
    ordinal = int(chosen["ordinal"]) if chosen is not None else current_ordinal
    archival = bool(view.text["kind"] == UNIFIED_ARCHIVE_KIND
                    or (ordinal and current_ordinal and ordinal != current_ordinal))
    param = int(area.wersja or 0) if area is not None else 0
    # Another form of the act's text than the tekst ujednolicony: no registry of
    # publications and no source check belong to it, and every link keeps
    # naming it.
    forms_offered = other_forms(db, act)
    other_form = any(int(f.text_id) == int(view.text["id"]) for f in forms_offered)
    tekst_param = int(area.tekst or 0) if area is not None else 0
    if other_form:
        ordinal = 0
        archival = False
    forms = ([SimpleNamespace(label="Tekst ujednolicony", text_id=int(current["id"]),
                              href=base, active=not other_form)] if current else [])
    for form in forms_offered:
        forms.append(SimpleNamespace(
            label=form.label, text_id=int(form.text_id),
            href=unified_url(base, 0, 0, "", tekst=form.text_id),
            active=other_form and int(form.text_id) == int(view.text["id"])))

    last = db.last_unified_sighting(act["id"])
    latest = (next((p for p in publications if p["id"] == last["publication_id"]), None)
              if last else None)
    waiting = [p for p in db.pending_unified_reads([act["id"]])]
    sightings = db.unified_sightings(act["id"])
    periods: dict[int, list] = {}
    for period in sightings:
        periods.setdefault(int(period["publication_id"]), []).append(period)
    last_check = db.last_unified_check(act["id"])

    u = SimpleNamespace(
        publications=publications, periods=periods, count=len(publications),
        ordinal=ordinal, current_ordinal=current_ordinal, chosen=chosen,
        archival=archival,
        # The newest the source serves, when it is not what the act shows:
        # downloaded and waiting to be read.  What the "Odczytaj teraz" banner
        # on the text is about.
        latest=latest, waiting=waiting,
        newer_waiting=next((p for p in waiting if latest is not None
                            and p["id"] == latest["id"]), None),
        last_check=last_check, forms=forms, other_form=other_form,
        form=form_label(view.text, forms_offered),
        axis=text_axis(db, act, view, base, chosen, current, forms_offered),
    )
    u.on_screen = next((n for n in u.axis if n.active), None)

    def href(suffix: str) -> str:
        if suffix == "/dokumenty":
            return base + suffix
        if tekst_param:
            return unified_url(base, 0, 0, suffix, tekst=tekst_param)
        return unified_url(base, ordinal, param, suffix)

    asked = asked_of_a_person(db, act["id"], view.text["id"], archival)
    explained = {
        "/kontrola": "sprawdzeń importu do przejrzenia",
        "/roznice": "różnic z PDF wymaga uwagi",
        "/poprawki": "poprawek użytkownika czeka na przebudowę lub przestało pasować",
        "/wizualna": "stron lub wyjaśnień OCR do przejrzenia",
    }

    def says(suffix: str) -> str:
        return f"{asked[suffix]} {explained[suffix]}"

    total = sum(asked.values())
    more = [tab for _module, answer in hooks.gather(ACT_TABS, db, [ActRef(act["id"], act["eli"])])
            for tab in answer.get(act["eli"], [])]
    u.extra_tabs = [tab for tab in more if tab.footer and tab.badge]
    badges = {"/zrodlo": (len(waiting), True), "/kontrola": (total, True),
              **{tab.suffix: (tab.badge, tab.warn) for tab in more}}
    tabs = []
    for suffix, label, hint in (
        ("/dokumenty", "Dokumenty", "Wszystkie teksty tego aktu i wszystko, co można z nimi zrobić: pobrać, sprawdzić, odczytać."),
        ("", "Treść", "Tekst ujednolicony wybranej wersji."),
        ("/wersje", "Wersje", "Każdy PDF, jaki źródło udostępniało, i okresy, w których go widziano."),
        *((tab.suffix, tab.label, tab.hint) for tab in more),
        ("/kontrola", "Kontrola", "Czy odczyt zgadza się z PDF-em: różnice, pominięte wiersze, urwane cytaty, poprawki użytkownika, OCR."),
        ("/metadane", "Metadane", "Przypisy Kancelarii Sejmu, adnotacje na marginesie i powiązania z innymi aktami."),
        ("/zmiany", "Zmiany", "Tekst w trybie zmian śledzonych: co od wybranego dnia przestaje obowiązywać, co zaczyna i który akt zmienia."),
        ("/eksport", "Eksport", "Wybrana wersja i jej oryginalny PDF."),
        ("/zrodlo", "Aktualność u źródła", "Kiedy ostatnio sprawdzono, co źródło udostępnia, i co z tego odczytano."),
    ):
        badge, warn = badges.get(suffix, (0, False))
        if other_form and suffix in ("/wersje", "/zrodlo"):
            tabs.append(Tab(label=label, href="", active=False, disabled=True,
                            why="Rejestr wersji i sprawdzanie u źródła dotyczą tekstu ujednoliconego."))
            continue
        in_check = suffix == "/kontrola" and active in tuple(s for s, _ in REVIEW_TABS)
        if suffix == "/kontrola" and total:
            hint = f"{hint} Do przejrzenia: " + "; ".join(says(s) for s in asked if asked[s]) + "."
        tabs.append(Tab(label=label, href=href(suffix), active=(suffix == active) or in_check,
                        badge=badge, warn=warn, title=hint))
    in_review = active in tuple(s for s, _ in REVIEW_TABS)
    review_tabs = []
    if in_review:
        for suffix, label in REVIEW_TABS:
            # Corrections are made against the text the next import will
            # rebuild; an archived publication is never rebuilt, so offering
            # to correct it would be a button that changes nothing.
            if suffix == "/poprawki" and archival:
                review_tabs.append(Tab(label=label, href="", active=False, disabled=True,
                                       why="Poprawki użytkownika dotyczą tylko wersji bieżącej."))
                continue
            # Each tab's own count of what waits for a person; "Kontrola" above
            # shows their sum.  The quotations are a detail of one check the
            # summary already counts.
            review_tabs.append(Tab(label=label, href=href(suffix), active=suffix == active,
                                   badge=asked.get(suffix, 0), warn=True,
                                   title=says(suffix) if asked.get(suffix) else ""))
    return Nav(
        act=act, base=base, at="", wydanie="", tabs=tabs, review_tabs=review_tabs,
        running=db.running_run_for_act(act["id"]),
        jobs=tuple(describe_run(r) for r in db.live_runs_for_act(act["id"])),
        completeness=None, summary=None,
        area="u", wersja=ordinal, wersja_param=param, tekst_param=tekst_param, u=u, attention_total=total,
        attention_parts=tuple((asked[suffix], *PART_WORDS[suffix])
                              for suffix in PART_WORDS if asked.get(suffix)),
        # Only where another module is on to offer one.
        switch=((offered[0], f"/act/{act['publisher']}/{act['year']}/"
                             f"{act['position']}{offered[1]}")
                if (offered := modules.act_switch()) else None),
    )

