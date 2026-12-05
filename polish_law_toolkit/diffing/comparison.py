"""The per-unit diff itself, and the two findings that fall straight out of it.

A whole-act diff has to guess, afterwards, which provision a difference
belongs to.  Comparing per unit inverts that: each unit is a few dozen words,
so the diff is exact and instant, and every difference arrives already
attached to a provision.
"""

from __future__ import annotations

import difflib
import re
from typing import Any, Mapping, Sequence

from ..words import tokens as _tokens
from .classification import classify
from .model import EXPLAINED_ROLES, Difference, SourceLine
from .reconstruct import _line_at_token, _line_end_tokens, source_side, stored_side


_HYPHENS = ("-", "–", "\u00ad")


def _hyphen_joins_lines(tokens: Sequence[str], line_ends: set[int], k: int) -> bool:
    """Whether the hyphen at token ``k`` is part of a word broken across lines.

    Besides a hyphen that ends a line, a compound already containing a hyphen
    is broken as "oszczędnościowo-" / "-kredytowa": the second dash opens the
    next line and the pair is written back as one.
    """
    return k in line_ends or (k - 1 in line_ends and tokens[k - 1] in _HYPHENS)


def compare(rows: Sequence[Mapping[str, Any]], lines: Sequence[SourceLine]) -> list[Difference]:
    """Diff every unit against the PDF lines that produced it.

    The sequences are a few dozen tokens long, so this uses `difflib` directly -
    no shingles, no windowing, no heuristic beyond difflib's own.
    """
    units_by_id = {row["id"]: row for row in rows}
    by_unit: dict[Any, list[SourceLine]] = {}
    for line in lines:
        if line.unit_id is not None:
            by_unit.setdefault(line.unit_id, []).append(line)

    differences: list[Difference] = []
    for unit_id, unit_lines in by_unit.items():
        unit = units_by_id.get(unit_id)
        if unit is None:
            continue
        source = source_side(unit_lines)
        stored = stored_side(unit, unit_lines, units_by_id)
        src_tokens, got_tokens = _tokens(source), _tokens(stored)
        if src_tokens == got_tokens:
            continue

        line_ends = _line_end_tokens(unit_lines)
        matcher = difflib.SequenceMatcher(None, src_tokens, got_tokens, autojunk=False)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "equal":
                continue
            src_part = " ".join(src_tokens[i1:i2])
            got_part = " ".join(got_tokens[j1:j2])
            at = _line_at_token(unit_lines, i1) or unit_lines[0]
            differences.append(
                Difference(
                    unit_id=unit_id,
                    page=at.page,
                    kind=classify(
                        src_part, got_part,
                        hyphen_at_line_end=all(
                            _hyphen_joins_lines(src_tokens, line_ends, k)
                            for k in range(i1, i2) if src_tokens[k] in _HYPHENS),
                    ),
                    source_text=src_part,
                    stored_text=got_part,
                    line_x0=at.x0, line_y0=at.y0, line_x1=at.x1, line_y1=at.y1,
                )
            )

    differences.sort(key=lambda d: (d.page, str(d.unit_id)))
    return differences


_WORD = re.compile(r"[^\W\d_]{3,}", re.UNICODE)


def _words_in(line_text: str, stored: str) -> bool:
    """Whether (nearly) all the words of a line stand in the stored text it was filed under."""
    words = {w.lower() for w in _WORD.findall(line_text or "")}
    if not words:
        return True
    have = {w.lower() for w in _WORD.findall(stored or "")}
    return len(words & have) >= 0.8 * len(words)


def orphans(lines: Sequence[SourceLine], footnotes: Mapping[int, str] | None = None,
            margin_notes: Mapping[int, str] | None = None) -> list[SourceLine]:
    """Lines that reached no unit and whose role does not explain why.

    A `footnote`/`margin` line is not in `EXPLAINED_ROLES` - it is only
    explained once it actually reached a note, i.e. carries a `note_number`.
    One with none is drifting small type nobody could place, which is exactly
    the case that used to vanish silently: a formula's numerator, glued onto
    whatever footnote happened to be open 24 pages earlier.
    """
    out = []
    for line in lines:
        if line.unit_id is not None:
            continue
        if line.role in ("footnote", "margin"):
            if line.note_number is None and line.text.strip():
                out.append(line)
                continue
            # K3.3: a line is explained only if its words are in the note it was
            # filed under.  One note overwritten by another leaves its lines with
            # a number and with no text anywhere - the case this used to hide.
            held = footnotes if line.role == "footnote" else margin_notes
            if held is not None and line.note_number is not None and line.text.strip():
                if not _words_in(line.text, held.get(line.note_number, "")):
                    out.append(line)
            continue
        if line.role in EXPLAINED_ROLES:
            continue
        if line.text.strip():
            out.append(line)
    return out


def line_order_problem(lines: Sequence[SourceLine], expected: int) -> str | None:
    """Check the lines cover the document once each.

    A line stored twice, or lost on the way from the reader to the database.
    Not the order: the lines are read back `ORDER BY ordinal`, so they are
    sorted by construction and a check on it could never fail.  Nor which
    provision a line went to - a line under the wrong unit has the same number
    - which `reading_order` and `unit_ending` look at.
    """
    ordinals = [line.ordinal for line in lines]
    # Duplicates first: a line stored twice also changes the count, and saying
    # "duplicated" is more useful than saying "one too many".
    if len(set(ordinals)) != len(ordinals):
        return f"{len(ordinals) - len(set(ordinals))} wierszy powtórzonych"
    if len(ordinals) != expected:
        return f"{len(ordinals)} wierszy zapisanych, {expected} w dokumencie"
    return None
