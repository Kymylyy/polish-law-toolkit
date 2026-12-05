"""Which act, which version, and how to get to the next view.

`Viewing` is the answer to "what is this page about": the act, the version being
read, and the date it was asked for.  Every act view needs it, every act view
used to work it out slightly differently, and three of the seven were reachable
only by typing a URL because each template wrote its own strip of links.
"""

from __future__ import annotations

from polish_law_toolkit.db._row import Row

import re
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import urlencode
from typing import Any
from fastapi import HTTPException

from ..db import Database
from ..completeness import assess
from ..jobs import labels
from .. import modules
from . import kinds
from .status import describe_run
from ..identity.dated import close_ranges, interval_of, version_at


#: What `?wydanie=` calls the act's own tekst ujednolicony.  A word rather
#: than its rendition code `U`, because that code also names the printing an
#: other printing of an act is read from - see `Database.unified_text`.
CURRENT_EDITION = "ujednolicony"


class Area:
    """An area of the interface a request can be in, other than the act's own.

    `None` in `AREA` is the act's own (`/act/...`), the original and still the
    default; a module's area - the tekst ujednolicony's (`/ujednolicone/...`,
    `web.unified_view.UnifiedArea`) - mounts the same handlers under its own
    prefix (`routes/unified_act`).  Those handlers call `viewing` and `nav`
    as they always did, and it is here that the answer differs: the area the
    request is in answers both.  It is set by a dependency on the router that
    mounts them, so that no handler's signature grew a parameter for it (see
    `web/deps.py` for why that matters), and read nowhere but these two
    functions.  A subclass, rather than a flag, so that the core never names
    the module whose area it is.
    """

    def viewing(self, db: "Database", publisher: str, year: int,
                position: int) -> "Viewing":
        raise NotImplementedError

    def nav(self, db: "Database", view: "Viewing", active: str = "") -> "Nav":
        raise NotImplementedError


AREA: ContextVar[Area | None] = ContextVar("sejm_area", default=None)


#: The views that are about **one text**, and so keep `?wydanie=` in their
#: links.  The other views are about the act or about a span of dates;
#: carrying a rendition onto them would put a parameter in the address that
#: selects nothing, which is worse than dropping it.
TEXT_VIEWS = ("/metadane", "/kontrola", "/roznice", "/unit/", "/tozsamosc", "/pdf", "/export.zip",
              "/eksport", "/strona/", "/pominiete", "/cytaty", "/wizualna", "/poprawka")


def _selects_a_text(suffix: str) -> bool:
    """Whether `?wydanie=` means anything at this view."""
    return suffix == "" or any(suffix.startswith(view) for view in TEXT_VIEWS)


def area_of(request) -> str:
    """Which area a page belongs to, for the header: the key an area declares
    (`modules.Area`), or none.

    Read off the path rather than passed down by every handler, because the
    header is drawn by the layout for pages - the job queue, the search, an
    error - that are in neither area, and those must not be tinted as though
    they were.
    """
    path = request.url.path
    for area in modules.declared_areas():
        if any(re.search(pattern, path) for pattern in area.patterns):
            return area.key
    for area in modules.declared_areas():
        if any(path.startswith(prefix) for prefix in area.prefixes):
            return area.key
    for tool in modules.declared_tools():
        if tool.area and any(path.startswith(prefix) for prefix in tool.prefixes):
            return tool.area
    for module in modules.active():
        for prefix, area in module.area_prefixes:
            if path.startswith(prefix):
                return area
    return ""


def safe_back(raw: str | None, default: str) -> str:
    """Where a form asked to return to, if that is somewhere in this application's own areas.

    A `wroc` field is part of the request and so is the attacker's to fill:
    `https://elsewhere/` or `//elsewhere/` would turn a POST into an open
    redirect.  Only a path that starts in one of the areas (the modules name
    theirs, `Module.area_prefixes`) - and has no host, scheme or backslash in
    it - is honoured; anything else is the default.
    """
    value = (raw or "").strip()
    # The core owns the act's own address; besides it a form may return to
    # the areas that are views of the same law (those sharing a group).
    keys = {area.key for area in modules.declared_areas() if area.group}
    prefixes = ("/act/",) + tuple(
        prefix for area in modules.declared_areas() if area.key in keys
        for prefix in area.prefixes) + tuple(
        prefix for tool in modules.declared_tools() if tool.area in keys
        for prefix in tool.prefixes) + tuple(
        prefix for module in modules.active() for prefix, area in module.area_prefixes
        if area in keys)
    if (value.startswith(prefixes)
            and not value.startswith("//") and chr(92) not in value
            and "://" not in value and ".." not in value
            and not any(c in value for c in chr(13) + chr(10))):
        return value
    return default


