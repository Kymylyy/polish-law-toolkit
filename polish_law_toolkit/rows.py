"""The small things every layer needs when it reads or writes a database row.

Each was written three or four times over, in the modules, `completeness`,
`db` and `versions`, which is one copy per place that happened to need it first.
None is interesting enough to own a module of its own, and that is exactly
why they kept being rewritten: nobody looks for a home for two lines.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Mapping


def get(row: Mapping[str, Any], key: str) -> Any:
    """A column a database made before that column existed will not have.

    `Row` raises `IndexError` for a name it does not carry and a plain
    mapping raises `KeyError`, so both are caught: the callers here read rows
    that come from either.
    """
    try:
        return row[key]
    except (KeyError, IndexError):
        return None


def now() -> str:
    """The moment, as it is stored - UTC, to the second.

    Sub-second precision would only be noise: these stamp imports, readings and
    approvals, none of which happen twice in one second.
    """
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def citation(row: Mapping[str, Any] | None, *, missing: str = "") -> str:
    """How a provision is named, by whatever the row happens to carry.

    `citation` is the printed designation (`art. 16 ust. 1`), `label` what the
    parser called it, `path` the machine key - in that order, because that is
    the order of decreasing use to a person reading the answer.

    `missing` is what to say when the row carries none of them.  The identity
    chain wants an empty string, because it stores the result; the
    reconstruction report wants a dash, because it shows it.
    """
    if row is None:
        return missing
    keys = row.keys() if hasattr(row, "keys") else ()
    for name in ("citation", "label", "path"):
        if name in keys and row[name]:
            return str(row[name])
    return missing


def as_date(value: Any) -> date | None:
    """The day a stored timestamp names, whatever shape it arrived in.

    Two shapes meet whenever one of our own stamps is compared against one of
    the API's, and neither matches the other: `acts.change_date` comes from
    ELI naive and usually without an hour (`'2026-08-25T00:00:00'`), while
    everything we stamp ourselves goes through `now()` and is UTC-aware to the
    second (`'2026-09-15T11:02:41+00:00'`).

    So the comparison is on the day alone.  Compared as datetimes, a
    republication on the same day as our download would always look *older*
    than the download - midnight precedes every hour we could have fetched at
    - and the one case worth catching would be the one case silently dropped.
    Below the day is precision the API never gave us anyway.
    """
    if not value:
        return None
    try:
        when = datetime.fromisoformat(str(value))
    except ValueError:
        try:
            return date.fromisoformat(str(value)[:10])
        except ValueError:
            return None
    if when.tzinfo is not None:
        when = when.astimezone(timezone.utc)
    return when.date()
