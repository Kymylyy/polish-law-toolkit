"""The gate in front of a module's pages.

A module's routers are mounted when the server starts, whatever state the
module is in, because a router cannot be mounted later without a restart and
switching a module on must not need one (docs/plan-modularyzacji.md, §5.3).
So every request to one passes through this dependency first, which lets it
in only while the module is active and otherwise answers with what the
modules panel would say about it: not installed, switched off, waiting for
its schema to be updated.

The state is the registry's (`modules.is_active`), which another server on
the same database may have changed a moment ago - `modules/state.py` keeps
the answer for a few seconds, not for the life of the process.
"""

from __future__ import annotations

from typing import Callable

from fastapi import HTTPException

from .. import modules

#: Where the reader is sent to change it.
PANEL = "/ustawienia/moduly"


def module_gate(name: str) -> Callable[[], None]:
    """A dependency admitting a request only while module `name` is active."""

    def gate() -> None:
        if modules.is_active(name):
            return
        module = modules.get(name)
        label = module.label if module is not None else name
        raise HTTPException(404, (
            f"Moduł „{label}” nie jest teraz czynny: nie jest zainstalowany, jest "
            f"wyłączony albo czeka na aktualizację. Zmienisz to w Ustawieniach, "
            f"w zakładce Moduły ({PANEL})."))

    return gate
