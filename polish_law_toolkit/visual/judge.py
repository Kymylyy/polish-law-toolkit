"""Which reader is wrong about a letter: the OCR as the judge of the encoding (K15.1, K18.1).

Three readers look at one page: the importer (pdfplumber, whose output is the
stored text), PDFium and the OCR.  When the importer wrote `∏` where the page
prints `ł`, the stored text is wrong, and `independent_reading` says so when
PDFium reads the `ł`.  It cannot when PDFium decodes the same font the same
wrong way, or when there is no PDFium reading to ask - and then the only reader
left that does not depend on the font's character map is the OCR, which reads
the picture.  `chars.confusions` adds up what the OCR keeps reading in place of
a stored character; this module says how much that is worth.

The rule is the "two of three readers" one (K18.1): the OCR against the
importer is a tie, and a tie is broken only by a second reader agreeing -
`potwierdzone`.  The OCR alone stays a hint (`wskazowka`).  Neither ever
changes the stored text: a verdict here is a finding for a person, who is
still the only one who settles it.

Pure, like `chars` and `vote`: it works over what they produce and the
`encoding_error` differences PDFium's check stored, and is applied when the
page is read, never stored (those differences are rewritten by each
verification).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

from .chars import Confusion

#: How `independent._encoding_errors` words the character it found:
#: "zapisano „∏” zamiast „ł”: 31 słów, s. 3–5, np. „dzia∏alnoÊci”".  The pair is
#: read back from that sentence because a difference carries nothing else; the
#: test that pins the wording pins this too.
_PAIR = re.compile(r"zapisano „(.)” zamiast „(.)”")

CONFIRMED, HINT = "potwierdzone", "wskazowka"


@dataclass(frozen=True, slots=True)
class Verdict:
    """One wrongly decoded character, and how many readers say so."""

    confusion: Confusion
    level: str                 # `potwierdzone` or `wskazowka`
    #: What each reader read where the importer wrote `confusion.stored`:
    #: `{"importer": "∏", "pdfium": "ł" or None, "ocr": "ł"}`.  `None` for PDFium
    #: means it did not say - no reading, or it reads what the importer does.
    readers: dict

    @property
    def confirmed(self) -> bool:
        return self.level == CONFIRMED


def pdfium_pairs(diffs: Iterable[Mapping]) -> set[tuple[str, str]]:
    """`(stored, read)` for every `encoding_error` PDFium's check found, lower-cased.

    The OCR statistics fold case (`align` compares lower-cased words), so the
    pairs are folded the same way or `Û`/`ó` would never meet `û`/`ó`.
    """
    out: set[tuple[str, str]] = set()
    for diff in diffs:
        if diff["kind"] != "encoding_error":
            continue
        found = _PAIR.search(diff["stored_text"] or "")
        if found:
            out.add((found.group(1).lower(), found.group(2).lower()))
    return out


def judge(confusions: Sequence[Confusion], diffs: Iterable[Mapping]) -> list[Verdict]:
    """The OCR's character confusions, each with the level its evidence earns.

    A confusion PDFium's check also found - the same stored character and the
    same letter in its place - has two readers against the importer:
    `potwierdzone`.  Any other has only the OCR against the importer, and PDFium
    either has no reading or shares the importer's, so it stays `wskazowka`
    whatever the count: the number of times the OCR said it measures how
    systematic the pattern is, not how many readers agree.
    """
    agreed = pdfium_pairs(diffs)
    out = []
    for c in confusions:
        both = (c.stored.lower(), c.seen.lower()) in agreed
        out.append(Verdict(c, CONFIRMED if both else HINT,
                           {"importer": c.stored, "pdfium": c.seen if both else None,
                            "ocr": c.seen}))
    return out
