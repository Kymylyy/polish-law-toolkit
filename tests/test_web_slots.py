"""The main page's per-act record: what we hold, artefact by artefact.

Every state below is one a real act in the working database is actually in, and
they are the reason a single column could not do this job: the artefacts finish
independently, so any one of them can be complete while the rest are empty.

The front page used to spell this out as six rows of buttons, one for each
artefact, each carrying its own "pobierz"/"odczytaj"/"pobierz ponownie" -
distinguishable only by hovering.  It now shows a five-segment readiness bar
(`_gotowosc.html`) - ✓/⚠/empty at a glance - and the buttons themselves moved
to `/stan` (`_karta.html`, `cards.material_groups`), grouped by
kind of document, one card per artefact with its own estimate and its own
words.
"""

import re

import pytest
from fastapi.testclient import TestClient

from polish_law_toolkit.config import Settings
from polish_law_toolkit.web.app import create_app
from helpers.acts import store


# ------------------------------------------------------------------ Polish


@pytest.mark.parametrize("n,expected", [
    (1, "1 uwaga"), (2, "2 uwagi"), (4, "4 uwagi"), (5, "5 uwag"),
    (12, "12 uwag"), (22, "22 uwagi"), (25, "25 uwag"), (184, "184 uwagi"),
])
def test_counts_take_the_right_polish_form(n, expected):
    from polish_law_toolkit.web.app import plural
    assert plural(n, "uwaga", "uwagi", "uwag") == expected