def search_scope(view, every: bool, dated: bool = True) -> str:
    """What `/search` actually searched, in words, for the page to print.

    A search that quietly narrows is a search that lies about its zeroes.
    `dated` is whether the installation holds versions placed in time at all;
    without them an act has one text to search, and talk of "a version for a
    day" offers what is not there.
    """
    if every:
        return "wszystkie wersje wszystkich wybranych aktów — ten sam przepis może się powtórzyć"
    if view is None and not dated:
        return "bieżący tekst ujednolicony każdego aktu w programie"
    if view is None:
        return ("po jednej wersji na akt — tej obowiązującej dziś. "
                "Wybierz akt, żeby przeszukać jego tekst ujednolicony albo wersję na dzień.")
    if view.current:
        return "tekst ujednolicony (stan na dziś) — ten sam, który otwiera stronę aktu"
    if not view.placed:
        # Named by what it is, not by its ELI letter: "wydanie T" was a code.
        return (f"inny plik PDF ({view.text['text_type_label']}) — bez daty "
                "obowiązywania, więc nie pokazuje stanu prawnego na żaden dzień")
    kind = kinds.KINDS[kinds.kind_of(view.text["kind"])].label
    return f"{kind} obowiązująca od {view.text['valid_from'] or '—'}"


def _act_and_texts(db: Database, publisher: str, year: int, position: int):
    """The act and every text of it, or the 404 that says what is missing.

    `Database.primary_text` is `get_texts(...)[0]`, so a caller that wants the
    primary text and the list reads the list once and takes the first row,
    instead of asking for the same rows twice.
    """
    act = db.get_act(f"{publisher.upper()}/{year}/{position}")
    if act is None:
        raise HTTPException(404, "Tego aktu nie ma jeszcze w programie. Zaimportuj go na stronie głównej, "
                                 "podając jego adres, np. „Dz.U. 1992 nr 21 poz. 86”.")
    texts = db.get_texts(act["id"])
    if not texts:
        raise HTTPException(404, "Ten akt jest w programie, ale nie ma jeszcze żadnego pobranego tekstu. "
                                 "Pobierz go ze strony głównej albo ze strony stanu aktu.")
    return act, texts


def text_extras(db: Database, text, view) -> dict:
    """What the modules add to a page about one text (`Module.text_extras`).

    The pages of one text belong to the core and are the same in every area;
    a module adds what only it knows about the text.  A key a module does not add is simply absent, and the
    templates read it as nothing to show.
    """
    from .. import modules

    extras: dict = {}
    for provide in modules.loaded("text_extras"):
        extras.update(provide(db, text, view))
    return extras


def unit_marks(db: Database, text_id: int) -> dict:
    """What the modules mark beside the provisions of one text (`Module.unit_marks`).

    The reading pages mark a provision whose import nobody approved (⚠) and
    one whose pairing nobody confirmed (⇄) from the core's own tables; a
    module adds its own mark by name.  `_units.html` takes a
    mark nobody added as none.
    """
    from .. import modules

    marks: dict = {}
    for provide in modules.loaded("unit_marks"):
        marks.update(provide(db, text_id))
    return marks


def act_or_404(db: Database, publisher: str, year: int, position: int):
    act, texts = _act_and_texts(db, publisher, year, position)
    return act, texts[0]


@dataclass(frozen=True)
class Viewing:
    """An act as at some date, and how sure we are that this is it."""

    act: Row
    text: Any
    resolution: Any
    versions: list
    #: Whether `text` is the act's tekst ujednolicony rather than a version
    #: placed in time.  The distinction matters on screen: this text is the
    #: state now and has no date it runs from, so a page must not present it as
    #: the answer to "what did the act say on such-and-such a day".
    current: bool = False
    #: Findings on this text that failed and nobody has settled.  A marking,
    #: never a filter: the version is served whatever this says, which is the
    #: rule the whole application follows (see the README, "Nothing is
    #: withheld for being unreviewed") and the reason `/kontrola` has a button
    #: that says *zbadane* rather than one that says *usuń*.
    outstanding_checks: int = 0
    #: The `?wydanie=` token that chose this text, empty when the date chose
    #: it.  Carried so every link off this page can keep pointing at the same
    #: rendition, the way `at` keeps pointing at the same day.
    wydanie: str = ""
    #: Whether `text` is a dated version of the act at all.  False for a rendition
    #: `import_original` read and passed over: stored whole, inspectable, and
    #: not a moment in the act's life - a page showing one must say so rather
    #: than let it read as the act on some day.
    placed: bool = True
    #: The base text opening the interval this version falls in, as its
    #: `valid_from`.  A module that measures things over an interval rather
    #: than a version uses it to link a version to its own figure: linking by
    #: the version's own date reaches nothing, since a version built from a
    #: change starts on the day that change took effect and an interval
    #: starts on the day a text was published.  Empty where there is no base.
    base_interval: str = ""

    @property
    def at(self) -> str:
        """The date being viewed, for keeping links on the same date."""
        asked = self.resolution.asked
        return asked.isoformat() if asked else ""

    @property
    def query(self) -> str:
        return f"?na={self.at}" if self.at else ""


