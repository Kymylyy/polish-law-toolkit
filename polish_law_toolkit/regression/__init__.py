"""Catching a parser regression before an audit or a person has to.

Three layers, rising in cost. `facts` pins claims a person has already
checked about real acts to the exact PDF they were checked against - cheap
enough to run on every `pytest`, and the thing that turns "fix it, then
compare a few PDFs by hand in a scratchpad" into "fix it until the test
passes". `snapshot`/`compare` read a slice of the corpus with the parser as
it stands, keep just enough of the result to diff, and turn two such
readings - one from before a change, one from after - into a report grouped
by what changed, not a per-text wall of numbers. `verify.independent`'s
`word_alignment_score` (layer C, not living here) judges a unit whose text
changed: is the new wording closer to, or further from, what PDFium reads on
that page than the old wording was.

See `docs/proces-importu.md`, section 14.
"""

from __future__ import annotations

from .compare import RegressionReport, compare_snapshots
from .facts import FACTS, KnownFact, check_fact, matches_disk, resolve_file
from .snapshot import (Snapshot, SnapshotFormatError, TextSnapshot, discover_texts, load_snapshot,
                       save_snapshot, take_snapshot)

__all__ = [
    "FACTS", "KnownFact", "check_fact", "matches_disk", "resolve_file",
    "Snapshot", "SnapshotFormatError", "TextSnapshot", "discover_texts", "load_snapshot",
    "save_snapshot", "take_snapshot",
    "RegressionReport", "compare_snapshots",
]
