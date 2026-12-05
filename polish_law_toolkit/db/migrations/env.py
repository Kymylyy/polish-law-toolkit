"""Alembic's entry point for the core's own schema.

Every history - the core's here, each module's under its own `migrations/` -
runs through `schema.run_env`, so the address and the version table are
decided in one place.  `python -m polish_law_toolkit migrate` is how they are run
(`db/schema.py`); `alembic -x url=...` on this directory still works for the
core alone.
"""

from __future__ import annotations

from alembic import context

from polish_law_toolkit.db.schema import run_env

run_env(context, part="core")