@dataclass(frozen=True)
class Choice:
    """Which stored text a date and a rendition select, and how.

    The answer `viewing` is built on, separated from the database work that
    fetches the rows - because the static export has to name a file for a URL
    like `?na=2015-06-01` **before** it renders anything, and the one thing it
    may not do is work that out by a second set of rules.  An export that put a
    2015 page at the file name of the 2011 version would be wrong in a way no
    page on it could show.

    Everything here is a pure function of rows already in hand, so the export
    resolves thousands of URLs without a query and the two answers cannot
    drift.
    """

    text: Any
    resolution: Any
    versions: list
    current: bool
    placed: bool
    wydanie: str


def choose_text(texts: list, unified: Any, renditions: dict, primary: Any,
                na: str | None = None, wydanie: str | None = None) -> Choice:
    """Resolve a date and a rendition against rows already fetched.

    `texts` is every `act_texts` row of the act, `unified` what
    `Database.unified_text` returns, `renditions` the unplaced ones by their
    rendition code (upper case), `primary` the fallback `Database.primary_text`
    gives.  `viewing` below reads all four from the database and calls this;
    the export builds them once per act and calls it per URL.

    The rules themselves are documented on `viewing`, which is where a reader
    looks for them.
    """
    versions = close_ranges(texts)
    resolution = version_at(texts, na)
    asked = (wydanie or "").strip()
    rendition = renditions.get(asked.upper()) if asked and asked != CURRENT_EDITION else None
    on_current = (unified is not None and rendition is None
                  and (asked == CURRENT_EDITION or (not asked and na is None)))
    text = rendition or (unified if on_current else (
        resolution.version or (versions[0] if versions else primary)))
    return Choice(
        text=text, resolution=resolution, versions=versions, current=on_current,
        # What was *asked for*, not what was resolved.  The current text is
        # also what the bare act URL means, so stamping
        # `?wydanie=ujednolicony` onto every link of an act that has one would
        # put a parameter in fifty addresses to say what their absence already
        # says - the same reason `at` is the date asked rather than the date
        # resolved.
        wydanie=(CURRENT_EDITION if asked == CURRENT_EDITION and on_current
                 else (asked.upper() if rendition is not None else "")),
        placed=rendition is None and not on_current,
    )


def viewing(db: Database, publisher: str, year: int, position: int,
             na: str | None = None, wydanie: str | None = None) -> Viewing:
    """Resolve an act, a date and a rendition to one stored text.

    Two ways of asking, because an act holds two kinds of text.  `na` names a
    **day** and is answered from the dated versions.
    `wydanie` names a **rendition** and is answered from the ones that are not:
    `ujednolicony` for the act's own current text, or an API rendition code
    (`U`/`T`/`O`/`I`/`H`) for a printing `import_original` read and passed over.
    Until this, a date was the only way to ask, so of DU/2024/1685's five
    stored texts two were reachable, one only by dropping the date entirely,
    and two - each with its full units, kontrola and differences - by no URL at
    all.

    A date we cannot answer exactly is not answered silently: the version shown
    is the nearest one before it and the page says which, rather than presenting
    an approximation as if it were the act on that day.

    With no date and no rendition asked, the act opens at its **tekst
    ujednolicony** where it has one - the Kancelaria's current text, which by
    construction is later than any dated version and is what "the act as it
    stands" means.  Until now the no-date case fell through to the newest dated
    version, so for the VAT act the interface served a 2023 text of
    4 386 provisions while holding a 4 532-provision current text that no URL
    could reach.

    A date, though, is still answered from the dated versions alone.  The tekst
    ujednolicony carries no validity range, so it cannot say what the act said
    on a given day, and offering it as though it could would be the one mistake
    this application must not make.  That is why it is shown as an undated
    row rather than by giving it a `valid_from`: the row is a view, and this
    resolution is unchanged by it.
    """
    area = AREA.get()
    if area is not None:
        return area.viewing(db, publisher, year, position)
    act, texts = _act_and_texts(db, publisher, year, position)
    primary = texts[0]
    asked = (wydanie or "").strip()
    renditions = {}
    if asked and asked != CURRENT_EDITION:
        found = db.unplaced_rendition(act["id"], asked.upper())
        if found is None:
            # Not a fall-through to the date.  `?wydanie=` names a particular
            # stored file, and quietly serving a different text under that
            # address is exactly the confusion this parameter exists to end.
            held = ", ".join(sorted(
                t["text_type"] for t in texts if t["kind"] is None
            )) or "brak"
            raise HTTPException(
                404,
                f"Ten akt nie ma nieumieszczonego wydania „{asked}”. "
                f"Wydania nieumieszczone: {held}.")
        renditions[asked.upper()] = found
    chosen = choose_text(texts, db.unified_text(act["id"]), renditions, primary,
                         na, wydanie)
    text = chosen.text
    return Viewing(act=act, text=text, resolution=chosen.resolution,
                   versions=chosen.versions,
                   current=chosen.current,
                   outstanding_checks=db.outstanding_checks(text["id"]),
                   wydanie=chosen.wydanie,
                   placed=chosen.placed,
                   # `versions` is already in hand, so this is one pass over a
                   # dozen rows rather than a query.
                   base_interval=interval_of(chosen.versions, text))


