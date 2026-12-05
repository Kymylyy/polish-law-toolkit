"""The filters of the list of acts: read from the address, applied to rows, put back into links.

The list is `/ujednolicone`, one row per act with the documents the program holds
of it.  Everything that narrows or orders it lives in the address (`?ma=u&ma=o&stan=w-mocy`),
so that a view can be saved, linked and reached with the back button.  This module is
the one place that knows the names: it parses them (`ActFilters.from_params`), applies them to
the rows of `queries/unified_inventory.sql` (`apply`), counts what each choice would leave
for the sidebar (`counts`) and builds every link of the page (`url`, `chips`), so a sort link,
a page link and the "x" on a filter chip all keep the rest of the state.

A row is a `Row` of that query; nothing here reads the database.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Mapping
from urllib.parse import urlencode

from polish_law_toolkit import act_type

#: The forms an act's documents come in: key, name, short name.  This module's is the
#: tekst ujednolicony; the others come from the modules that add a kind of document
#: (`unified.lista_znaczniki`).
FORMS = (("u", "Tekst ujednolicony", "ujednolicony"),)
#: How current the look at the source is.
SOURCES = (("doba", "Sprawdzony w ciągu doby"), ("zmieniony", "Zmieniony u źródła"),
           ("tydzien", "Nie sprawdzano od tygodnia"))
STATES = (("", "Wszystkie"), ("w-mocy", "Obowiązujące"), ("uchylone", "Nieobowiązujące"),
          ("nieustalony", "Źródło nie podaje"))
PUBLISHERS = (("", "Dziennik Ustaw i Monitor Polski"), ("DU", "Dziennik Ustaw"), ("MP", "Monitor Polski"))
SORT_NAMES = (("zmiana", "Ostatnia zmiana u źródła"), ("adres", "Adres"), ("tytul", "Tytuł"),
              ("dokumenty", "Liczba dokumentów"), ("parser", "Wersja odczytu"), ("ulubione", "Ulubione"))

#: The orders that read best newest or biggest first; the others (address, title, the
#: parser's version, favorites first) start from their natural end.
_DESCENDING_FIRST = ("", "zmiana", "dokumenty")

#: The keys of the forms other modules add through `unified.lista_znaczniki` are any lower-case
#: letter; `ma` accepts a single one, and a key nobody answers for simply matches no row.
_FORM_KEYS = {key for key, *_ in FORMS} | set("abcdefghijklmnopqrstuvwxyz")
_SOURCE_KEYS = {key for key, _ in SOURCES}
_STATE_KEYS = {key for key, _ in STATES}


def in_force(row) -> bool | None:
    """Whether the act is in force, from the source's `inForce`, or None if it does not say.

    The column holds the API's enum as it came (`IN_FORCE`, `NOT_IN_FORCE`),
    not a number: comparing it with 1 and 0 made "Obowiązujące" and "Uchylone"
    count nothing at all, so both are read here and nowhere else.  The numbers
    stay accepted for rows a test or an older import wrote that way.
    """
    value = row["in_force"]
    if value in ("IN_FORCE", 1, True, "1"):
        return True
    if value in ("NOT_IN_FORCE", 0, False, "0"):
        return False
    return None
_PUBLISHER_KEYS = {key for key, _ in PUBLISHERS if key}
PAGE_SIZES = (25, 50, 100, 200)


def _count(row: Mapping[str, Any], form: str) -> int:
    """How many documents of one form the row says the act holds."""
    if form == "u":
        return 1 if row["text_id"] else 0
    try:
        return int(row[f"n_{form}"] or 0)
    except (KeyError, IndexError):
        return 0


def _year(value: str) -> int | None:
    return int(value) if value.strip().isdigit() else None


def _many(params, name: str, allowed: set[str]) -> tuple[str, ...]:
    """The values sent under `name` that are ones we offer, once each, in the order of the address."""
    seen: list[str] = []
    for value in params.getlist(name):
        if value in allowed and value not in seen:
            seen.append(value)
    return tuple(seen)


@dataclass(frozen=True)
class ActFilters:
    """What the address asks of the list."""

    q: str = ""
    rodzaj: str = ""
    ma: tuple[str, ...] = ()
    braki: tuple[str, ...] = ()
    stan: str = ""
    od: int | None = None
    do: int | None = None
    wydawca: str = ""
    zrodlo: tuple[str, ...] = ()
    ulubione: bool = False
    #: `""` the list of acts, `"dokumenty"` one row per document.
    widok: str = ""
    przejrzenia: bool = False
    sortuj: str = ""
    malejaco: bool = True
    strona: int = 1
    na_stronie: int = 25
    #: Not a filter: what an old link may still send, kept off the address.
    ignored: tuple = field(default=(), compare=False, repr=False)
    #: What an act can lack (`unified.lista_braki`), as the modules answered; not part of the address.
    gap_defs: tuple = field(default=(), compare=False, repr=False)

    @classmethod
    def from_params(cls, params, gap_defs: Iterable = ()) -> "ActFilters":
        """Parse a query string; whatever is not one of our values is as if it were not there."""
        gap_defs = tuple(gap_defs)
        gap_keys = {g.key for g in gap_defs}
        def one(name: str) -> str:
            return (params.get(name) or "").strip()

        flag = lambda name: one(name).lower() in ("1", "true", "on", "tak")  # noqa: E731
        sortuj = one("sortuj")
        # The old single-valued `ma` / `brak` of the short-lived second list still work.
        old_gap = one("brak")
        braki = _many(params, "braki", gap_keys)
        if old_gap in _FORM_KEYS and not braki:
            braki = tuple(k for k in {"o": ("o",), "t": ("ob",), "z": ("z",)}.get(old_gap, ())
                          if k in gap_keys)
        number = one("strona")
        size = one("na_stronie")
        return cls(
            q=one("q"), rodzaj=act_type.clean_kind(one("rodzaj")),
            ma=_many(params, "ma", _FORM_KEYS), braki=braki, gap_defs=gap_defs,
            stan=one("stan") if one("stan") in _STATE_KEYS else "",
            od=_year(one("od") or one("rok")), do=_year(one("do") or one("rok")),
            wydawca=one("wydawca").upper() if one("wydawca").upper() in _PUBLISHER_KEYS else "",
            zrodlo=_many(params, "zrodlo", _SOURCE_KEYS),
            ulubione=flag("ulubione"), widok="dokumenty" if one("widok") == "dokumenty" else "",
            przejrzenia=flag("przejrzenia"),
            sortuj=sortuj if sortuj in {k for k, _ in SORT_NAMES} else "",
            malejaco=(one("kierunek") == "malejaco" if one("kierunek") in ("malejaco", "rosnaco")
                      else sortuj in _DESCENDING_FIRST or sortuj not in {k for k, _ in SORT_NAMES}),
            strona=int(number) if number.isdigit() else 1,
            na_stronie=int(size) if size.isdigit() and int(size) in PAGE_SIZES else 25)

    # ------------------------------------------------------------ the address

    def query(self) -> list[tuple[str, str]]:
        """The pairs of the address that differ from the defaults, in a fixed order."""
        pairs: list[tuple[str, str]] = []
        for name, value in (("q", self.q), ("rodzaj", self.rodzaj), ("stan", self.stan),
                            ("od", self.od or ""), ("do", self.do or ""), ("wydawca", self.wydawca)):
            if value != "":
                pairs.append((name, str(value)))
        pairs += [("ma", v) for v in self.ma] + [("braki", v) for v in self.braki]
        pairs += [("zrodlo", v) for v in self.zrodlo]
        if self.ulubione:
            pairs.append(("ulubione", "1"))
        if self.widok:
            pairs.append(("widok", self.widok))
        if self.przejrzenia:
            pairs.append(("przejrzenia", "1"))
        if self.sortuj:
            pairs.append(("sortuj", self.sortuj))
        if self.malejaco != (self.sortuj in _DESCENDING_FIRST):
            pairs.append(("kierunek", "malejaco" if self.malejaco else "rosnaco"))
        if self.strona > 1:
            pairs.append(("strona", str(self.strona)))
        if self.na_stronie != 25:
            pairs.append(("na_stronie", str(self.na_stronie)))
        return pairs

    def url(self, **changes: Any) -> str:
        """The list as it is with `changes` made; a change to anything but the page goes back to page 1."""
        if changes and "strona" not in changes:
            changes["strona"] = 1
        made = replace(self, **changes)
        query = urlencode(made.query())
        return "/ujednolicone" + ("?" + query if query else "")

    def sort_url(self, key: str) -> str:
        """A column header's link: this order, or the opposite when it already is the order."""
        if (self.sortuj or "zmiana") == key:
            return self.url(sortuj=key, malejaco=not self.malejaco)
        return self.url(sortuj=key, malejaco=key in _DESCENDING_FIRST)

    def toggled(self, name: str, value: str) -> str:
        """The list with one value of a multiple filter switched on or off."""
        current = getattr(self, name)
        return self.url(**{name: tuple(v for v in current if v != value) if value in current
                           else (*current, value)})

    def chips(self, extra: Mapping[str, str] | None = None) -> list[tuple[str, str]]:
        """`(label, address without it)` for each filter that is on, in the order of the sidebar.

        `extra` names the forms other modules added (`key -> short name`).
        """
        names = {key: short for key, _l, short in FORMS} | dict(extra or {})
        chips: list[tuple[str, str]] = []
        if self.q:
            chips.append((f"„{self.q}”", self.url(q="")))
        if self.rodzaj:
            chips.append((dict(act_type.KINDS)[self.rodzaj], self.url(rodzaj="")))
        chips += [(f"ma: {names.get(v, v)}", self.toggled("ma", v)) for v in self.ma]
        gap_names = {g.key: g.label for g in self.gap_defs}
        chips += [(gap_names.get(v, v), self.toggled("braki", v)) for v in self.braki]
        if self.stan:
            chips.append((dict(STATES)[self.stan], self.url(stan="")))
        if self.od:
            chips.append((f"od {self.od}", self.url(od=None)))
        if self.do:
            chips.append((f"do {self.do}", self.url(do=None)))
        if self.wydawca:
            chips.append((dict(PUBLISHERS)[self.wydawca], self.url(wydawca="")))
        chips += [(dict(SOURCES)[v], self.toggled("zrodlo", v)) for v in self.zrodlo]
        if self.ulubione:
            chips.append(("Tylko ulubione", self.url(ulubione=False)))
        if self.przejrzenia:
            chips.append(("Do przejrzenia", self.url(przejrzenia=False)))
        return chips

    # --------------------------------------------------------------- the rows

    def matches(self, row: Mapping[str, Any], now: datetime | None = None,
                *, skip: str = "") -> bool:
        """Whether one row passes every filter but the one named in `skip` (for the sidebar's counts)."""
        now = now or datetime.now(timezone.utc)
        if skip != "rodzaj" and self.rodzaj and act_type.kind_of_title(row["title"]) != self.rodzaj:
            return False
        if skip != "ma" and any(not _count(row, f) for f in self.ma):
            return False
        if skip != "braki" and any(not self._lacks(row, g) for g in self.braki):
            return False
        if skip != "stan" and self.stan:
            if in_force(row) is not {"w-mocy": True, "uchylone": False}.get(self.stan):
                return False
        if skip != "rok":
            if self.od and (row["year"] or 0) < self.od:
                return False
            if self.do and (row["year"] or 9999) > self.do:
                return False
        if skip != "wydawca" and self.wydawca and row["publisher"] != self.wydawca:
            return False
        if skip != "zrodlo" and self.zrodlo and not any(
                _source_matches(row, key, now) for key in self.zrodlo):
            return False
        if skip != "przejrzenia" and self.przejrzenia and not int(row["checks_open"] or 0):
            return False
        return True

    def _lacks(self, row: Mapping[str, Any], key: str) -> bool:
        """Whether the act lacks what the gap `key` names."""
        gap = next((g for g in self.gap_defs if g.key == key), None)
        if gap is None:
            return False
        try:
            value = int(row[gap.column] or 0)
        except (KeyError, IndexError):
            value = 0
        return value > 0 if gap.positive else value == 0

    def apply(self, rows: Iterable[Mapping[str, Any]], sorters: Mapping[str, Any]) -> list:
        """The rows that pass, in the order asked."""
        now = datetime.now(timezone.utc)
        found = [r for r in rows if self.matches(r, now)]
        key = self.sortuj or "zmiana"
        if key in sorters:
            found.sort(key=sorters[key], reverse=self.malejaco)
        return found

    def counts(self, rows: list) -> dict[str, dict[str, int]]:
        """How many rows each choice of the sidebar would leave, the other filters kept."""
        now = datetime.now(timezone.utc)
        out: dict[str, dict[str, int]] = {"rodzaj": {}, "ma": {}, "braki": {}, "stan": {},
                                          "wydawca": {}, "zrodlo": {}}
        for name in out:
            pool = [r for r in rows if self.matches(r, now, skip=name)]
            if name == "rodzaj":
                out[name] = act_type.kind_counts(r["title"] for r in pool)
            elif name == "ma":
                out[name] = {k: sum(1 for r in pool if _count(r, k)) for k in _FORM_KEYS}
            elif name == "braki":
                out[name] = {g.key: sum(1 for r in pool if self._lacks(r, g.key))
                             for g in self.gap_defs}
            elif name == "stan":
                out[name] = {"": len(pool),
                             "w-mocy": sum(1 for r in pool if in_force(r) is True),
                             "uchylone": sum(1 for r in pool if in_force(r) is False),
                             "nieustalony": sum(1 for r in pool if in_force(r) is None)}
            elif name == "wydawca":
                out[name] = {k: sum(1 for r in pool if r["publisher"] == k) for k in _PUBLISHER_KEYS}
            else:
                out[name] = {k: sum(1 for r in pool if _source_matches(r, k, now))
                             for k in _SOURCE_KEYS}
        return out


def _source_matches(row: Mapping[str, Any], key: str, now: datetime) -> bool:
    """Whether the act's look at the source fits one of the sidebar's three descriptions."""
    if key == "zmieniony":
        return bool(row["republished"] or row["waiting"])
    checked = row["last_checked_at"]
    if key == "tydzien":
        return checked is None or checked < (now - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M")
    return checked is not None and checked >= (now - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")


def document_total(rows: Iterable[Mapping[str, Any]]) -> int:
    """How many stored texts the rows hold between them: every form the modules offer."""
    return sum(_count(r, "u") + _count(r, "o") + _count(r, "t") for r in rows)
