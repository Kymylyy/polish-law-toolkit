"""Comparing each stored provision against the PDF lines that produced it.

A whole-act diff has to guess, afterwards, which provision a difference belongs
to - and it can miss the error that matters most, because text stored under the
wrong unit is still found *somewhere* and counted as a match.  Comparing per unit
inverts that: each unit is a few dozen words, so the diff is exact and instant,
and every difference arrives already attached to a provision.

What is compared:

* the **source** side is the raw text of the PDF lines the parser assigned to
  that unit - the ground truth, untouched;
* the **stored** side is what the database holds, with the markers put back.  A
  marker is not stored as text: ``Art. 505¹.`` lives in ``unit_type`` and
  ``number``.  A line reading ``Art. 1. 1. Ustawa reguluje…`` opens two units and
  appends the rest to the inner one, so the inner unit's reconstruction carries
  both markers - otherwise every unit in the act would look like a loss.

Differences are then *labelled* with the rule that explains them.  A label never
suppresses a difference; it only says why it is there, so the handful nothing
explains are easy to find among the hundreds that are routine.

**Why this is eight files.**  Two of the four banner comments in the 831-line
original marked out the text comparison; the third marked a second kind of
finding entirely, which by then was half the file.  Those are now modules, and
they may only depend downwards:

* :mod:`~polish_law_toolkit.diffing.model` - `Difference`, `SourceLine`, and the tables
  saying what each kind of finding means.  Imports nothing else here;
* :mod:`~polish_law_toolkit.diffing.reconstruct` - the stored side, with its markers
  rebuilt;
* :mod:`~polish_law_toolkit.diffing.classification` - which rule explains a difference.
  Not :mod:`polish_law_toolkit.pdf.classify`, which decides what a *PDF line* is;
* :mod:`~polish_law_toolkit.diffing.comparison` - the per-unit diff, and the findings
  that fall straight out of it;
* :mod:`~polish_law_toolkit.diffing.reading` - findings about the order and the
  boundaries of what was read;
* :mod:`~polish_law_toolkit.diffing.numbering` - findings about the numbering, read from
  the tree rather than the file, and so askable of a version nobody printed;
* :mod:`~polish_law_toolkit.diffing.storage` - what the parser hands over and what comes
  back out.

The layering is real but nothing enforces it: `reading` importing `numbering`
would close the loop, and only the first import would say so.  Every name the
rest of the application knows this by is re-exported below, and none of them
moved.
"""

from __future__ import annotations

from .classification import classify
from .comparison import compare, line_order_problem, orphans
from .model import (CHECK_KINDS, DIFF_GROUPS, EXPLAINED_BY_DEFAULT, EXPLAINED_ROLES,
                    GROUP_LABELS, INDEPENDENT_KINDS, KIND_LABELS, NEEDS_ATTENTION,
                    PARSER_CORRECTIONS, STRUCTURAL, Difference, SourceLine,
                    begins_the_new_wording, group_of, EXPLAINED_GROUPS, WHY,
                    NEIGHBOUR_KINDS, direction_of)
from .intrusions import edge_text, foreign_insertions
from .numbering import chapter_opening, numbering_gaps, section_sequence, sibling_order
from .reading import (detached_tails, interventions, reading_order_problems,
                      swallowed_markers, unterminated_units)
from .reconstruct import source_side, stored_side
from .storage import assignments_to_lines, counts_by_kind, load_opened

__all__ = [
    "CHECK_KINDS", "DIFF_GROUPS", "EXPLAINED_BY_DEFAULT", "EXPLAINED_ROLES", "GROUP_LABELS",
    "INDEPENDENT_KINDS", "KIND_LABELS", "group_of", "EXPLAINED_GROUPS", "WHY",
    "NEEDS_ATTENTION", "PARSER_CORRECTIONS", "STRUCTURAL", "NEIGHBOUR_KINDS", "direction_of",
    "Difference", "SourceLine", "assignments_to_lines", "begins_the_new_wording", "classify", "compare",
    "chapter_opening", "counts_by_kind", "detached_tails", "edge_text", "foreign_insertions", "interventions",
    "line_order_problem", "load_opened",
    "numbering_gaps", "orphans", "reading_order_problems", "section_sequence",
    "sibling_order", "source_side", "stored_side", "swallowed_markers",
    "unterminated_units",
]
