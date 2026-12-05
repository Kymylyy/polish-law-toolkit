"""What the act still needs, as the cards that offer to fetch it.

The import screen is a list of what is missing and a button per gap.  Working
out which gaps there are, what each is called, and whether the last attempt
failed is this package; the template only lays the cards out.

Working out which gaps there are, what each is called and how they group is
:mod:`~polish_law_toolkit.web.cards.material`; the whole `/stan` page's context, so the
one page that shows every card assembles it in one named place, is
:mod:`~polish_law_toolkit.web.cards.stan`.  The states a module's own material can be in
(how far a reading got, what became of one stretch of it) are named by that
module.
"""

from __future__ import annotations

from .material import (MaterialCard, MaterialGroup, material_cards,
                       material_groups, rendition_rows)
from .stan import state_panel

__all__ = ["MaterialCard", "MaterialGroup", "material_cards", "material_groups",
           "rendition_rows", "state_panel"]
