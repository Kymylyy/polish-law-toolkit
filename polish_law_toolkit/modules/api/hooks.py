"""What other modules may offer to the API, and what they answer.

Plain data and no imports from the package: the file a contributing module may
lean on without leaning on this module's insides (`modules/hooks.py`).

**`api.services`** (data).  Called once, with no arguments, when the application
is built, and answers a list of `Service`.  The module offers the router it
already has; this module mounts it under `/api/<name>` (so the router's paths
are relative to that, `""` being the service's root), puts it behind the gate
of the offering module and lists every route in the catalog `GET /api`, with
the first line of the handler's docstring as its description.  A service whose
name is taken, reserved or not a plain lowercase word is left out and said in
the catalog.  The offering module declares `enhances=("api",)`, so it is whole
without this module and has no API when it is absent.
"""

from __future__ import annotations

from dataclasses import dataclass

SERVICES = "api.services"


@dataclass(frozen=True)
class Service:
    """One group of routes a module offers over HTTP."""

    #: The URL segment: the routes are served under `/api/<name>`.
    name: str
    #: How the catalog names it, in Polish.
    label: str
    description: str
    #: Dotted path of a module with `router(deps)`, as `Module.routers` names them.
    router: str
