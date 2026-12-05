"""A font that decodes wrongly, found from what OCR keeps reading instead.

When a PDF's text layer maps a glyph to the wrong character - the 1993 text of
the CIT act prints `ó` and stores `Û` - every word with that letter is wrong in
the same way, and each is a one-character difference that a per-word check
excuses as a misreading.  Added up over the whole text, though, the pattern is
unmistakable: the same stored character, read as the same other character,
again and again, on page after page.  A misreading is random; a decoding error
is a rule.

Pure: it adds up what `align` counted for each page.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Mapping, Sequence

from . import CHAR_DISAGREEMENT, CHAR_EVIDENCE, CHAR_MIN_PAGES


@dataclass(frozen=True, slots=True)
class Confusion:
    stored: str
    seen: str
    times: int        # how often OCR saw `seen` where the text has `stored`
    of: int           # how often the text has `stored` at all
    pages: int


def confusions(pages: Sequence[Mapping]) -> list[Confusion]:
    """The characters of one text that OCR consistently reads as another.

    Only within one text: a decoding error belongs to a file's fonts, and the
    statistics of two files would blur it.  Worst first.
    """
    seen: Counter = Counter()
    swaps: dict[str, Counter] = {}
    on_pages: dict[tuple[str, str], int] = {}
    for page in pages:
        chars = page.get("chars") or {}
        seen.update(chars.get("seen") or {})
        for stored, reads in (chars.get("swapped") or {}).items():
            swaps.setdefault(stored, Counter()).update(reads)
            for read, n in reads.items():
                if n:
                    on_pages[(stored, read)] = on_pages.get((stored, read), 0) + 1
    out = []
    for stored, reads in swaps.items():
        read, times = reads.most_common(1)[0]
        total = seen[stored]
        if (total >= CHAR_EVIDENCE and times / total > CHAR_DISAGREEMENT
                and on_pages[(stored, read)] >= CHAR_MIN_PAGES):
            out.append(Confusion(stored, read, times, total, on_pages[(stored, read)]))
    return sorted(out, key=lambda c: -c.times)