def act_url(base: str, at: str, suffix: str = "", wydanie: str = "",
            **params: Any) -> str:
    """One act URL, on the date and rendition being read unless told otherwise.

    `na` goes first so a link reads the way it is meant to be understood: this
    view, on this date.  `wydanie` follows it, and only where it selects
    anything (`_selects_a_text`) - and never beside an explicit `na`, since a
    day and a rendition are two answers to one question and a link may not ask
    both.
    """
    query: dict[str, Any] = {"na": at}
    query.update(params)
    if wydanie and _selects_a_text(suffix) and not params.get("na"):
        query["wydanie"] = wydanie
        # A rendition is not a dated version, so it has no day to carry.
        query["na"] = ""
    pairs = [(key, str(value)) for key, value in query.items()
             if value not in (None, "", False)]
    return base + suffix + ("?" + urlencode(pairs) if pairs else "")


def unified_url(base: str, ordinal: int, param: int, suffix: str = "", **params: Any) -> str:
    """One address in the tekst-ujednolicony area.

    The date and the rendition do not exist here - a publication is chosen by
    its number - so `na` and `wydanie` are dropped rather than carried, and
    `wersja` is carried only where a publication other than the current one is
    being read.  The PDF is the archived file of the publication, not the
    cached download, so `/pdf` is mapped to the address that serves it.
    """
    params.pop("na", None)
    params.pop("wydanie", None)
    if suffix == "/pdf" and ordinal:
        return f"{base}/wersje/{ordinal}/pdf"
    query: dict[str, Any] = {"wersja": param or ""}
    query.update(params)
    pairs = [(key, str(value)) for key, value in query.items()
             if value not in (None, "", False)]
    return base + suffix + ("?" + urlencode(pairs) if pairs else "")


@dataclass(frozen=True)
class Tab:
    """One act view, as it appears in the navigation."""

    label: str
    href: str
    active: bool
    badge: int = 0
    #: Whether the badge counts work outstanding rather than merely how much
    #: there is - the difference between "14 versions" and "9 to settle".
    warn: bool = False
    #: Which world this view belongs to.  Checking that an import is faithful to
    #: its PDF and checking something built from it are different questions
    #: about different material, and they look alike on screen unless the
    #: navigation says otherwise.
    group: str = ""
    #: A view with nothing to show yet.  Rendered as plain text rather than a
    #: link, with `why` saying what to fetch - hiding it would read as a missing
    #: feature, and leaving it live sends the reader to an empty page.
    disabled: bool = False
    why: str = ""
    #: A tooltip for the link itself, beyond what the group divider already
    #: says - two views that look like two ways to the same review are not.
    title: str = ""


