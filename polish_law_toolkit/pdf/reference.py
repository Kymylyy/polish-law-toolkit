"""Putting a scan's words right from the same act's current text.

A statute is mostly never changed: most of the Kodeks postępowania cywilnego of
1964 is, word for word, in the HTML the service serves today.  Where the scan
and today's text share the words on either side of a word, they should share
the word, and where they do not, the scan read it wrong - unless the passage
was changed, in which case the neighbours differ too and nothing is touched.

The index is every pair of neighbouring words (the word before and the word
after) with the words that stood between them.  A scanned word is replaced
only when all of this holds, which is what keeps a changed passage from being
"corrected" back to the wording it lost:

* both neighbours were read and are themselves in the reference;
* the pair has exactly one word between them in the reference text;
* the scanned word is not that word but within a third of its length (two
  edits for a word under seven letters, three above) of it;
* the word is not half of a hyphenated one;
* the scanned word is not itself a word of the reference: a real word that
  differs (`państwowe` for `państwowej`) is the old wording or an old
  inflection, not a misreading.

Nothing here changes a word that agrees with the reference, so a passage the
act's later text has rewritten is left exactly as the scan reads it.
"""

from __future__ import annotations

import collections
import html
import re
from collections.abc import Callable

from .rescan import Word, _CORE, _edits, _HYPHENATED, _lines_in_order, _mark_hyphenated

_TAGS = re.compile(r"<[^>]+>")
_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)

#: Edits a replacement may span, by the length of the word it replaces.
def _allowed(length: int) -> int:
    return 2 if length < 7 else 3


def reference_words(source: str | bytes) -> list[str]:
    """The lowercase words of an HTML text, in order (digits and punctuation dropped)."""
    if isinstance(source, bytes):
        source = source.decode("utf-8", "replace")
    text = html.unescape(re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", source, flags=re.S | re.I))
    return [w.lower() for w in _WORD.findall(_TAGS.sub(" ", text))]


def build_index(words: list[str]) -> dict[tuple[str, str], collections.Counter]:
    index: dict[tuple[str, str], collections.Counter] = {}
    for before, middle, after in zip(words, words[1:], words[2:]):
        index.setdefault((before, after), collections.Counter())[middle] += 1
    return index


def correct_from_reference(pages: dict[int, list[Word]],
                           reference: Callable[[], str | bytes | None]) -> list[str]:
    """Replace scanned words that the act's current text pins down; say which.

    `reference` is asked for the text only when there is a word to check, and
    may return `None` (no HTML for this act, no network): then nothing happens.
    """
    source = reference()
    if not source:
        return []
    index = build_index(reference_words(source))
    words_of_reference = reference_words(source)
    known = set(words_of_reference)
    changes: list[str] = []
    _mark_hyphenated(pages)
    for number, words in sorted(pages.items()):
        stream: list[tuple[Word, str]] = []          # (word, lowercase core) in reading order
        for line in _lines_in_order(words):
            for at, word in enumerate(line):
                core = _CORE.match(word.text)
                halved = (at == 0 and _HYPHENATED.get(id(line[0]), False)) \
                    or (at == len(line) - 1 and word.text.endswith("-"))
                stream.append((word, core.group(2).lower() if core and not halved else ""))
        for at in range(1, len(stream) - 1):
            word, here = stream[at]
            before, after = stream[at - 1][1], stream[at + 1][1]
            if not here or not before or not after or len(here) < 3 or here in known:
                continue          # a word the text itself uses is a real word, and may be the old wording
            if before not in known or after not in known:
                continue
            candidates = index.get((before, after))
            if not candidates or len(candidates) != 1:
                continue
            (wanted,) = candidates
            if wanted == here or _edits(here, wanted) > _allowed(len(wanted)):
                continue
            core = _CORE.match(word.text)
            fixed = wanted[:1].upper() + wanted[1:] if core.group(2)[:1].isupper() else wanted
            replaced = Word(core.group(1) + fixed + core.group(3), word.x0, word.top, word.x1,
                            word.bottom, word.confidence, word.line)
            words[words.index(word)] = replaced
            stream[at] = (replaced, wanted)
            changes.append(f"s. {number}: {core.group(2)} -> {fixed} (wg tekstu bieżącego)")
    return changes
