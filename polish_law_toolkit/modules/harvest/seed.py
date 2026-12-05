"""The first bulk run marks the acts already held as favorites - once, and only when told.

Everything the library holds when the bulk fetching is first switched on was put
there by a person, one act at a time, so it is what they care to keep current.
Marking it is a decision with a cost (favorites are looked at twice a day, and
that is budget), so it is shown first - how many acts, per kind of document -
and written only on a yes; a no is remembered as well, and the question is not
asked again.  Either answer is stamped in `harvest_state`, and the stamp is what
keeps an act a person later unmarks from coming back.

The marking itself is the provider's (`Provider.mark_held_as_favorites`): this
module writes none of the tables the favorites live in.
"""

from __future__ import annotations

from datetime import datetime
from typing import Mapping

from polish_law_toolkit.fetching import Provider
from polish_law_toolkit.modules.harvest import control

SOURCE = "seed"


def decided_at(db) -> str | None:
    return db.harvest_get(control.SEEDED)


def preview(db, available: Mapping[str, Provider]) -> dict[str, int]:
    """How many acts each provider holds now, and so would be marked."""
    return {kind: int(provider.held_count(db)) for kind, provider in available.items()}


def needs_decision(db, available: Mapping[str, Provider]) -> bool:
    """Whether the first run still waits for a yes or a no.

    Not when nothing is held: there is nothing to ask about, and the stamp is
    written so that acts fetched from now on are never mistaken for ones a
    person chose.
    """
    if decided_at(db):
        return False
    if sum(preview(db, available).values()) == 0:
        db.harvest_set(control.SEEDED, control.iso(control.utcnow()))
        db.conn.commit()
        return False
    return True


def apply(db, available: Mapping[str, Provider], now: datetime | None = None) -> dict[str, int]:
    """Mark every held act as a favorite, once; the counts per provider, or `{}` if already decided."""
    if decided_at(db):
        return {}
    marked = {kind: int(provider.mark_held_as_favorites(db, SOURCE))
              for kind, provider in available.items()}
    db.harvest_set(control.SEEDED, control.iso(now or control.utcnow()))
    db.conn.commit()
    return marked


def skip(db, now: datetime | None = None) -> None:
    """Decide not to mark anything; the question is not asked again."""
    if not decided_at(db):
        db.harvest_set(control.SEEDED, control.iso(now or control.utcnow()))
        db.conn.commit()
