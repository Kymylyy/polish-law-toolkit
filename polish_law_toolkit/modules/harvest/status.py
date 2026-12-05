"""What the bulk-fetching module says on the status strip of every page.

One thing only: that its first run waits for a person's answer.  The question
("Oznaczyć dotychczasowe akty jako ulubione?") is asked on `/pobieranie`, and
the queue does not start fetching until it is answered - but the strip said
"w toku" about the catalog it was reading meanwhile, and nothing anywhere else
said that it was waiting on somebody.  Whoever did not open that page did not
know there was a question.

Rendered into every page (`web.status.page_status`, `Module.status`), so it
must not raise and must stay cheap: once the question is answered it is one
read of a stored stamp.

Said only once a pass has stopped on the question (`jobs.run` stamps its
last batch when it does): an installation with acts that never switched the
bulk fetching on has not been asked anything, and a strip claiming otherwise
would be one more thing on every page that means nothing.
"""

from __future__ import annotations

from typing import Any

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database


def strip(db: Database, settings: Settings, *, probe: bool = True) -> dict[str, Any]:
    from polish_law_toolkit.modules.harvest import catalog, control, seed

    try:
        if seed.decided_at(db) or not db.harvest_get(control.LAST_BATCH):
            return {}
        waiting = sum(seed.preview(db, catalog.providers()).values()) > 0
    except Exception:                         # noqa: BLE001 - never break a page over this
        db.conn.rollback()
        return {}
    return {"harvest_question": True, "attention": True} if waiting else {}
