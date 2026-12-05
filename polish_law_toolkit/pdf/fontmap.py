"""Letters a font of the Kancelaria sets under the wrong code (K15.2, D-10).

The older Dziennik Ustaw files were typeset in a Mac-encoded Polish font whose
text layer carries the *Mac Roman* position of every letter with a diacritic:
"włoską część" reads "w∏oskà cz´Êç".  Every reader of the file gets the same
text - PDFium included - so there is no second source to correct it from, and
the page is right only to the eye.

The map below was derived from two such files (VAT 2004 `O` and DU/2009/11 `O`)
by trying each stray character against the words of the clean texts in the
library and keeping the letter that made the most of them real words (323 of 906
for "∏" → "ł", and so on), then read against the print: "cz´Êç" = "część",
"paêdziernika", "TREÂå", "DZIA¸", "SI¢".  Only characters that gave one answer in
both files are in it.  **"Ñ" is left out on purpose**: the 2004 file prints
"ROZPORZÑDZENIE" and "STAWKÑ" with the same glyph, one standing for "Ą" and the
other for "Ę", so no map can decide it.

It is applied to a file only when the file looks like this - the stray letters
are many and the real "ł" is almost absent - never on the strength of one
character, because "à" or "´" are real characters in other documents.
"""

from __future__ import annotations

from typing import Iterable

#: stray character -> the Polish letter the font meant.
MAC_POLISH = {
    "∏": "ł", "à": "ą", "´": "ę", "˝": "ż", "Ê": "ś", "ç": "ć", "ƒ": "ń", "ê": "ź",
    "¸": "Ł", "Â": "Ś", "˚": "Ż", "¢": "Ę",
}

#: The characters that, in quantity and with almost no "ł" beside them, mark the font.
_SIGNATURE = ("∏", "à", "´")
_MIN_EACH = 30


def looks_mis_encoded(texts: Iterable[str]) -> bool:
    """Whether this document's text is set in the font that needs the map."""
    counts = {ch: 0 for ch in _SIGNATURE}
    real = 0
    for text in texts:
        for ch in _SIGNATURE:
            counts[ch] += text.count(ch)
        real += text.count("ł")
    return all(n >= _MIN_EACH for n in counts.values()) and real * 5 < counts["∏"]


def repair(text: str) -> str:
    """`text` with each stray character put right."""
    return text.translate(_TABLE)


_TABLE = str.maketrans(MAC_POLISH)

#: How the repair is said on the card (K15.2): what was replaced and why.
REASON = ("czcionka tego pliku zapisuje polskie litery pod kodami innych znaków "
          "(„ł” jako „∏”, „ą” jako „à”, „ę” jako „´” i tak dalej), więc litery podmieniono "
          "według mapy tej czcionki; sprawdź w PDF-ie, czy wyraz czyta się poprawnie")


def changed(before: str, after: str) -> list[str]:
    """The distinct stray characters a line carried, for the card's sentence."""
    return sorted({ch for ch in before if ch in MAC_POLISH and ch in before and before != after})
