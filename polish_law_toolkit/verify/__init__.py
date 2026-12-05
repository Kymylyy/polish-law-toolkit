"""Checking a stored act against the PDF it was imported from.

The test suite guards the *parser* against page excerpts committed to the
repository.  It says nothing about the act you just imported, which is the thing
you actually want to trust.  This package answers that question instead: it reads
back what was written to the database, renders it out as running text, and
compares it with the PDF word by word.

The comparison needs two corrections to mean anything:

* **markers are structure, not text.** The PDF reads ``Art. 505[1].``; the
  database holds that as ``unit_type='article', number='505¹'``.  Rebuilding the
  marker (:func:`polish_law_toolkit.tree.marker_of`) is what keeps every unit in the act
  from looking like a deletion.
* **superscripts are folded on the source side.**  ``Art. 505[1].`` is two word
  tokens and ``Art. 505¹.`` is one, so without folding the Code of Civil
  Procedure's 2 036 articles alone produce some 1 800 phantom mismatches.

**Why this is eight files.**  It was one file of 1 253 lines holding every
check there is, and the three banner comments already cut into it were the
author saying where the seams were.  They are now modules, in the order they may
depend on each other - `model` and `labels` import nothing here, `content`
imports both, `structural` imports `content`, `history` imports `identity`,
and `run` imports the lot:

* :mod:`~polish_law_toolkit.verify.model` - `Check`, `Report`, and reading the stored
  side back out as running text;
* :mod:`~polish_law_toolkit.verify.labels` - the Polish caption and help text per check,
  needed by things that never run one;
* :mod:`~polish_law_toolkit.verify.content` - the checks that ask whether the words came
  across, every one of which needs the PDF;
* :mod:`~polish_law_toolkit.verify.structural` - the checks that ask whether the shape
  can be right, and `checks_from_diffs`, which answers them again from stored
  findings after somebody approves something;
* :mod:`~polish_law_toolkit.verify.identity` - which version this is, and whether the
  chain it hangs from still holds;
* :mod:`~polish_law_toolkit.verify.corrections` - whether what a person corrected in this
  file still applies.  Not :mod:`polish_law_toolkit.corrections`, which is where a
  correction is *made*; this only asks after it;
* :mod:`~polish_law_toolkit.verify.history` - what the version before this one had and
  this one does not, and the one seam (`verify_against_history`) through which
  every check needing the act's *other* versions reaches its six callers;
* :mod:`~polish_law_toolkit.verify.run` - the two entry points that run them.

The honest cost, stated rather than discovered later: the layering is real but
it is not enforced, and one import the wrong way round - `content` reaching for
`structural` - turns it into a cycle that only shows up at first import.  The
names below are what the rest of the application knows this by, and none of
them moved.
"""

from __future__ import annotations

from .content import article_order_breaks, basis_note_conflicts
from .corrections import verify_corrections
from .history import verify_against_history
from .identity import verify_identity
from .labels import CHECK_HELP, CHECK_LABELS, NEEDS_A_PDF
from .model import Check, Report, stored_text
from .run import verify_text
from .structural import checks_from_diffs

__all__ = [
    "CHECK_HELP", "CHECK_LABELS", "NEEDS_A_PDF", "Check", "Report",
    "article_order_breaks", "basis_note_conflicts", "checks_from_diffs",
    "stored_text", "verify_against_history", "verify_corrections",
    "verify_identity", "verify_text",
]
