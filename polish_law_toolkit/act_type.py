"""Whether an act is a statute, a regulation or something else, as a list filter.

Read from the act's title: the lists that offer the filter select their rows
without the ELI `type` field, and the title opens with the kind in the
Dziennik Ustaw's own wording ("Ustawa z dnia ...", "Rozporządzenie Ministra
...").  Kept here, beside the core, so that each module can offer the filter
without importing another.

Pure functions: nothing here reads the database or knows a module exists.
"""

from __future__ import annotations

from typing import Iterable

#: The filter's values as they appear in the address (`?rodzaj=`), with the
#: label the page shows.  `inne` is everything else - notices, resolutions,
#: the Constitution - so that the three always add up to the whole list.
KINDS = (("ustawa", "Ustawy"), ("rozporzadzenie", "Rozporządzenia"), ("inne", "Inne"))

_KEYS = {key for key, _ in KINDS}


def kind_of_title(title: str | None) -> str:
    """`ustawa`, `rozporzadzenie` or `inne`, from how the title begins."""
    opening = (title or "").lstrip().lower()
    if opening.startswith("ustawa"):
        return "ustawa"
    if opening.startswith("rozporządzenie"):
        return "rozporzadzenie"
    return "inne"


def clean_kind(value: str | None) -> str:
    """The filter value as sent, or empty when it is not one we offer.

    An address typed by hand, or kept from a version with other kinds, shows
    the whole list instead of an empty one with no filter to take off.
    """
    return value if value in _KEYS else ""


def kind_counts(titles: Iterable[str | None]) -> dict[str, int]:
    """How many of the titles fall under each kind, every kind present."""
    counts = {key: 0 for key, _ in KINDS}
    for title in titles:
        counts[kind_of_title(title)] += 1
    return counts
