"""Which version of an act was in force on a given date.

A version is a full unit tree with a validity range.  Ranges are half-open -
`valid_from` inclusive, `valid_to` exclusive - so consecutive versions abut
without overlapping and every date belongs to exactly one of them.

The awkward cases are the point of this module.  An act's dated versions are
not a tidy partition of all time: they start when the act does, they can run
*into the future* because a change already passed takes effect in 2028, and
until every change has been applied there are stretches where the best we hold
is the text from before them.  A date landing in one of those stretches
must be answered honestly - here is the act as at the last date we are sure of,
and here is what you are not being shown - rather than with a version presented
as if it were exact.
"""

from __future__ import annotations

from polish_law_toolkit.db._row import Row

from dataclasses import dataclass
from datetime import date as Date
from bisect import bisect_right
from typing import Any, Mapping, Sequence

from ..kinds import BASE_KINDS, DATED_KINDS, UNIFIED_ARCHIVE_KIND, UNIFIED_TEXT_TYPE  # noqa: F401


def parse_date(value: str | Date | None) -> Date | None:
    """An ISO date, or nothing.  Anything unparseable is nothing, not an error."""
    if value is None or isinstance(value, Date):
        return value
    try:
        return Date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


@dataclass(frozen=True, slots=True)
class Resolution:
    """The answer to "what did the act say on this date?"."""

    version: Mapping[str, Any] | None
    asked: Date | None
    #: exact | before_act | approximate | none
    quality: str
    note: str = ""

    @property
    def exact(self) -> bool:
        return self.quality == "exact"

    @property
    def found(self) -> bool:
        return self.version is not None


