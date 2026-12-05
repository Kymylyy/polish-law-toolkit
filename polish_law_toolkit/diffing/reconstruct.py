"""Rebuilding the stored side of the comparison, with the markers put back.

A marker is not stored as text: ``Art. 505¹.`` lives in ``unit_type`` and
``number``.  A line reading ``Art. 1. 1. Ustawa reguluje…`` opens two units and
appends the rest to the inner one, so the inner unit's reconstruction carries
both markers - otherwise every unit in the act would look like a loss.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from ..tree import marker_of
from ..words import tokens as _tokens
from .model import SourceLine


def _markers_on_one_line(opened: Sequence[Mapping[str, Any]], line_text: str = "") -> list[str]:
    """The markers one line puts back, a printed range collapsed to its ends.

    A line chains units of *different* kinds - "Art. 1. 1. 1)" - so two of the
    same kind on one line only ever come from a run the act printed as a range,
    "4h)-4j) (uchylone),".  Spelling every number of it back out would read as a
    difference from the PDF that nobody introduced.
    """
    kinds = {row["unit_type"] for row in opened}
    if (len(opened) > 1 and len(kinds) == 1 and kinds <= {"point", "letter"}
            and all(row["number"] for row in opened)):
        first, last = marker_of(opened[0]), marker_of(opened[-1])
        # The act prints "4l–4o)" as often as "4l)–4o)"; follow the line.
        bare = first.rstrip(")")
        if line_text.lstrip().startswith((bare + "–", bare + "-")) and not line_text.lstrip().startswith(first):
            first = bare
        return [f"{first}–{last}"]
    return [marker_of(row) for row in opened]


def stored_side(unit: Mapping[str, Any], lines: Sequence[SourceLine],
                units_by_id: Mapping[Any, Mapping[str, Any]]) -> str:
    """What the database holds for this unit, with its markers put back."""
    parts: list[str] = []
    seen: set[Any] = set()
    # The bracket the PDF printed *before* the marker, if it printed one there.
    bracket_first = ""
    for line in lines:
        fresh: list[Mapping[str, Any]] = []
        for opened in line.opened_ids:
            if opened in seen:
                continue
            seen.add(opened)
            other = units_by_id.get(opened)
            if other is not None:
                fresh.append(other)
        if fresh and not parts and line.text.lstrip()[:1] in ("[", "<"):
            bracket_first = line.text.lstrip()[0]
        parts += _markers_on_one_line(fresh, line.text)
    for field in ("heading", "intro_text", "text", "outro_text"):
        value = unit[field]
        if not value:
            continue
        # An annex's marker is its heading; emitting both would duplicate it.
        if parts and field == "heading" and value.startswith(parts[-1]):
            parts.pop()
        # The act prints a legal-state bracket in front of the marker
        # ("[4) z chwilą…") and the parser keeps it with the text ("[z chwilą…").
        # Putting the marker back before the bracket made the comparison itself
        # invent a difference for every such provision.
        elif parts and bracket_first and value.startswith(bracket_first):
            parts = [bracket_first + parts[0]] + parts[1:]
            value = value[1:].lstrip()
            bracket_first = ""
        parts.append(value)
    return " ".join(p for p in parts if p)


def source_side(lines: Sequence[SourceLine]) -> str:
    """The PDF's own words for this unit, exactly as they were typeset."""
    return " ".join(line.text for line in lines if line.text)


def _line_end_tokens(lines: Sequence[SourceLine]) -> set[int]:
    """Indexes, in the joined source text, of the last token of every line."""
    ends: set[int] = set()
    seen = 0
    for line in lines:
        if not line.text:
            continue
        count = len(_tokens(line.text))
        if count:
            seen += count
            ends.add(seen - 1)
    return ends


def _line_at_token(lines: Sequence[SourceLine], token_index: int) -> SourceLine | None:
    """Which line a token of the joined source text came from.

    The provision's lines are joined in order to make the source side, so
    counting tokens per line says where in the PDF a difference actually sits.
    """
    seen = 0
    last: SourceLine | None = None
    for line in lines:
        if not line.text:
            continue
        last = line
        seen += len(_tokens(line.text))
        if token_index < seen:
            return line
    return last
