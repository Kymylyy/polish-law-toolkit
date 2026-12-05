"""Layer 2's judgement: what OCR read on a page against what the text says.

Pure functions over strings, so what counts as "the same word" can be tested
without a renderer or Tesseract.  The comparison is a multiset of words *per
page* - not a sequence, because a two-column page is read down one column and
then the other by the parser and in whatever order Tesseract's layout analysis
chose, and an order-sensitive diff would call the whole page different.

Two findings come out, weighted differently.  A word OCR saw and the text lacks
is a hint: Tesseract misreads.  A *number* OCR saw and the text lacks is worth
more, because a dropped digit changes what a provision says while every word
around it still matches - the failure a word-overlap score of 98% cannot see.
"""

from __future__ import annotations

import difflib
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable, Sequence

from . import OCR_MIN_CONFIDENCE, OCR_WORD_SIMILARITY

#: Every letter, whatever the alphabet: a text layer that decodes a glyph to a
#: wrong character (`Û` for `ó`) must still keep that character in the word, or
#: the word is cut in two and the substitution is invisible.
_LETTERS = re.compile(r"[^\W\d_]+")
_HYPHENS = "-‐‑–—­"

#: An amount or a date as it is printed: digit groups joined by thin or
#: ordinary spaces, dots or commas.  Broader than any one notation on purpose -
#: both sides are reduced to their digits before being compared.
_NUMBER = re.compile(r"\d(?:[\d.,]*\d)?")
_GROUPED = re.compile(r"\d{1,3}(?:[   ]\d{3})+(?:,\d+)?")

#: Numbers printed apart that OCR reads as one - "29. 1." is `29.1.` - so a run
#: of up to three is also kept as a single number.
_SPACED = re.compile(r"\d+(?:[.,]?[ \u00a0\u2009]+\d+){1,2}")

#: An article number with a superscript, which the parser writes `23[1]`.  The
#: superscript is a few pixels high, and Tesseract reads the raised 1 as a 0, a
#: comma or nothing - `23¹` came back as `230,` - so an OCR number that is this
#: one with a digit after it is accepted as the same.  A deliberate hole in the
#: check, as narrow as it can be made: one digit, and only after a number the
#: text really does print with a superscript.
_SUPERSCRIPTED = re.compile(r"(\d+)\[[^\]]*\]")

#: A footnote call - `23)` - is typeset by the parser as a reference on the line
#: and does not stay in the line's text, so OCR finds a number the text has no
#: digits for.  Not a finding about the act.
_FOOTNOTE_CALL = re.compile(r"^\d+\)")

#: A one-digit number is a list marker, a footnote call or a column index, and
#: is everywhere on a page; a whole-page set of them proves nothing.
MIN_NUMBER_DIGITS = 2


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def word_keys(text: str) -> list[str]:
    """The words of a passage as lower-case letters, nothing else.

    Quotation marks, dashes and brackets fall away with everything else that is
    not a letter, which is what folds the typographic variants of a quote or a
    hyphen into nothing without a table of them.  Digits fall away too, and
    split a token where they stand - `2005r` is `r`, `14dni` is `dni` - because
    numbers are compared separately (`stored_numbers`): a digit string misread
    by one character is a different word and, compared as words, would be
    reported twice, and OCR glues a number to its unit where the text has a
    space.
    """
    return [w.lower() for w in _LETTERS.findall(text or "")]


def is_footnote_call(word: str) -> bool:
    """Whether an OCR word is a footnote call (`23)`), which the text never holds."""
    return bool(_FOOTNOTE_CALL.match(word))


def stored_numbers(texts: Iterable[str], min_digits: int = MIN_NUMBER_DIGITS) -> set[str]:
    """Every number the page's stored text carries, as bare digits.

    Both the whole of a grouped amount ("1 250,00" -> 125000) and each group on
    its own, because OCR reads the two halves of a spaced thousand as two words
    or as one depending on the day.
    """
    out: set[str] = set()
    for text in texts:
        for m in _GROUPED.finditer(text):
            out.add(_digits(m.group()))
        for m in _SPACED.finditer(text):
            out.add(_digits(m.group()))
        for m in _NUMBER.finditer(text):
            out.add(_digits(m.group()))
        for m in _SUPERSCRIPTED.finditer(text):
            out.update(m.group(1) + d for d in "0123456789")
    return {n for n in out if len(n) >= min_digits}


