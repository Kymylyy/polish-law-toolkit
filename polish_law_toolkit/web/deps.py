"""What every route needs, gathered once instead of closed over fifty times.

`create_app` used to be one function of two thousand two hundred lines, with
every handler defined inside it so that it could see `settings`, `templates`
and `get_db`.  That is why it was one function: not because the routes belong
together, but because they all needed the same four names.

`Deps` is those names in an object.  Each `routes/*` module takes one and
returns an `APIRouter`, and unpacks what it needs at the top - so the handlers
themselves are unchanged, closures over exactly the same values they always
closed over.

Deliberately not FastAPI's own `Depends`.  FastAPI reads a handler's signature
to work out how to parse a request, so a dependency declared there is a
parameter like any other; adding one to fifty-five handlers is fifty-five
chances to turn a dependency into a query string the hard way.  A factory
returning a router costs one line per module and touches no signature at all.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Callable

from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates

from ..config import Settings
from ..db import Database, RunClaim
from . import person


@dataclass(frozen=True, slots=True)
class Deps:
    """The application's own state, as the routes see it."""

    settings: Settings
    templates: Jinja2Templates
    #: A fresh connection per request.  Cheap since `initialise` learned to ask
    #: the database whether it already has the schema; before that it was 280ms.
    get_db: Callable[[], Database]
    #: One synchronous import at a time, shared with the background jobs.
    import_lock: "jobs.runner.JobSlots"
    #: Whether the server is bound to this machine only.  It decides one thing:
    #: whether a settings page will accept a secret typed into a form.
    bound_to_loopback: bool

    @property
    def can_change(self) -> bool:
        """Whether the person making this request may change settings and run the machinery.

        With login on that is an administrator, wherever they sit; with login
        off it is what it always was - only a server bound to this machine.
        """
        if person.LOGIN_ON.get():
            who = person.CURRENT.get()
            return who is not None and who.role == person.ADMIN
        return self.bound_to_loopback

    def already_running(self, claim: RunClaim) -> RedirectResponse:
        """Send the person to the job already fetching this act.

        A refused claim is not an error: the work asked for is under way, and
        the page that shows it is exactly where a second click wanted to end
        up.  What it must not do is start the download again - see
        `Database.claim_run`.
        """
        return RedirectResponse(f"/importy/{claim.run_id}?juz_trwa=1", status_code=303)

