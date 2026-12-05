"""Extension points a module offers to other modules, and what they put in them.

`Module.fragments`, `text_extras` and the rest let a module add to the *core's*
pages.  They cannot let one module add to another's: the pages of a module have no
slots another could use, and a slot carries markup and not the data behind it.  This is the other direction (see the plan of module hooks).

A module that owns a page declares what may be added to it
(`Module.hook_points`: `(name, kind, contract)`), and a module that wants to add
declares so (`Module.contributes`: `(point, spec)`).  A point is addressed as
`<owner>.<name>`, and comes in three kinds:

* **data** - the owner asks, each contribution answers with records the
  owner's *contract* describes (a plain-data file of the owner's, `hooks.py`),
  and the owner draws them.  The same records give HTML in the application and
  plain text in the export.  Contributions are called with a *list* of subjects
  and answer for all of them, so a list of two hundred acts costs a query per
  module and not per act.
* **slot** - the owner leaves a place in a template (`{{ slot('owner.place') }}`)
  and each contribution is a template of its own module put there.
* **event** - the owner announces a fact; each contribution is told.

What holds for all three, and why it is not left to each owner to remember:

* The owner knows the contract and never who contributes.  A contributor may
  lean only on a module it declares in `requires` or `enhances`; one that
  contributes to any other is taken for broken (`check`).
* Nobody there is an ordinary state.  Without contributors a point is empty;
  without its owner a contribution is never loaded.  A contribution counts only
  while the module that offers it *and* the owner are active.
* Showing must not take the page down.  A contribution that raises is left out
  and *said* (`Gathered.problems`), so the failure is visible and the page is
  not lost.  A contribution reads the database and nothing else: a page render
  must not wait on a service.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

from . import Module, active, load, present

log = logging.getLogger(__name__)

KINDS = ("data", "slot", "event")

#: A contribution that takes longer than this is logged; the page still waits
#: for it, because dropping a slow answer silently would be worse than slow.
SLOW_S = 0.25


def owner_of(point: str) -> str:
    return point.partition(".")[0]


def declared(modules: tuple[Module, ...] | None = None) -> dict[str, tuple[Module, str, str | None]]:
    """Every point the modules present offer, by `<owner>.<name>`."""
    out: dict[str, tuple[Module, str, str | None]] = {}
    for module in (present() if modules is None else modules):
        for name, kind, contract in module.hook_points:
            out[f"{module.name}.{name}"] = (module, kind, contract)
    return out


def check(found: dict[str, Module]) -> dict[str, str]:
    """The modules whose contributions break the rules, with why.

    Called by `present()` on the modules it found, so that a module that
    contributes to a point that is not declared, or to a module it does not
    name in `requires` or `enhances`, is left out like any other broken one
    and not left to fail the first time the point is asked.  A contribution
    to a module that is not here is fine: it is never loaded.
    """
    points = declared(tuple(found.values()))
    errors: dict[str, str] = {}
    for module in found.values():
        for point, _spec in module.contributes:
            owner = owner_of(point)
            if owner not in found:
                continue
            if owner not in module.requires and owner not in module.enhances:
                why = (f"Moduł {module.name!r} dokłada do {point!r}, a nie ma {owner!r} "
                       "w requires ani w enhances.")
            elif point not in points:
                why = f"Moduł {module.name!r} dokłada do {point!r}, którego {owner!r} nie ogłasza."
            else:
                continue
            # Every mistake said, not only the last: mending one should not
            # uncover the next only on the following start.
            errors[module.name] = f"{errors[module.name]} {why}" if module.name in errors else why
    return errors


def contributors(point: str) -> list[tuple[Module, str]]:
    """`(module, spec)` for every contribution to `point` that counts now."""
    on = {module.name for module in active()}
    if owner_of(point) not in on:
        return []
    return [(module, spec) for module in active() for name, spec in module.contributes
            if name == point]


@dataclass
class Gathered:
    """What the contributions to one point answered, and what failed."""

    results: list[tuple[Module, Any]] = field(default_factory=list)
    #: `(module, what went wrong)`: shown by the owner as one quiet line.
    problems: list[tuple[Module, str]] = field(default_factory=list)

    def __iter__(self):
        return iter(self.results)


def gather(point: str, *args: Any, **kwargs: Any) -> Gathered:
    """Ask every contribution to a *data* point, in module order."""
    out = Gathered()
    for module, spec in contributors(point):
        started = time.monotonic()
        try:
            out.results.append((module, load(spec)(*args, **kwargs)))
        except Exception as exc:                        # noqa: BLE001 - said, not hidden
            log.exception("contribution of %s to %s failed", module.name, point)
            out.problems.append((module, f"{type(exc).__name__}: {exc}"))
        took = time.monotonic() - started
        if took > SLOW_S:
            log.warning("contribution of %s to %s took %.2f s", module.name, point, took)
    return out


def notify(point: str, **payload: Any) -> list[tuple[Module, str]]:
    """Tell every contribution to an *event* point; a failure is logged and returned."""
    failed: list[tuple[Module, str]] = []
    for module, spec in contributors(point):
        try:
            load(spec)(**payload)
        except Exception as exc:                        # noqa: BLE001 - one listener must not stop the rest
            log.exception("contribution of %s to %s failed", module.name, point)
            failed.append((module, f"{type(exc).__name__}: {exc}"))
    return failed


def slot_templates(point: str) -> list[tuple[Module, str]]:
    """`(module, template)` for the contributions to a *slot* point."""
    return contributors(point)
