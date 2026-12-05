"""Which provision is which, across every text of an act.

A path says where a provision sits; a node says what it is.  This package
gives every stored provision its node - minted for an act's first text,
inherited from the text before it for every later one - and keeps that chain
in step when texts arrive out of order.  It also holds the arithmetic of the
act's dated versions (`dated.py`: which version is in force on a date, the
intervals between base texts), because the chain is defined by it.

It lived in `versions/` until the core was found depending on it: every
import of a text reconciles that text's provisions against the one before it
(`graph.py`), the tekst ujednolicony included, so the chain is the core's
whether or not any module is installed (docs/plan-modularyzacji.md, §1).
Without dated versions a text simply has no dated predecessor, and every
provision is minted.
"""