@dataclass(frozen=True)
class Nav:
    """Every view of one act, as links that already carry the date being read.

    Built here rather than in the templates for one reason: the date is the
    whole point of reading an act at a moment, and it was being dropped by
    nearly every link.  `?na=` appeared in two hrefs out of about fifty, so
    opening the act as it stood in 1993 and clicking anything returned the
    reader to the current text without a word.

    Composing act URLs in one place makes carrying the date the default rather
    than something each of eleven templates has to remember.
    """

    act: Any
    base: str
    at: str
    tabs: list[Tab]
    #: The rendition being read, when a `?wydanie=` chose it rather than a
    #: date - carried into every link the same way `at` is, and for the same
    #: reason: without it, leaving the page loses which text you were on.
    wydanie: str = ""
    #: The three review queues, as a second row - populated only while one of
    #: them (or `/przeglad` itself) is the active view.
    review_tabs: list[Tab] = field(default_factory=list)
    #: A reimport under way for this act right now, if there is one - so every
    #: page showing the act can say so, not only the one page that happens to
    #: ask for it.
    running: Any = None
    #: Every job under way *or queued* for this act, oldest first, each named
    #: by `jobs.labels`.  `running` answers "is anything happening here", which
    #: is all a banner needs; a badge needs to know whether anything is
    #: happening to *the thing it is about* - see `job_for`.
    jobs: tuple = ()
    #: What this act is missing, on the same footing and for the same reason:
    #: a reader working on an act three publications out of date has to be
    #: told so wherever they are working, not only on the one page that
    #: happens to be about materials.  See `completeness.assess`.
    completeness: Any = None
    #: One `Database.act_summary` row, already fetched to build `completeness`
    #: above - kept rather than thrown away, so `/stan`'s panel
    #: (`cards.material_groups`) does not query it a second time.
    summary: Any = None
    #: What a module counted for its badges and keeps for its own page, by
    #: name (`ActViews.extras`) - so a view does not scan again what the badges
    #: already counted.
    extras: Any = field(default_factory=dict)
    #: `"os"` (the act's own pages, `/act/...`) or `"u"` (the tekst ujednolicony,
    #: `/ujednolicone/...`).  Everything the templates share asks this before
    #: showing a link into the other area.
    area: str = "os"
    #: In the `u` area: the ordinal of the publication being read (for the
    #: PDF link), and the one `?wersja=` must carry - 0 where the current
    #: publication is read and the address needs no parameter.
    wersja: int = 0
    wersja_param: int = 0
    #: In the `u` area: the stored text asked for by number (`?tekst=`) when it
    #: is not the act's tekst ujednolicony - the original, an announced text -
    #: carried by every link so that a page of it does not turn back into the
    #: other one.  0 where the area's own text is read.
    tekst_param: int = 0
    #: Everything `_wersja_u.html` and the area's own pages need that is not a
    #: link: the publications, which is chosen, which is current, whether a
    #: newer one waits.  Built by `unified_view.unified_nav`.
    u: Any = None
    #: The one link to the other area, labelled and aimed.
    switch: Any = None
    #: What the area counts as waiting for a person on the text being read,
    #: as one number - the one its "Kontrola" tab shows - or `None` where the
    #: area keeps no such count.  Where it is set, every page about the text
    #: says this number and no other, so a reader is not handed four counts of
    #: one pile (see `unified.web.view.asked_of_a_person`).
    attention_total: int | None = None
    #: What that one number is made of, as `(count, one, few, many)` for every
    #: part that is not zero - so "73 do przejrzenia" can say it is 72
    #: differences and 1 check, beside the "wymaga uwagi 72" it stood next to
    #: unexplained.  Empty where the area keeps no such count.
    attention_parts: tuple = ()

    def offers(self, suffix: str) -> bool:
        """Whether one of the act's views is here - a tab or a review queue
        some part of the application mounts.  What a shared template asks
        before it links to a view a module may not have brought."""
        return any(suffix == s for s, _label in views_offered()["all"])

    @property
    def os(self) -> bool:
        """Whether this is the act's own area - what a shared template guards
        its links into it with."""
        return self.area != "u"

    def job_for(self, *keys: str) -> Any:
        """The queued or running job that will answer one of these questions.

        The rule this exists to keep: a state a zlecone zadanie is about to
        produce is never shown as "nie zrobiono".  A reader who has just
        pressed a button and is told on the very next page that nobody has
        ever done it has been told something false about their own click.

        `keys` are the artefact names in `jobs.labels.ALL` - the same words
        `full_import.stage_names()` and `completeness.Gap.key` already use, which is
        why no second table is needed to join a job to a badge.  Returns the
        oldest match, since that is the one that will run first.
        """
        for job in self.jobs:
            if any(labels.touches(job.get("job"), job.get("kind"), k) for k in keys):
                return job
        return None

    def job_for_field(self, field: str) -> Any:
        """The queued job that makes this button pointless.

        `field` is the name a form posts to `/aktualizuj` - the same key
        `completeness.Gap` and `cards.MaterialCard` carry.  It names a job; that
        job's own subject (`jobs.labels.primary`) is the question; and anything
        already answering that question means pressing the button starts
        nothing, because `Database.claim_run` refuses a second run over one act.
        """
        key = labels.primary(field)
        return self.job_for(key) if key else None

    def action_state(self, field: str, item: str = "") -> tuple[str, Any]:
        """Whether a per-row button may be offered, and what is in the way.

        `job_for_field` above answers about the *question* a field addresses,
        which is right for an act-wide button on `/stan` and wrong for a row
        of a list: one queued "pobierz" over one item blanked the button on
        every other, because all of them ask the same question.  A reader could not tell that from "this act holds no
        such button", and neither could they tell which of the twelve rows
        they had already pressed.

        So three answers, not two:

        ``("wolne", None)``
            nothing is running on this act; render the form.
        ``("ta-pozycja", job)``
            a job is running and it is about this very row; render the badge,
            which already links to its run.
        ``("inna-pozycja", job)``
            a job is running about something else.  The button must not be
            live - `claim_run` refuses a second run over one act - but it must
            not vanish either: the honest thing is a disabled button naming
            what is holding the act, which is what the template renders.

        `item` is the row's own address (an ELI, a text id as a string).  A
        job with no item of its own is about the whole act, so it holds every
        row: `("inna-pozycja", job)` is the right answer for all of them.
        """
        mine = self.job_for_field(field)
        if mine is not None and (not mine.get("item") or mine.get("item") == item):
            return "ta-pozycja", mine
        # Not just jobs answering this question: any live job on this act
        # takes the lock, and a button that would be refused is not free.
        for job in self.jobs:
            if job.get("item") and job.get("item") == item:
                return "ta-pozycja", job
        return ("inna-pozycja", self.jobs[0]) if self.jobs else ("wolne", None)

    def url(self, suffix: str = "", **params: Any) -> str:
        """A link to another view, keeping the date or the rendition being read.

        `wydanie=` in `params` overrides what is being read, which is how a
        page links to a rendition other than its own - a link to the tekst
        ujednolicony while the reader stands on a dated version.
        """
        if self.area == "u":
            if self.tekst_param:
                params.setdefault("tekst", self.tekst_param)
            return unified_url(self.base, self.wersja, self.wersja_param, suffix, **params)
        return act_url(self.base, self.at, suffix,
                       params.pop("wydanie", self.wydanie), **params)


