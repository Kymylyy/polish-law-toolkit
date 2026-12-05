"""Naming the rule that explains a difference.

A label never suppresses a difference; it only says why it is there, so the
handful nothing explains are easy to find among the hundreds that are routine.
Not :mod:`polish_law_toolkit.pdf.classify`, which decides what a *PDF line* is.
"""

from __future__ import annotations

import re

from ..text import SUPERSCRIPT_TO_PLAIN
from ..words import squash as _squash, tokens as _tokens


#: A raised index, in either of the two forms it can arrive in.
_HAS_INDEX = re.compile(r"\[\s*\d|[⁰¹²³⁴⁵⁶⁷⁸⁹ᵃ-ᶻʰⁱʲˡⁿᵒᵖʳˢᵗᵘᵛʷˣʸ]")


def _index_form(text: str) -> str:
    """Reduce a fragment to its bare characters, superscripts flattened.

    ``[ 1 ]`` and ``¹`` both come out as ``1``, which is what tells an index
    rendered as brackets from the same index rendered raised.
    """
    flattened = "".join(SUPERSCRIPT_TO_PLAIN.get(ch, ch) for ch in text)
    return _squash([flattened])


#: The punctuation a PDF and the parser may legitimately disagree about.  Signs
#: that carry meaning - "§", "%", quotation marks, brackets, a slash - are not
#: here on purpose: losing one of them changes what the provision says.
_LIGHT_PUNCTUATION = frozenset(",.;:\u00ad")

#: What a unit marker can look like once lifted into `unit_type`/`number`:
#: "Art. 5.", "§ 3.", "4h)", "a)", "2.".  A bare word never is one, and neither
#: is an empty fragment - "nie" or an added paragraph used to pass as a marker.
_MARKER_SHAPE = re.compile(
    r"(?:(?:Art\.|§)\s*(?:\d[\dA-Za-z\[\]¹²³⁴⁵⁶⁷⁸⁹⁰ᵃ-ᶻ]{0,7})?\s*\.?"
    r"|\d[\dA-Za-z\[\]¹²³⁴⁵⁶⁷⁸⁹⁰ᵃ-ᶻ]{0,7}\s*[.)]?"
    r"|[A-Za-z]{1,2}\s*[.)])"
)


#: One dash is as good as another when the act and the database spell the same
#: range or compound with different ones ("4)-6)" printed, "4)–6)" rebuilt).
_DASHES = {"–": "-", "—": "-", "‐": "-", "‑": "-"}


def _only_light_punctuation_differs(source_tokens: list[str], stored_tokens: list[str]) -> bool:
    keep = lambda toks: [_DASHES.get(t, t) for t in toks if t not in _LIGHT_PUNCTUATION]
    return keep(source_tokens) == keep(stored_tokens)


def classify(source: str, stored: str, *, hyphen_at_line_end: bool = True) -> str:
    """Name the rule that explains a difference, or call it unexplained.

    ``hyphen_at_line_end`` says whether every hyphen in ``source`` stood at the
    end of a PDF line.  Only then is a vanished hyphen a word rejoined across
    a line break; in the middle of a line it is a lost hyphen of a compound.
    """
    src_tokens, got_tokens = _tokens(source), _tokens(stored)
    if not source.strip() and not stored.strip():
        return "whitespace"

    if " ".join(src_tokens) == " ".join(got_tokens):
        return "whitespace"

    # Unit names are printed in caps but stored title-cased ("TYTUŁ" / "Tytuł").
    if " ".join(src_tokens).casefold() == " ".join(got_tokens).casefold():
        return "case"

    # A footnote marker is dropped from the body text by the layout stage.
    # Whitespace is squeezed out first: tokens joined with spaces turn "5)"
    # into "5 )", which is the same mark.
    if not stored.strip() and re.fullmatch(r"(?:\d+\))+", re.sub(r"\s+", "", source)):
        return "footnote_ref"

    # Only when an index is actually in play: this comparison drops all
    # punctuation, so without the guard it would swallow every punctuation
    # difference - including the hyphenation joins below.
    if ((_HAS_INDEX.search(source) or _HAS_INDEX.search(stored))
            and _index_form(source) == _index_form(stored)):
        return "superscript"

    same_letters = _squash(src_tokens) == _squash(got_tokens)
    # One dash for another: same tokens once the dashes are alike.  Nothing
    # vanished, so this is not the hyphen rule below.
    if [_DASHES.get(t, t) for t in src_tokens] == [_DASHES.get(t, t) for t in got_tokens]:
        return "punctuation"
    if same_letters:
        # The letters agree and only the breaks moved: either a word rejoined
        # across a line break, or punctuation the parser normalised.
        if "-" in source or "-" in stored or "–" in source or "\u00ad" in source:
            return "hyphenation" if hyphen_at_line_end else "unexplained"
        if _only_light_punctuation_differs(src_tokens, got_tokens):
            return "punctuation"
        return "unexplained"

    # A marker lifted out of the text and into `unit_type`/`number`.  The
    # fragment has to be there and have the shape of a marker; an empty one
    # "is contained" in any text and used to explain away added paragraphs.
    if source.strip() and _MARKER_SHAPE.fullmatch(source.strip()):
        # Only a marker that is gone from the text: "contained in" would call
        # "5" -> "15" or "30" -> "300" a marker too, which explains away a
        # changed number.
        if not stored.strip():
            return "marker"

    return "unexplained"
