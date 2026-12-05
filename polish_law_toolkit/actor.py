"""Who is making the change that is being written to the database.

The database layer records decisions (`db/events.py`) and must say who made
them, but it cannot know about the web: a decision is just as likely to come
from the terminal or a background job.  So the web layer says who is asking by
setting this variable for the length of the request (`web/app.py`), and
anything that writes a decision reads it.  Where nobody set it, the change is
the program's own and is recorded as `system`.

A context variable and not an argument because a decision is written four
calls below the route that received it, through methods written long before
there were accounts; adding a parameter to each would touch every caller and
every test, and forgetting one would silently record `system`.
"""

from __future__ import annotations

import contextvars

SYSTEM = "system"

#: The login of the person at the other end of the current request, if any.
CURRENT: contextvars.ContextVar[str | None] = contextvars.ContextVar("actor", default=None)


def who() -> str:
    return CURRENT.get() or SYSTEM