@dataclass(frozen=True)
class ActViews:
    """What one part of the application adds to an act's own navigation.

    The core offers the views over its own tables; a module offers its own
    (`Module.act_views`), and `nav` lays them out together - by the number
    beside each, which keeps the order a reader has always seen them in.

    `counts(db, act_id, text_id, extras)` returns the badges, keyed by the
    queue's suffix without its slash (`"kontrola"` for `/kontrola`), plus any
    act-wide figure named in `act_wide`, which `/przeglad`'s own badge adds
    up.  `extras(db, act_id)` returns what is counted once for the badges and
    kept for the view itself, as `Nav.extras`.  `review(db, act_id, text_id)`
    adds to the context of `/przeglad`, the rozdroże onto the queues.
    """

    #: `(order, suffix, label, title)` - a top-level tab.
    tabs: tuple[tuple[int, str, str, str], ...] = ()
    #: `(order, suffix, label)` - a review queue, on the second row.
    review_tabs: tuple[tuple[int, str, str], ...] = ()
    counts: Any = None
    act_wide: tuple[str, ...] = ()
    extras: Any = None
    review: Any = None


def _core_counts(db: Database, act_id: int, text_id: int,
                 extras: dict) -> dict[str, int]:
    """The core's review queues' outstanding work.

    Two are about **this version** and the corrections are about the
    **act**, which is not a wrinkle to be smoothed over: a difference belongs
    to the PDF it was read from, and a correction to the edition it was made
    against.  So both scales are returned and the page says which is which,
    rather than a reader being handed numbers that quietly answer at two
    different resolutions - and, on the front page, one more that aggregates
    over every version and disagrees with all of them.
    """
    across = {"kontrola": 0, "tozsamosc": 0}
    for row in db.review_by_version(act_id):
        across["kontrola"] += row["diffs_pending"] or 0
        across["tozsamosc"] += row["links_pending"] or 0
    return {
        "kontrola": sum(row["pending"] or 0 for row in db.diff_summary(text_id)),
        # The same number, on the tab that lists them.  The summary's own tab
        # counts the checks nobody has settled instead (`REVIEW_BADGES`):
        # two tabs side by side showing one figure read as twice the work.
        # What the tab of the same name counts, not every unapproved row: the
        # typesetting the program explains by kind is never ticked.
        "roznice": _attention(db, text_id),
        "sprawdzenia": db.outstanding_checks(text_id),
        "tozsamosc": db.count_version_links(text_id, stan="do-potwierdzenia"),
        # Act-wide: a correction belongs to the edition it was made against,
        # and the operator needs to see from any version that one of them is
        # waiting.
        "poprawki": db.correction_summary(act_id)["open"],
        "akt_kontrola": across["kontrola"],
        "akt_tozsamosc": across["tozsamosc"],
    }


