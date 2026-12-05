"""Alembic's entry point for this module's schema - see `polish_law_toolkit.db.schema`."""

from __future__ import annotations

from alembic import context

from polish_law_toolkit.db.schema import run_env

run_env(context, part="unified")
