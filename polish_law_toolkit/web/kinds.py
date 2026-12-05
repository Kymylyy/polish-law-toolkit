"""One vocabulary for the kinds of document this application shows.

Things that look alike on screen and are not alike at all: a text the
Kancelaria itself printed (tekst urzędowy), the same Kancelaria's
continuously-updated current text (tekst ujednolicony, undated) and whatever a
module adds - a text it built itself, an act it follows.  Every page that
shows one of these used its own words and its own colour for it, so a reader
could not tell at a glance which kind of thing an option was about.

This module is the one place that vocabulary lives: a glyph, a colour and two
sentences per kind, read everywhere through `templates/_rodzaj.html`'s
`rodzaj()` macro rather than spelled out again on each page.  The kinds a
module adds are its own to name (`Module.vocabulary`, `WEB_KINDS`), read here
once while the table is built.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class Kind:
    key: str
    label: str
    glyph: str
    #: The CSS modifier class and, via `base.html`'s tokens, the colour:
    #: `ok` (green), `muted` (grey) and whatever a module's kinds name.
    tone: str
    #: What this is, in one sentence - shown as a tooltip and in the legend.
    what: str
    #: What a reader does with one, in one sentence.
    do: str


KINDS: dict[str, Kind] = {
    "urzedowy": Kind(
        "urzedowy", "tekst urzędowy", "●", "ok",
        what="Tekst ogłoszony urzędowo — z własnym PDF-em.",
        do="Na nim można się opierać; kontrola importu sprawdza, czy odczyt "
           "zgadza się z tym PDF-em."),
    "biezacy": Kind(
        "biezacy", "tekst ujednolicony", "┊", "muted",
        what="Aktualny tekst ujednolicony Kancelarii Sejmu — stan „na "
             "dziś”.",
        do="Pomocniczy: nie jest tekstem ogłoszonym."),
}

#: Reading order for the legend and for iterating every kind.
ORDER: tuple[str, ...] = ("urzedowy", "biezacy")
#: The kinds the core itself names, which stay in the legend whichever module
#: is on; a module may re-word them (`WEB_KINDS`) but cannot take them away.
CORE_ORDER = ORDER

#: What a stored text's `kind` is called here where it is not one of the
#: kinds above - a module that stores texts of its own kind names them.
TEXT_KINDS: dict[str, str] = {}


def _add_what_the_modules_name() -> None:
    """Take the kinds the modules present add (`WEB_KINDS`, `WEB_KIND_ORDER`, `TEXT_KINDS`).

    From every module present rather than active: a text a module stored while
    it was on is still the kind it was when it is off.
    """
    global ORDER
    from .. import modules

    for spec in (spec for _module, spec in modules.contributions("vocabulary")):
        extra = modules.load(spec)
        for key, fields in getattr(extra, "WEB_KINDS", {}).items():
            KINDS[key] = Kind(key, *fields)
        ORDER += tuple(key for key in getattr(extra, "WEB_KIND_ORDER", ())
                       if key not in ORDER)
        TEXT_KINDS.update(getattr(extra, "TEXT_KINDS", {}))


_add_what_the_modules_name()


def kind_of(text_kind: str | None, *, current: bool = False) -> str:
    """Which `Kind` key a stored text's `act_texts.kind` belongs to.

    `current` is `Viewing.current` / a rendition row's own `current` flag -
    checked first, since the tekst ujednolicony is stored with `kind=None`
    or `"current"` depending on the caller and must not fall through to
    "unplaced" (`urzedowy`) either way.
    """
    if current or text_kind == "current":
        return "biezacy"
    if text_kind in TEXT_KINDS:
        return TEXT_KINDS[text_kind]
    # Anything else, `None` included, is a rendition the Kancelaria printed -
    # not anyone's own construction.
    return "urzedowy"


def kind_of_view(view: Any) -> str:
    """The kind a `navigation.Viewing` is about, for a page's own header chip."""
    if getattr(view, "current", False):
        return "biezacy"
    if not getattr(view, "placed", True):
        return "urzedowy"
    return kind_of(view.text["kind"] if hasattr(view.text, "keys") else None)