def dated_versions(versions: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The versions that are placed in time, oldest first.

    A rendition with no date is not one of them: another printing of the act is
    another way of reading it, not another moment in its life.
    """
    placed = [
        version for version in versions
        if version["kind"] in DATED_KINDS and parse_date(version["valid_from"]) is not None
    ]
    # On a day a base text and a derived version share, the base goes first.
    # A change taking effect on the day of a published text belongs to the
    # interval that text opens (`[start, end)` everywhere), so it is applied
    # *to* that text and the result supersedes it the same day.  Ordering by id
    # alone got that right only when the derived version happened to be written
    # after the text it was built on - a text imported later put the base last,
    # served it in place of the change, and made it the predecessor the next
    # published text inherits from.
    return sorted(placed, key=lambda v: (parse_date(v["valid_from"]),
                                         v["kind"] == "derived", v["id"]))


def close_ranges(versions: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Fill in each version's `valid_to` from the start of the next one.

    Stored ranges can be open-ended, because when a version is built nobody yet
    knows what supersedes it.  Closing them is done on the way out rather than
    in the database, so that importing a new version never has to go back and
    rewrite the one before it.
    """
    ordered = dated_versions(versions)
    out: list[dict[str, Any]] = []
    for index, version in enumerate(ordered):
        row = dict(version)
        following = ordered[index + 1] if index + 1 < len(ordered) else None
        row["valid_to"] = following["valid_from"] if following is not None else None
        out.append(row)
    return out


def base_intervals(versions: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The spans between base texts, oldest first - what a derived version is built and measured over.

    Closed over the base texts *alone*.  Closing every dated version first and
    then keeping the bases gave each one a `valid_to` of the next version of any
    kind - so once derived versions existed, a base's interval ran only to the
    first of them.  Every caller wants the same three lines and one of them
    getting it wrong is a rebuild that deletes a sliver of each interval, so it
    is written here once: `chain.stale_versions` reconciles by it, and whatever
    builds or measures a span reads it to say which interval a version belongs
    to.

    The last one is open-ended - `valid_to` is `None` - and that is the whole
    of what cannot be checked: there is no later published text to compare a
    rebuild of it against.
    """
    return close_ranges([v for v in versions if v["kind"] in BASE_KINDS])


def interval_of(
    versions: Sequence[Mapping[str, Any]],
    version: Mapping[str, Any] | None,
) -> str:
    """Which interval a version falls in, as the `valid_from` opening it.

    Empty where the version is not dated, or where the act holds no base text
    at all.  What a view needs to link a derived version to the interval its
    accuracy was measured over: its own `valid_from` is the day a change took
    effect, which is almost never the day a base text starts, so linking by
    that reached an interval nobody was asking about.
    """
    # Indexed, not `.get`: this is handed a raw `act_texts` row as often as a
    # closed-range dict, and `Row` has no `.get`.  `valid_from` is a
    # column on every one of them, null for a text with no place in time.
    if version is None or not version["valid_from"]:
        return ""
    opening = [base for base in base_intervals(versions)
               if base["valid_from"] <= version["valid_from"]]
    return opening[-1]["valid_from"] if opening else ""


class DatedVersions:
    """A prepared set of dated versions, for asking about many dates.

    `version_at` closes every range on each call, which is right for one
    question and wasteful for thousands: a review that asks the same question
    about two thousand rows covering a couple of hundred distinct dates
    dominated the page by rebuilding all the ranges each time.

    So the ranges are closed once here, and the answers memoised by date.  The
    answer itself is unchanged - this is the same resolution, computed once.
    """

    __slots__ = ("versions", "_starts", "_answers")

    def __init__(self, versions: Sequence[Mapping[str, Any]]):
        self.versions = close_ranges(versions)
        self._starts = [parse_date(v["valid_from"]) for v in self.versions]
        self._answers: dict[Date | None, Resolution] = {}

    def at(self, when: str | Date | None) -> Resolution:
        asked = parse_date(when)
        answer = self._answers.get(asked)
        if answer is None:
            answer = self._resolve(asked)
            self._answers[asked] = answer
        return answer

    def _resolve(self, asked: Date | None) -> Resolution:
        ordered = self.versions
        if not ordered:
            return Resolution(None, asked, "none",
                              "Nie zaimportowano żadnej wersji tego aktu.")
        if asked is None:
            return Resolution(ordered[-1], None, "exact")

        # The last version that had started by then.  `bisect` over the starts,
        # which are already in order, instead of scanning them.
        index = bisect_right(self._starts, asked) - 1
        if index < 0:
            first = self._starts[0]
            return Resolution(
                None, asked, "before_act",
                f"Najstarsza posiadana wersja obowiązuje od {first.isoformat()}.",
            )

        version = ordered[index]
        if version.get("incomplete"):
            return Resolution(
                version, asked, "approximate",
                version.get("incomplete_note")
                or "Tej wersji nie udało się zbudować w całości.",
            )
        return Resolution(version, asked, "exact")


def version_at(
    versions: Sequence[Mapping[str, Any]],
    when: str | Date | None,
) -> Resolution:
    """The version in force on `when`.

    Returns the answer *and how good it is*, because those are different
    questions and the viewer has to be able to say which it got.

    One question, one answer.  Asking about many dates against the same
    versions is what `DatedVersions` is for.
    """
    asked = parse_date(when)
    ordered = close_ranges(versions)
    if not ordered:
        return Resolution(None, asked, "none",
                          "Nie zaimportowano żadnej wersji tego aktu.")
    if asked is None:
        return Resolution(ordered[-1], None, "exact")

    in_force = [v for v in ordered if parse_date(v["valid_from"]) <= asked]
    if not in_force:
        first = parse_date(ordered[0]["valid_from"])
        return Resolution(
            None, asked, "before_act",
            f"Najstarsza posiadana wersja obowiązuje od {first.isoformat()}.",
        )

    version = in_force[-1]
    if version.get("incomplete"):
        return Resolution(
            version, asked, "approximate",
            version.get("incomplete_note")
            or "Tej wersji nie udało się zbudować w całości.",
        )
    return Resolution(version, asked, "exact")


def is_future(version: Mapping[str, Any], today: Date | None = None) -> bool:
    """Whether a version's changes have not taken effect yet.

    Legitimate and worth showing: a change passed today can take effect in
    2028, so the versions run past the present.
    """
    starts = parse_date(version["valid_from"])
    return starts is not None and starts > (today or Date.today())


def span(
    versions: Sequence[Mapping[str, Any]],
    start: str | Date | None,
    end: str | Date | None,
) -> list[Mapping[str, Any]]:
    """Every version between two dates, the earlier one's version included.

    Comparing two dates means comparing the version in force at each, so a pair
    of dates inside one version yields a single version - and the caller can say
    "nothing changed between these dates" rather than showing an empty diff with
    no explanation.
    """
    first = version_at(versions, start).version
    last = version_at(versions, end).version
    if first is None or last is None:
        return [v for v in (first, last) if v is not None]
    ordered = close_ranges(versions)
    ids = [v["id"] for v in ordered]
    try:
        lo, hi = ids.index(first["id"]), ids.index(last["id"])
    except ValueError:                                   # pragma: no cover
        return [first, last]
    if lo > hi:
        lo, hi = hi, lo
    return ordered[lo:hi + 1]
