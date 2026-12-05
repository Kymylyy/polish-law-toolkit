"""The routers, in the order `create_app` mounts them.

Order is not decoration.  Starlette matches a request against the routes in
registration order and takes the first that fits, so a parameterised path
registered before a static one can shadow it.  Nothing here does - every
parameterised path in this application starts with a fixed segment (`/act/`,
`/api/`, `/importy/`, and each module's own) - which is why
these modules can be mounted in a readable order rather than the order
their handlers happened to be written in.  `tests/test_surface.py` pins the
resulting table so that stops being something to take on trust.
"""

from __future__ import annotations

from . import (act, api, automaty, corrections, files, harmonogram, home, imports, journal_panel, modules_panel,
               queue_panel, review, stan, zadania)

#: The core's routers, with the place each takes in the order of mounting.
#: Roughly outside-in: the front page, then the machinery behind it, then one
#: act read every way it can be read, then the review queues, then the files.
#: A module's routers come from its descriptor (`Module.routers`) with numbers
#: of their own, which is how the tekst ujednolicony's area lands after the
#: front page and the other modules' pages among the act's own - the order the
#: routes have always been mounted in, and the one `tests/test_surface.py`
#: pins.
ROUTERS = (
    (10, home),
    (35, modules_panel),
    (36, queue_panel),
    (37, journal_panel),
    (38, harmonogram),
    (39, automaty),
    (40, zadania),
    (60, imports),
    (70, act),
    (90, stan),
    (120, review),
    (140, corrections),
    (160, files),
    (170, api),
)


def mounted() -> list[tuple[str | None, object]]:
    """Every router module, the core's and the modules', in mounting order,
    each with the name of the module it belongs to (`None` for the core's).

    Sorted by number, and among equal numbers the core's first, then the
    modules' in the registry's order - stable, so the table never depends on
    which order Python happened to find the directories in.  Every module
    present, whatever its state: `create_app` puts a module's routers behind
    its gate (`web/gate.py`).
    """
    from ... import modules

    entries = [(order, 0, None, module) for order, module in ROUTERS]
    entries += [(order, 1, owner.name, modules.load(spec))
                for owner, (order, spec) in modules.contributions("routers")]
    return [(owner, module) for _order, _rank, owner, module
            in sorted(entries, key=lambda e: (e[0], e[1]))]
