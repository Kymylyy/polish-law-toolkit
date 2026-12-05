"""The cards themselves: what the act still needs, and the button per gap.

The import screen is a list of what is missing.  Working out which gaps there
are, what each is called, and whether the last attempt failed is this module;
the template only lays the cards out, and `material_groups` decides which of
them stand together under one heading.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Mapping

from ...words import plural


@dataclass(frozen=True)
class MaterialCard:
    """One artefact an act is assembled from, as `/stan` shows it.

    Built here rather than in the template, which is where five different
    templates used to each spell out their own subset of these fields with
    their own wording for the same button - `_karta.html` now only lays them
    out, in the sections `stan.html` groups them into (this file's `plural`
    does the rest of the formatting, so the template stays declarative).

    Every card declares an `action_field`, but three of them blank it when the
    act's metadata expects nothing to fetch - so "has no button" is a fact
    about one act, not about the card.  `_with_failures` below keys on `key`
    for exactly that reason.
    """

    title: str
    desc: str
    state: str
    estimate: str
    warn: str = ""
    action_field: str = ""
    action_value: str = "1"
    action_label: str = ""
    confirm: str = ""
    #: A stable id for this card, for an anchor (`#stan-{key}`) and for tests -
    #: `action_field` is not unique (three cards blank it on some acts) and is
    #: not stable against a future card gaining a button.
    key: str = ""
    #: Which of `kinds.KINDS` this artefact belongs to, for `material_groups`
    #: below.  Empty for the two cards `material_groups` treats as the
    #: footer rather than as belonging to any one kind.
    kind: str = ""
    #: The last attempt at this artefact that failed, where it is still
    #: missing: what went wrong, the reasons behind it, and the run that says
    #: so.  Without it a card that has been tried and a card nobody has ever
    #: clicked read identically - "nie pobrano" - and the reasons the import
    #: recorded were reachable only by knowing the run's number.
    failed_note: str = ""
    failed_reasons: tuple[str, ...] = ()
    failed_at: str = ""
    failed_run_id: int | None = None
    #: Where to *read* what this card fetched, as arguments for `Nav.url` -
    #: every card offered to fetch its artefact and none offered to open it,
    #: which for the tekst ujednolicony meant the one text no link on the site
    #: reached also had a card saying "✓ 1 607 jedn." and nowhere to go.
    open_params: Mapping[str, Any] | None = None
    open_label: str = ""
    #: The stage of the whole import that fetches this artefact
    #: (`full_import.stage_names()`), so a failure of that stage lands here.
    #: The stage names and the cards share a vocabulary, but `key` is the
    #: card's own and may be spelled differently.
    stage: str = ""
    #: Whether the artefact is on file.  A failure is only worth showing while
    #: what it was fetching is still missing: a stage that failed and was then
    #: filled in by another route is history, not a warning.
    held: bool = False


def _with_failures(cards: list[MaterialCard], a: Mapping[str, Any],
                   failures: Mapping[str, Mapping[str, Any]]) -> list[MaterialCard]:
    """Put each outstanding failure on the card it belongs to.

    Keyed on the card's `stage` rather than on `action_field`, which is what
    it used to be.  Some cards blank their `action_field` when the act's
    metadata expects nothing to fetch, and a card with no field could never be found in the lookup - so precisely the
    acts where a stage had nothing to work with, and failed, were the acts
    whose failure never reached a card.

    A *torn* stage is shown whatever is held.  `MaterialCard.held` answers "is
    anything on file", which is the right question about a fetch that failed
    and the wrong one about a rebuild that was killed halfway: it leaves some
    of what it built in place, so the act holds something, and hiding the
    warning would tell a reader that a half-done stage is finished.  See `Database.failed_stages`.
    """
    return [
        replace(card,
                failed_note=str(info["note"]),
                failed_reasons=tuple(str(r) for r in info["reasons"]),
                failed_at=str(info["at"] or "")[:16].replace("T", " "),
                failed_run_id=info["run_id"])
        if card.stage and (info := failures.get(card.stage))
        and (info.get("torn") or not card.held) else card
        for card in cards
    ]


#: How each stored text is placed, in the words the rest of the interface
#: uses.  A rendition's *place* is a different question from its ELI code.
#: The places a module's own texts have are named by it (`PLACES`).
_PLACE_LABELS = {
    "current": "stan bieżący",
    "unplaced": "inny plik PDF",
}

#: The `kinds.KINDS` key each `place` belongs to, for the chip
#: `rendition_rows` puts on each row of `/metadane`'s "Zaimportowane wydania".
_PLACE_KIND = {"current": "biezacy", "unplaced": "urzedowy"}

#: Reading order of the places: the text being read comes first, then the
#: places the modules add, then what is not placed.
_PLACE_ORDER = ["current"]

#: Kinds of stored text that are counted rather than listed.
_UNLISTED: tuple[str, ...] = ()

#: The heading of each kind's group among the material cards, and whether the
#: group is a section of the page of its own (`apart`) rather than one of the
#: groups of "Pobieranie z ELI".
_GROUPS: list[tuple[str, str, bool]] = [("urzedowy", "Teksty urzędowe", False)]


def _add_what_the_modules_name() -> None:
    from ... import modules

    for spec in (spec for _module, spec in modules.contributions("vocabulary")):
        extra = modules.load(spec)
        for place, (label, kind) in getattr(extra, "PLACES", {}).items():
            _PLACE_LABELS[place], _PLACE_KIND[place] = label, kind
        _PLACE_ORDER.extend(place for place in getattr(extra, "PLACE_ORDER", ())
                            if place not in _PLACE_ORDER)
        global _UNLISTED
        _UNLISTED += tuple(kind for kind in getattr(extra, "UNLISTED_KINDS", ())
                           if kind not in _UNLISTED)
        _GROUPS.extend(group for group in getattr(extra, "MATERIAL_GROUPS", ())
                       if group not in _GROUPS)


_add_what_the_modules_name()


def rendition_rows(db, act_id: int, showing_id: int | None) -> tuple[list[dict], int]:
    """Every text stored for one act, as the rows `/akt` lists them.

    The table on `/akt` was `Database.get_texts` rendered straight: five rows
    with one badge between them (`is_primary`), no link, and no word about how
    any of them related to the "Kontrola importu" panel immediately above -
    which is about exactly one of them, the one the page's `?na=` resolved to.
    A reader could not tell which, and two of the five could not be opened at
    all.

    So each row now carries where it sits (`place`), whether it is the one
    being read (`showing`), what its own kontrola found, and the parameters
    that address it - a date for a dated version, `?wydanie=` for one that is
    not.

    Texts a module builds itself are counted rather than listed: they carry no
    file of their own, and the CIT has 149 of them against five actual
    renditions.
    """
    approved = db.approved_checks(act_id)
    texts = db.get_texts(act_id)
    current = db.unified_text(act_id)
    current_id = current["id"] if current is not None else None
    listed = [t for t in texts if t["kind"] not in _UNLISTED]
    units = db.count_units([t["id"] for t in listed])
    rows = []
    for text in listed:
        if text["id"] == current_id:
            place, params = "current", {"wydanie": "ujednolicony"}
        elif text["kind"] is None:
            place, params = "unplaced", {"wydanie": text["text_type"]}
        else:
            place, params = text["kind"], {"na": text["valid_from"]}
        checks = [c for c in db.get_checks(text["id"]) if c["applicable"]]
        failed = [c for c in checks if not c["passed"]]
        rows.append({
            "text": text,
            "place": place,
            "place_label": _PLACE_LABELS.get(place, place or ""),
            "kind": _PLACE_KIND.get(place, "urzedowy"),
            "params": params,
            "showing": text["id"] == showing_id,
            "units": units.get(text["id"], 0),
            "checks_total": len(checks),
            "checks_failed": sum(1 for c in failed
                                 if c["fingerprint"] not in approved),
            "checks_seen": sum(1 for c in failed if c["fingerprint"] in approved),
        })
    # Read first, then the dated ones in order, then what is not placed - which
    # is the order a reader asks about them in.
    order = {place: n for n, place in enumerate(_PLACE_ORDER)}
    rows.sort(key=lambda r: (not r["showing"], order.get(r["place"], len(order)),
                             r["text"]["valid_from"] or ""))
    return rows, sum(1 for t in texts if t["kind"] in _UNLISTED)


def held(have: int, checked: str | None, forms: tuple[str, str, str]) -> str:
    """How many we hold, where the number ELI names is not worth printing.

    Either it is 0 because nobody has compared the act with ELI yet - then the
    card says so - or it is smaller than what we hold, and "3 z 2" would be
    no better a figure than "3 z 0".
    """
    have_ = "mamy " + plural(have, *forms)
    return have_ if checked else f"{have_} · liczby w ELI nie sprawdzono"


def _core_cards(a: Mapping[str, Any]) -> list[tuple[int, MaterialCard]]:
    """**Pobierz wszystko** runs every stage there is, in order - which is
    what importing an act means by default and what an act imported before
    that needs to catch up.  The rest of the cards are the modules'."""
    from ...full_import import registered

    labels = ", ".join(stage.label[:1].lower() + stage.label[1:]
                       for stage in registered())
    return [(0, MaterialCard(
        key="wszystko",
        title="Pobierz wszystko",
        desc=f"Wszystkie etapy po kolei: {labels}." if labels else
             "Wszystkie etapy po kolei.",
        state="etap, który się nie uda, nie przerywa reszty",
        estimate="dla dużych ustaw godziny, w tle",
        action_field="wszystko",
        action_label="pobierz wszystko",
        confirm=("Uruchomić wszystkie etapy? Dla dużych ustaw to godziny "
                 "pracy w tle. Postęp widać na stronie importu."),
    ))]