@dataclass(slots=True)
class Word:
    """One OCR word, reduced to what the comparison needs."""

    text: str
    confidence: float = 100.0
    #: Words of a formula are left out of the comparison: Tesseract reads
    #: stacked fractions and math-font symbols as noise, and the parser reads
    #: them as a block - see `pdf/blocks.py`.
    ignore: bool = False


@dataclass(slots=True)
class PageComparison:
    missing: list[str] = field(default_factory=list)   # OCR saw, text lacks
    extra: list[str] = field(default_factory=list)     # text has, OCR missed
    numbers_missing: list[str] = field(default_factory=list)


def _joined_across_lines(words: Sequence[Word]) -> dict[int, str]:
    """For each OCR word ending in a hyphen, the word it makes with the next.

    `rozporzą-` / `dzenie` is two OCR words and, to the parser, one line-end
    hyphenation it has already joined or kept; either way the page has the
    word, and reporting both halves as missing would be a finding about
    typesetting.
    """
    out: dict[int, str] = {}
    for i in range(len(words) - 1):
        if words[i].text and words[i].text[-1] in _HYPHENS:
            head = "".join(word_keys(words[i].text))
            tail = "".join(word_keys(words[i + 1].text))
            if head and tail:
                out[i] = head + tail
    return out


def compare_page(stored_lines: Sequence[str], ocr_words: Sequence[Word],
                 *, skip_numbers_of: Iterable[str] = ()) -> PageComparison:
    """Set OCR's reading of one page against the page's stored lines."""
    stored = Counter(k for line in stored_lines for k in word_keys(line))
    vocabulary = set(stored)
    # A stored line that ends in a hyphen and the line after it, joined.
    for first, second in zip(stored_lines, list(stored_lines)[1:]):
        if first.rstrip() and first.rstrip()[-1] in _HYPHENS:
            head, tail = word_keys(first)[-1:], word_keys(second)[:1]
            if head and tail:
                vocabulary.add(head[0] + tail[0])

    joined = _joined_across_lines(ocr_words)
    settled: set[int] = set()
    for i, whole in joined.items():
        if whole in vocabulary:
            settled.update((i, i + 1))

    left: list[str] = []
    for i, word in enumerate(ocr_words):
        if word.ignore or word.confidence < OCR_MIN_CONFIDENCE or i in settled:
            continue
        for key in word_keys(word.text):
            if len(key) < 2:
                continue
            if stored[key] > 0:
                stored[key] -= 1
            else:
                left.append(key)

    unmatched_stored = +stored  # drops zero counts
    # A misread is a near miss with a word the text *does* have and OCR did
    # not account for; pair those off before calling either side a finding.
    candidates = list(unmatched_stored.elements())
    missing: list[str] = []
    for key in left:
        close = difflib.get_close_matches(key, candidates, n=1,
                                          cutoff=OCR_WORD_SIMILARITY)
        if close:
            candidates.remove(close[0])
        else:
            missing.append(key)

    known = stored_numbers(list(stored_lines) + list(skip_numbers_of))
    seen_digits: set[str] = set()
    numbers: list[str] = []
    solid = [w for w in ocr_words
             if not w.ignore and w.confidence >= OCR_MIN_CONFIDENCE]
    for index, word in enumerate(solid):
        shown = "".join(m.group() for m in _NUMBER.finditer(word.text))
        if _FOOTNOTE_CALL.match(word.text):
            continue
        for m in _NUMBER.finditer(word.text):
            digits = _digits(m.group())
            if len(digits) < MIN_NUMBER_DIGITS or digits in known:
                continue
            # "1" and "250,00" read apart that the text has as "1 250,00" - or
            # the other way round: the two halves of one spaced amount are
            # one word or two depending on what Tesseract made of the gap.
            joins = set()
            if index + 1 < len(solid) and _NUMBER.fullmatch(solid[index + 1].text):
                joins.add(digits + _digits(solid[index + 1].text))
            if index and _NUMBER.fullmatch(solid[index - 1].text):
                joins.add(_digits(solid[index - 1].text) + digits)
            if joins & known or digits in seen_digits:
                continue
            seen_digits.add(digits)
            numbers.append(m.group() or shown)
    return PageComparison(
        missing=sorted(set(missing)), extra=sorted({c for c in candidates if len(c) >= 2}),
        numbers_missing=numbers)
