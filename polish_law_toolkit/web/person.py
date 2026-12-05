"""Who is making the request being served, as the core's pages and routes may ask.

The core has no accounts.  A module that brings login (`Module.request_gates`)
sets these two for every request it lets through; without one nothing is set,
and the application behaves as it does on its own: a server bound to this
machine may change settings and run the machinery, one open to the network may
not (`Deps.can_change`, and the middleware in `web/app.py` that shuts the
machinery for a stranger).

They are context variables and not parameters because the places that decide
"may this change settings" are many routes written before there was any notion
of a person, and each already holds `deps`.  What is put in `CURRENT` is
whatever the module calls a person, so long as it has `login`, `role` (one of
`ROLES`), `label`, `must_change_password` and `at_least(role)`.
"""

from __future__ import annotations

import contextvars
from typing import Any

READER, REVIEWER, ADMIN = "czytelnik", "recenzent", "administrator"
#: From the least a person may do to the most.
ROLES = (READER, REVIEWER, ADMIN)

#: The signed-in person for this request, or `None`.
CURRENT: contextvars.ContextVar[Any] = contextvars.ContextVar("person", default=None)
#: Whether login is on for this request, so that "nobody is signed in" can be
#: told apart from "nothing here asks anybody to sign in".
LOGIN_ON: contextvars.ContextVar[bool] = contextvars.ContextVar("login_on", default=False)