def material_cards(a: Mapping[str, Any],
                   failures: Mapping[str, Mapping[str, Any]] | None = None,
                   ) -> list[MaterialCard]:
    """The cards, from one row of `Database.act_summary`.

    The core's one card and every module's (`Module.material_cards`, functions
    `(row) -> [(order, MaterialCard)]`), in the order each says it stands in.
    A module's cards are about its own artefacts and read its own columns of
    the summary, which is why they are not built here.
    """
    from ... import modules

    found = _core_cards(a)
    for contribute in modules.loaded("material_cards"):
        found += contribute(a)
    cards = [card for _order, card in sorted(found, key=lambda pair: pair[0])]
    return _with_failures(cards, a, failures or {})


@dataclass(frozen=True)
class MaterialGroup:
    """One kind's cards, as the "Pobieranie z ELI" section of `/stan` lists them."""

    kind: str
    title: str
    items: tuple[MaterialCard, ...]
    apart: bool = False


def material_groups(a: Mapping[str, Any],
                    failures: Mapping[str, Mapping[str, Any]] | None = None,
                    ) -> tuple[list[MaterialGroup], list[MaterialCard]]:
    """`material_cards`, regrouped by kind for the panel on `/stan`.

    Returns `(groups, footer)`: the groups in `_GROUPS`' order, each with its
    cards in their own order, and the cards that answer for the whole act
    rather than for one kind of document (Pobierz wszystko) apart, as the
    footer.
    """
    cards = material_cards(a, failures)
    groups = [
        MaterialGroup(kind=kind, title=title, apart=apart,
                      items=tuple(card for card in cards if card.kind == kind))
        for kind, title, apart in _GROUPS
    ]
    footer = [card for card in cards if not card.kind]
    return [g for g in groups if g.items], footer
