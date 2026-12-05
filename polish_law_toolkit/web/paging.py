"""One page of a long list, and the links either side of it.

Every queue in the interface is longer than a screen - an act can carry two
thousand items - and every one of them pages the same way.
"""

from __future__ import annotations

from dataclasses import dataclass


#: Differences shown on one review page before asking for a filter.
#:
#: Kept for `/porownanie` and the export; `/kontrola` pages properly now.  A
#: difference card is not small - it carries the whole containing provision,
#: its source lines and an embedded PDF - so two hundred of them made a
#: seventeen-megabyte page, and the three thousand two hundred behind it had
#: no reachable evidence at all while a single button settled every one.
REVIEW_PAGE_LIMIT = 200


#: How large a containing provision may be before `/kontrola` stops rendering
#: it whole as a difference's context.  See `_diff_context`.
CONTEXT_UNIT_LIMIT = 120


#: Changes shown on one two-date comparison before asking for a narrower span.
CHANGES_PAGE_LIMIT = 300


#: Page sizes the reader can choose between, and the one they get unasked.
PAGE_SIZES = (25, 50, 100, 200)


DEFAULT_PAGE_SIZE = 50


@dataclass(frozen=True)
class Page:
    """Where the reader is in a filtered list, and the way onward.

    Clamped rather than validated: a page number past the end, or a size nobody
    offered, is a link someone edited or a filter that shrank under them.  The
    useful answer is the nearest real page, not an error.
    """

    total: int
    number: int = 1
    size: int = DEFAULT_PAGE_SIZE

    def __post_init__(self) -> None:
        size = self.size if self.size in PAGE_SIZES else DEFAULT_PAGE_SIZE
        object.__setattr__(self, "size", size)
        object.__setattr__(self, "number", max(1, min(self.number, self.pages)))

    @property
    def pages(self) -> int:
        return max(1, -(-self.total // self.size))       # ceiling division

    @property
    def offset(self) -> int:
        return (self.number - 1) * self.size

    @property
    def first_row(self) -> int:
        return self.offset + 1 if self.total else 0

    @property
    def last_row(self) -> int:
        return min(self.offset + self.size, self.total)

    @property
    def has_previous(self) -> bool:
        return self.number > 1

    @property
    def has_next(self) -> bool:
        return self.number < self.pages

    @property
    def sizes(self) -> tuple[int, ...]:
        return PAGE_SIZES
