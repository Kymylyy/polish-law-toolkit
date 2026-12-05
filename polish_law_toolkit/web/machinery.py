"""Which writes belong to the machinery, and so to an administrator alone.

A reviewer's work is deciding: approving a difference, correcting a reading.  Everything that starts a download or an import, spends
money, changes how a part fetches (its limits, plan, pause) or stops somebody's
job is the machinery, and `docs/uzytkownicy-i-role.md` keeps it for the
administrator.  It used to be left to each route to ask `Deps.can_change`, and
the routes added later forgot; one rule, applied by the gate before any route
runs, cannot be forgotten by a new one.

The core lists its own paths here; every module declares its own
(`Module.machinery`), so that nothing here has to name a module.
"""

from __future__ import annotations

import re

CORE = tuple(re.compile(p) for p in (
    r"^/(?:import|przetworz-wszystko|wczytaj-wszystko|zaktualizuj-wszystko)$",
    r"^/act/[^/]+/[^/]+/[^/]+/aktualizuj$",
    r"^/zadania/[^/]+/(?:zatrzymaj|wznow)$",
    r"^/harmonogram(?:/|$)",
    r"^/automaty(?:/|$)",
))


def is_machinery(method: str, path: str) -> bool:
    """Whether this request writes something only an administrator may."""
    if method in ("GET", "HEAD", "OPTIONS"):
        return False
    from .. import modules

    if any(p.search(path) for p in CORE):
        return True
    return any(re.search(pattern, path) for module in modules.present() for pattern in module.machinery)
