"""The two edges: what the parser hands over, and what comes back out.

`assignments_to_lines` turns the parser's record of what it did into rows
ready for the database, `load_opened` decodes one of those columns again, and
`counts_by_kind` summarises a run of findings for a caption.
"""

from __future__ import annotations

import json
from typing import Any, Iterable, Mapping, Sequence

from .model import Difference, SourceLine


def counts_by_kind(items: Iterable[Any]) -> dict[str, int]:
    """How many of each `kind` - of `Difference`s here, and of
    `versions.compare.Change`s through the same name there."""
    counts: dict[str, int] = {}
    for item in items:
        counts[item.kind] = counts.get(item.kind, 0) + 1
    return counts


def assignments_to_lines(doc_lines: Sequence[Any], assignments: Sequence[Any],
                         unit_ids: Mapping[int, Any]) -> list[SourceLine]:
    """Turn the parser's record of what it did into rows ready for the database."""
    out: list[SourceLine] = []
    for assignment in assignments:
        line = doc_lines[assignment.line_index]
        out.append(
            SourceLine(
                ordinal=assignment.line_index,
                page=line.page,
                text=line.text,
                role=assignment.role,
                unit_id=unit_ids.get(id(assignment.unit)) if assignment.unit else None,
                opened_ids=tuple(
                    unit_ids[id(u)] for u in assignment.opened if id(u) in unit_ids
                ),
                intended_unit_id=(
                    unit_ids.get(id(assignment.reattached_from))
                    if getattr(assignment, "reattached_from", None) else None
                ),
                x0=line.x0, y0=line.bbox_y0, x1=line.x1, y1=line.bbox_y1,
                kind=line.kind,
                note_number=getattr(assignment, "note_number", None),
                refused_because=getattr(assignment, "refused_because", "") or "",
                set_aside_by=getattr(line, "set_aside_by", "") or "",
            )
        )
    return out


def load_opened(raw: str | None) -> tuple:
    return tuple(json.loads(raw)) if raw else ()
