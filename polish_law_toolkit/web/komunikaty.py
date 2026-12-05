"""The one card that says something to the person, at the top of every page.

Pages used to print their own `<p class="err">` wherever they had room, so the
same refusal sat at the top of one page, above a table on another and under a
button on a third, off the screen of someone who had scrolled down to press it.
Now a page (or the redirect that led to it) only *says* what happened and
`base.html` shows it, once, in one place.

There are four levels.  `blad` is a refusal or a failure, `ostrzezenie` is
something done that deserves a second look, `zapisano` is the confirmation of
what the person just asked for, and `info` is everything else worth a line.
A message comes from, in this order:

* the page's context: `blad`, `zapisano`, `info`, `ostrzezenie` (a text) and
  `komunikaty` (a list of `(level, text)`), which is what a route sets when it
  renders the page itself instead of redirecting;
* the query of the address: the same four names, which is what a redirect
  after a press carries (`?blad=...`).

The same text on the same level is shown once, so a route that passes `blad`
in its context *and* got it from the query does not say it twice.  A page that
puts a refusal next to the form it is about (a correction typed into a line
it has just scrolled to) sets `komunikat_blad_lokalnie` in its template, and
the card leaves `blad` to it.
"""

from __future__ import annotations

import functools
import logging
from typing import Callable, NamedTuple
from urllib.parse import quote

from fastapi import HTTPException
from jinja2 import pass_context

log = logging.getLogger(__name__)

#: In the order they are shown: what stopped something first.
LEVELS = ("blad", "ostrzezenie", "zapisano", "info")

#: The word a screen reader hears before the text, and the ARIA role: a
#: refusal interrupts, the rest wait their turn.
LABELS = {"blad": "Błąd", "ostrzezenie": "Uwaga", "zapisano": "Zrobione", "info": "Informacja"}
ROLES = {"blad": "alert", "ostrzezenie": "status", "zapisano": "status", "info": "status"}


class Komunikat(NamedTuple):
    level: str
    text: str

    @property
    def label(self) -> str:
        return LABELS[self.level]

    @property
    def role(self) -> str:
        return ROLES[self.level]


def _text(level: str, value) -> str:
    """The sentence for a context or query value; a bare flag (`?zapisano=1`) is "Zapisano."."""
    text = str(value).strip() if value not in (None, False) else ""
    if text and level == "zapisano" and text in ("1", "True", "true"):
        return "Zapisano."
    return text


def collect(context: dict, query) -> list[Komunikat]:
    """Every message the page was given, by level, each text once."""
    found: list[Komunikat] = []
    for level in LEVELS:
        if level == "blad" and context.get("komunikat_blad_lokalnie"):
            continue
        for source in (context.get(level), query.get(level) if query is not None else None):
            text = _text(level, source)
            if text and Komunikat(level, text) not in found:
                found.append(Komunikat(level, text))
    for level, value in context.get("komunikaty_strony") or ():
        text = _text(level, value)
        if level in LEVELS and text and Komunikat(level, text) not in found:
            found.append(Komunikat(level, text))
    return sorted(found, key=lambda m: LEVELS.index(m.level))


@pass_context
def komunikaty(context) -> list[Komunikat]:
    request = context.get("request")
    return collect(context, request.query_params if request is not None else None)


def redirect_query(**said: str | None) -> str:
    """`blad=...&zapisano=...` for a redirect, leaving out what was not said."""
    return "&".join(f"{level}={quote(text)}" for level, text in said.items() if text)


def reporting(on_failure: Callable[..., object], what: str = "action"):
    """What an action did not foresee is said on the page, not left to a 500.

    The known refusals already come back as a sentence; this is for the rest (a
    service that fails, a file that cannot be read), which a person otherwise
    sees as a button that did nothing.  `on_failure(message, *args, **kwargs)`
    is the redirect that carries the message back to the page, called with the
    action's own arguments.  The exception is logged as well, for whoever has
    to look into it.
    """
    def decorate(action):
        @functools.wraps(action)
        def wrapped(*args, **kwargs):
            try:
                return action(*args, **kwargs)
            except HTTPException:
                raise
            except Exception as error:                  # noqa: BLE001 - said to the person, and logged
                log.exception("%s %s failed", what, action.__name__)
                return on_failure(f"Nie udało się: {type(error).__name__}: {error}", *args, **kwargs)
        return wrapped
    return decorate