#: The act's views over the core's own tables, in reading order among
#: everybody's.  `historia` is deliberately not among them - it belongs to a
#: provision rather than to the act, and is reached from the provision it
#: describes.
#:
#: `/stan` is where every act-wide action lives (`cards.material_groups`, and
#: the provenance table that used to hide on `/kontrola`), and where the
#: distinction nothing on the old pages made gets made: fetching reaches the
#: network, processing only recomputes what is on disk.  `/przeglad` ("Do
#: przejrzenia") is one rozdroże onto the review queues, themselves grouped by
#: kind.  `/metadane` is renditions, footnotes, margin notes, references.
CORE_VIEWS = ActViews(
    tabs=(
        (0, "", "Tekst", ""),
        (20, "/stan", "Stan i działania",
         "Co mamy z tego aktu, czego brakuje i jak to uzupełnić: "
         "pobieranie z ELI, przetwarzanie od nowa."),
        (30, "/przeglad", "Do przejrzenia",
         "Sprawy czekające na decyzję człowieka: kontrola importu, "
         "tożsamość przepisów i ręczne poprawki."),
        (40, "/wizualna", "OCR",
         "Czy strony PDF zostały sprawdzone obrazem, którą "
         "wersją kontroli, i przycisk generowania dla całego aktu "
         "albo jednej wersji."),
        (50, "/metadane", "Metadane",
         "Zaimportowane wydania, przypisy, adnotacje na marginesie "
         "i powiązania z innymi aktami."),
    ),
    # Rendered as a second row under the act bar whenever `/przeglad` or one
    # of these is the active view, so reaching them costs the same click it
    # always did even though they are no longer top-level tabs of their own.
    review_tabs=(
        (0, "/kontrola", "● Kontrola"),
        (5, "/roznice", "● Różnice z PDF"),
        (20, "/poprawki", "● Poprawki"),
    ),
    counts=_core_counts,
    act_wide=("akt_kontrola", "akt_tozsamosc"),
)


def _attention(db: Database, text_id: int) -> int:
    """`/roznice`'s "Wymaga uwagi", counted the way the tab counts it."""
    from .routes.review import _tabs
    return _tabs(db.diff_verdicts(text_id), None)["karty"]["uwaga"]


#: Pages of the kontrola that are not a queue of their own: reached from it,
#: about the same version's import, and in the tekst-ujednolicony area tabs of
#: its second row (`unified.web.view.REVIEW_TABS`).  Here they keep that row
#: in sight, under "Kontrola", rather than leaving the reader with no way back
#: but the browser's.
KONTROLA_SUBPAGES = ("/pominiete", "/cytaty")

#: A review tab whose badge is not the count named after it.
REVIEW_BADGES = {"/kontrola": "sprawdzenia"}


def act_views() -> list[ActViews]:
    """The core's views and every module's."""
    from .. import modules

    return [CORE_VIEWS] + modules.loaded("act_views")


def views_offered() -> dict[str, list[tuple[str, str]]]:
    """`(suffix, label)` of every tab (`"tabs"`) and every review queue
    (`"review"`) present, each in order; `"all"` is both."""
    every = act_views()
    tabs = [(suffix, label) for _o, suffix, label, _t in
            sorted((t for v in every for t in v.tabs), key=lambda t: t[0])]
    review = [(suffix, label) for _o, suffix, label in
              sorted((t for v in every for t in v.review_tabs), key=lambda t: t[0])]
    return {"tabs": tabs, "review": review, "all": tabs + review}


#: The tabs an offline export carries - just the two that answer "does the
#: unified text match its PDF", since that is all a static export can serve.
#: The other tabs browse versions over time, which need pages this export does
#: not render.  A literal tuple now that `/kontrola`
#: is not a top-level tab any more - it is still exactly these two views.
EXPORT_TABS = (("", "Tekst", ""), ("/kontrola", "Kontrola", ""))

#: The second row of the export's bar: the pages of the kontrola the export
#: writes as files (`web/export/single.py`).  Fixed rather than taken from
#: `views_offered`, because that lists what the running application offers - queues and
#: corrections, which a file cannot serve - and
#: leaves out the two pages (`/cytaty`, `/pominiete`) that are tabs of this row
#: only in the tekst-ujednolicony area.  The export drops the ones it could not
#: write (no PDF on this machine, nothing to show) from the rendered page.
EXPORT_REVIEW_TABS = (("/kontrola", "Kontrola"), ("/roznice", "Różnice z PDF"),
                      ("/cytaty", "Urwane cytaty"), ("/pominiete", "Pominięte"),
                      ("/wizualna", "OCR"))


