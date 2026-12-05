"""Taking an act away from the server.

`single`   one text - its Tekst and Kontrola pages, its PDF - as four files.
           Unchanged since it was written, and deliberately so: it carries no
           JavaScript, it is what `GET /export.zip` serves, and it answers the
           one question an offline reviewer of one text has.

A module may export more of the act in a way of its own.

`EliClient` is re-exported because `single.export_act` looks it up on this
module, which is how the tests replace the download with a fixture.
"""

from __future__ import annotations

from ...eli_client import EliClient, TextRendition
from .single import export_act, render_plain_html, zip_export, _rewrite_links

__all__ = [
    "EliClient", "TextRendition", "export_act", "render_plain_html",
    "zip_export", "_rewrite_links",
]
