"""`{{ slot('<owner>.<name>') }}`: the templates other modules put into a place.

A module whose page has room for what another module adds writes the call where
the room is; each contribution (`modules/hooks.py`) is a template of the
contributing module, rendered with the page's own context.  Each is rendered
apart, so a contribution that fails is replaced by a line that says whose it was
and the rest of the page, and the other contributions, stay.
"""

from __future__ import annotations

import logging

from jinja2 import pass_context
from markupsafe import Markup, escape

from ..modules import hooks

log = logging.getLogger(__name__)


@pass_context
def hook_slot(context, point: str) -> Markup:
    out: list[Markup | str] = []
    for module, template in hooks.slot_templates(point):
        try:
            out.append(context.environment.get_template(template).render(context.get_all()))
        except Exception:                               # noqa: BLE001 - said, and the page stays
            log.exception("contribution of %s to %s failed", module.name, point)
            out.append(Markup('<p class="small muted">Nie udało się wczytać: {}.</p>').format(
                escape(module.label)))
    return Markup("".join(str(part) for part in out))
