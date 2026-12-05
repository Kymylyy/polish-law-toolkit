"""What other modules may add to the list of acts, and what they answer.

Plain data and no imports from the package: the file a contributing module may
lean on without leaning on this module's insides (`modules/hooks.py`).

**`unified.lista_znaczniki`** (data).  Called with the list of `ActRef` the list is about
to draw - all of them, because the sidebar's counts and filters are worked out over the
whole library - answers a mapping of the act's address to a list of `Mark`: one more kind
of document the act holds, drawn as a chip beside U, O, T and Z and offered as a filter
("ma: ...") in the sidebar.  One call for the whole list, never one per row; an act the
contribution knows nothing of is simply left out.  A mark may also carry `extra`, pairs
of column and value that are merged into the act's row (`n_<key>` is the mark's count
already), so that the templates a contribution adds through `Module.fragments` read what
they need from the one row.  A mark whose count is `0` is drawn dimmed ("the act lacks
this").

**`unified.lista_braki`** (data).  Called with the same list, answers a list of `GapDef`:
what an act can lack, as the sidebar's "Brakuje" filter offers it.  The answer does not
depend on the acts; it names the column of the row that says whether the act lacks it.

**`unified.postacie_aktu`** (data).  Called with the list of `ActRef` of the page (one act, for
the act's own pages), answers a mapping of the act's address to a list of `Form`, oldest
first: the other stored texts of the act that this area can read in place of its tekst
ujednolicony (`?tekst=<id>`), each with the words the bar and the "Tekst aktu" strip say
about it.

**`unified.zakladki_aktu`** (data).  The same call, answers a mapping of the act's address to
a list of `TabDef`: more tabs for the bar of the act's pages, each with its own count.

**`unified.po_pobraniu`** (event).  Told, with `db`, `client`, `settings` and `eli`, after a
bulk fetch has taken an act's tekst ujednolicony: a module that fetches more of the act
does it then, so that one visit to the source is one visit.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

LIST_MARKS = "unified.lista_znaczniki"
LIST_GAPS = "unified.lista_braki"
ACT_FORMS = "unified.postacie_aktu"
ACT_TABS = "unified.zakladki_aktu"
AFTER_FETCH = "unified.po_pobraniu"


@dataclass(frozen=True)
class ActRef:
    """The act asked about."""

    act_id: int
    eli: str


@dataclass(frozen=True)
class Mark:
    """One more kind of document an act holds, for one act."""

    act_eli: str
    #: The one letter on the chip, and the key of the "ma" filter (lower-cased).
    key: str
    #: The short name the chip and the filter use: "x" in "ma: x".
    label: str
    count: int = 1
    #: The long name of this kind of document, as the sidebar's "Akt ma" lists it.
    form: str = ""
    title: str = ""
    #: Where the chip leads, after the act's own `/act/{wydawca}/{rok}/{poz}` address.
    suffix: str | None = None
    #: A whole address instead of `suffix`, for a chip that leads into this area's own pages.
    href: str | None = None
    #: Drawn as a warning (something of this kind is announced and not held).
    warn: bool = False
    #: Pairs `(column, value)` merged into the act's row.
    extra: tuple[tuple[str, Any], ...] = ()


@dataclass(frozen=True)
class GapDef:
    """One thing an act can lack, for the "Brakuje" filter."""

    #: The key in the address (`?braki=key`).
    key: str
    label: str
    #: The column of the act's row that says it; the act lacks the thing when it is
    #: above zero (`positive`) or when it is zero or absent (`not positive`).
    column: str
    positive: bool = True


@dataclass(frozen=True)
class Form:
    """One more stored text of an act that this area can read."""

    act_eli: str
    text_id: int
    #: What the text is, as the module that stored it says it (a class name for the page).
    kind: str
    #: The label on the bar: "Tekst z 2020-01-01".
    label: str
    #: The label on the "Tekst aktu" strip and the title above the text on screen.
    short: str
    title: str
    date: str = ""
    #: Where it came from, in the words the strip says them.
    origin: str = ""
    #: A text the source published as law (and the program only read); `False` for one
    #: the program built itself, which is not the law.
    official: bool = True
    #: Whether an act with no tekst ujednolicony may open at this text; of those flagged,
    #: the last wins, and with none flagged the first form does.
    fallback: bool = False


@dataclass(frozen=True)
class TabDef:
    """One more tab for the bar of an act's pages."""

    act_eli: str
    #: The address after the act's own: `/dodatkowa`.
    suffix: str
    label: str
    hint: str = ""
    badge: int = 0
    warn: bool = False
    #: Also named under the strip of texts, beside the link to the other area, when it
    #: has anything to show (`badge`).
    footer: bool = False