def review_counts(db: Database, act_id: int, text_id: int,
                  extras: dict | None = None) -> dict[str, int]:
    """Every review queue's outstanding work, in one place, by queue.

    Used both by `/przeglad` (as the cards) and by `nav` (as the badges on
    `/przeglad` and on the second-row queue tabs) - previously computed
    twice, once per page that happened to need it.  `"_akt"` is the act-wide
    total `/przeglad`'s own badge shows: the figures each part names in
    `ActViews.act_wide`, not the sum of every key - that would count this
    version's differences twice, once on their own and once inside the act's
    total.
    """
    every = act_views()
    if extras is None:
        extras = review_extras(db, act_id, every)
    counts: dict[str, int] = {}
    for views in every:
        if views.counts is not None:
            counts.update(views.counts(db, act_id, text_id, extras))
    counts["_akt"] = sum(counts.get(key, 0) for views in every for key in views.act_wide)
    return counts


def review_extras(db: Database, act_id: int,
                  every: list[ActViews] | None = None) -> dict[str, Any]:
    """What each part counts once and keeps for its own view (`Nav.extras`)."""
    extras: dict[str, Any] = {}
    for views in every if every is not None else act_views():
        if views.extras is not None:
            extras.update(views.extras(db, act_id))
    return extras


def nav(db: Database, view: Viewing, active: str = "", export_mode: bool = False) -> Nav:
    """The act's navigation, with the current view marked and work counted."""
    area = AREA.get()
    if area is not None and not export_mode:
        return area.nav(db, view, active)
    act = view.act
    base = f"/act/{act['publisher']}/{act['year']}/{act['position']}"
    every = act_views()
    extras = review_extras(db, act["id"], every)
    counts = review_counts(db, act["id"], view.text["id"], extras)
    offered = views_offered()
    review_suffixes = tuple(suffix for suffix, _label in offered["review"])
    # `/przeglad` and the queues it leads to share one active state: standing
    # on any of them still means the second row of tabs is showing, and the
    # top-level tab itself is marked current.
    in_export_review = export_mode and any(active == s for s, _l in EXPORT_REVIEW_TABS)
    review_active = (active == "/przeglad" or active in review_suffixes
                     or active in KONTROLA_SUBPAGES or in_export_review)
    badges = {"/przeglad": (counts["_akt"], True)}
    titles = {suffix: title for v in every for _o, suffix, _l, title in v.tabs}
    tabs = []
    listed = EXPORT_TABS if export_mode else tuple(
        (suffix, label, "") for suffix, label in offered["tabs"])
    for suffix, label, group in listed:
        badge, warn = badges.get(suffix, (0, False))
        # "Tekst" is the act on a day.  With none chosen it means today - a
        # dated version - and not the tekst ujednolicony, which is read in the
        # other area and is not a moment in the act's life.  The
        # bare act address still opens it, for the bookmarks that exist.
        at = view.at
        if suffix == "" and not export_mode and not at and not view.wydanie:
            at = date.today().isoformat()
        tabs.append(Tab(
            label=label,
            href=act_url(base, at, suffix, view.wydanie),
            active=(suffix == active) or (suffix == "/przeglad" and review_active)
            or (export_mode and suffix == "/kontrola" and in_export_review),
            badge=badge,
            warn=warn,
            group=group,
            title=titles.get(suffix, ""),
        ))
    # This version's own numbers, since these tabs lead to this version's
    # pages.  The act-wide totals belong on `/przeglad`, which says so.
    review_tabs = [
        Tab(label=label, href=act_url(base, view.at, suffix, view.wydanie),
            active=suffix == active or (suffix == "/kontrola" and active in KONTROLA_SUBPAGES),
            badge=counts.get(REVIEW_BADGES.get(suffix, suffix.lstrip("/")), 0), warn=True)
        for suffix, label in offered["review"]
    ] if (review_active and not export_mode) else []
    if in_export_review:
        review_tabs = [
            Tab(label=label, href=act_url(base, view.at, suffix, view.wydanie),
                active=suffix == active)
            for suffix, label in EXPORT_REVIEW_TABS]
    summary = db.act_summary(act["id"])
    switch = (("Tekst ujednolicony →",
               f"/ujednolicone/{act['publisher']}/{act['year']}/{act['position']}")
              if (summary is not None and summary["unified_text_id"] and not export_mode)
              else None)
    return Nav(act=act, base=base, at=view.at, wydanie=view.wydanie, tabs=tabs,
              switch=switch,
              review_tabs=review_tabs,
              running=db.running_run_for_act(act["id"]),
              # Never in the static export: it is opened from disk, where
              # `/importy/{id}` leads nowhere and "w kolejce" is a claim about
              # a moment that has passed by the time anybody reads the file.
              jobs=() if export_mode else tuple(
                  describe_run(r) for r in db.live_runs_for_act(act["id"])),
              completeness=assess(summary) if summary is not None else None,
              summary=summary, extras=extras)
