"""Rebuilding the unit hierarchy from the flat rows the database returns.

`units` rows come back ordered by `seq`, which is document order, but the shape
of the act lives in `parent_id`.  Three places need to walk that shape - the
viewer, the CLI and the verifier - so the indexing lives here once.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping


def group_children(rows: Iterable[Mapping[str, Any]]) -> dict[Any, list]:
    """Index unit rows by parent id.

    A row whose parent is not part of ``rows`` is treated as a root, so a
    subtree fetched on its own (``get_subtree``) nests just like a whole act.
    """
    rows = list(rows)
    present = {row["id"] for row in rows}
    by_parent: dict[Any, list] = {}
    for row in rows:
        parent = row["parent_id"] if row["parent_id"] in present else None
        by_parent.setdefault(parent, []).append(row)
    return by_parent


def marker_of(row: Mapping[str, Any]) -> str:
    """The unit's marker as the act prints it, e.g. ``Art. 505¹.`` or ``2)``.

    The marker is not stored as text - it is held as `unit_type` and `number` -
    so anything comparing the database against the PDF has to put it back.
    """
    unit_type = row["unit_type"]
    number = row["number"] or ""
    if unit_type == "article":
        return f"Art. {number}."
    if unit_type == "paragraph":
        return f"§ {number}."
    if unit_type == "section":
        return f"{number}."
    if unit_type in ("point", "letter"):
        return f"{number})"
    if unit_type == "tiret":
        return "–"
    if unit_type == "double_tiret":
        return "– –"
    if unit_type == "interlude":
        return ""
    return row["label"] or ""
