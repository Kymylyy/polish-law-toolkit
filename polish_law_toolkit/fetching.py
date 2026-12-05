"""What a module offers when somebody wants every document of its kind fetched and kept current.

A module that schedules bulk work (the one that fetches the whole library in the
background) must not import the module that knows how a document is fetched: it
would then depend on the very modules whose absence it should survive.  So the
modules that know a kind of document describe it here - when it is held, how
it is fetched, how it is checked against the source - and `Module.fetch_providers`
hands the description over; the scheduler calls those and names none of them.

The contract is deliberately small.  A provider decides three things about an
entry of the catalog of acts (the listing the source serves per year):

* whether the provider wants it at all, and in which *wave* (`wants`), so that
  a person can say "the in-force statutes first" and widen the scope later;
* whether it is held already (`have`), which turns a fetch into a check;
* what a fetch and a check do (`fetch`, `check`), each returning a
  `FetchResult`, never raising for an act the source would not give: a loop over
  eight hundred acts must reach the eight hundredth.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

#: What `FetchResult.outcome` can be.
FETCHED = "pobrano"          # nothing was held, and now it is
CHANGED = "zmieniono"        # held, and the source serves something newer
UNCHANGED = "bez zmian"      # held, and the source serves the same
ABSENT = "brak u źródła"     # the source has no such document for this act
FAILED = "błąd"              # the attempt failed; try again later


@dataclass(frozen=True, slots=True)
class FetchContext:
    """What a provider gets to work with: the connection, the client, the settings."""

    db: Any
    client: Any
    settings: Any
    run_id: int | None = None


@dataclass(frozen=True, slots=True)
class FetchResult:
    outcome: str
    detail: str = ""
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.outcome != FAILED


@dataclass(frozen=True)
class Provider:
    """One kind of document a module can fetch and keep current."""

    #: Stable name stored with queue rows (`unified-text`).
    kind: str
    label: str
    #: `(entry) -> wave | None`: the wave this provider puts a catalog entry in
    #: (1 first), or `None` when it is not a document of this kind.  `entry`
    #: carries `act_type`, `status`, `eli`, `year`, `title` as the listing gives them.
    wants: Callable[[Mapping[str, Any]], int | None]
    have: Callable[[Any, str], bool]
    fetch: Callable[[FetchContext, str], FetchResult]
    check: Callable[[FetchContext, str], FetchResult]
    #: `(db) -> set of addresses`: the acts somebody marked as favorites.
    favorites: Callable[[Any], set[str]]
    #: `(db) -> int` and `(db, source) -> int`: how many held acts there are,
    #: and marking all of them as favorites (what the first bulk run does once).
    held_count: Callable[[Any], int]
    mark_held_as_favorites: Callable[[Any, str], int]
    #: Requests to the source a check and a first fetch cost, for the budget
    #: to know whether the next act fits before it is started.
    requests_per_check: int = 2
    requests_per_fetch: int = 3
    #: Acts of this kind that have been held *by this provider* may be listed
    #: for the panel: `(db) -> set of addresses`.  Optional.
    held: Callable[[Any], set[str]] | None = None
    extra: Mapping[str, Any] = field(default_factory=dict)
