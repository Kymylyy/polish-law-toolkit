"""Re-reading a scan whose own text layer cannot be trusted.

The oldest Dziennik Ustaw files are page images with a text layer that Adobe
Acrobat 9 "Paper Capture" wrote in 2011: "Kodeb post()powanla t:ywUnego",
"w y wytocz y ć", one word in three broken.  Everything built on that layer - the
text of KPC from 1964, the provisions of the statutes changing it until the
nineties - inherits the breakage, and a base text with one word in three broken
matches nothing that is later set against it.  Tesseract
with the Polish model, run over the same page at 300 dpi, reads the same page
with about one word in ten off a dictionary of the act, so the layer is
replaced, not mended.

The replacement is not a PDF.  `rescan_pages` returns what `extract_document`
takes from pdfplumber - one dict per character, with a box - so everything
downstream (columns, margins, footnotes, classification) runs unchanged on
Tesseract's lines.  Boxes are synthesised from the word boxes: a character
gets an equal share of its word, and every character of a line the same
height, as the glyph-less font of Tesseract's own PDF output does, because the
size of a glyph is how the layout stage tells a superscript from body text and
a word box's height (a "na" is half the height of a "Dzień") would read as one
everywhere.

Three things in the output are not the page's: scan ornaments that come back
as stray quotation marks and bullets at the edge of a line (an unbalanced
quote makes the tree builder think the rest of the act is a citation), the
section sign read as a dollar (the Dziennik's typeface draws it with a hook
Tesseract takes for an S-bar), and words it itself is unsure of that are only
ink.  `clean_words` deals with each, and nothing else: whatever else Tesseract
gets wrong stays visible in the comparison with the page.
"""

from __future__ import annotations

import collections
import csv
import hashlib
import io
import json
import os
import re
import statistics
import subprocess
from dataclasses import dataclass
from pathlib import Path

from ..visual import ocr

#: The OCR renders at this resolution.  150 dpi, which the visual check uses,
#: reads the 1960s type at ten times the errors; 300 is the knee of the curve
#: and a 67-page act is about 1 GB of grey pixels only one page at a time.
DPI = 300

#: Pages sampled to judge the text layer.  Evenly spaced, so a front page of
#: clean typography does not vouch for a scan behind it.
SAMPLE_PAGES = 8

#: A layer is damaged when this share of its words is implausible: a letter
#: inside a word touching a bracket or a tilde, or a one-letter word that
#: Polish does not have.  Measured on the 67 pages of KPC (Dz.U. 1964 nr 43
#: poz. 296): the Acrobat layer 5.2 % + 1.3 % on average and never under
#: 0.5 %; Tesseract's own reading 0.1 %; four modern excerpts 0.3-0.6 %.  The
#: ustawa o podatku od spadków i darowizn (1983, 7 pages) sits at 1.1 % and
#: gains seven articles when read again, which is why the line is 0.8 % and
#: not 2 %; the median page decides, so a modern file with one bad page stays.
DAMAGE_THRESHOLD = 0.008

#: Bumped whenever the cleaning or the box synthesis changes what a page gives,
#: so cached readings are not inherited by a reader that would read otherwise.
RESCAN_VERSION = "1"

#: Tesseract confidence under which a word that is nothing but punctuation is
#: ink (a page edge, a fold, a halftone dot) and not text.
MIN_PUNCTUATION_CONFIDENCE = 70

_ONE_LETTER_WORDS = set("aiouwzAIOUWZ")
_BROKEN_WORD = re.compile(r"[^\W\d_][()~{}\[\]|\\<>^][^\W\d_]")
_STRAY_QUOTES = "\"'«»‹›„”“‘’`"
#: Marks the Dziennik's typeface never prints at the edge of a word; where
#: Tesseract finds one it is a speck, a guillemet it made of a hyphen, or the
#: straight quote it makes of a speck near a curly one.
_SPECKS = "\"'«»‹›‘’`"
_STRAY_MARKS = _STRAY_QUOTES + "•·.,;:"
_OPENING = "„"
_CLOSING = "”“"

#: Under this a word is a guess, and a quotation mark on it is taken for a speck.
LOW_CONFIDENCE = 50

#: How many lines either way a quotation mark's partner is looked for.
QUOTE_REACH = 3


# --------------------------------------------------------------------------- #
# is the layer any good
# --------------------------------------------------------------------------- #


def damage(text: str) -> float:
    """The share of the words in `text` that no Polish text contains.

    Needs no dictionary - a word list for one act is useless for the next - so
    it counts the two shapes a bad layer is full of: a bracket or a tilde
    between two letters, and a lone consonant ("w y wytocz y ć") that is not
    one of the prepositions Polish writes alone.
    """
    words = text.split()
    if not words:
        return 0.0
    broken = sum(1 for word in words if _BROKEN_WORD.search(word))
    lone = sum(1 for word in words
               if len(word) == 1 and word.isalpha() and word not in _ONE_LETTER_WORDS)
    return (broken + lone) / len(words)


def sample_pages(page_count: int) -> list[int]:
    """Page indices (from 0) to judge a layer by, evenly spread."""
    if page_count <= SAMPLE_PAGES:
        return list(range(page_count))
    step = page_count / SAMPLE_PAGES
    return sorted({int(i * step + step / 2) for i in range(SAMPLE_PAGES)})


def layer_is_damaged(page_texts: list[str]) -> bool:
    """Whether the sampled pages' text says the layer is a bad one.

    A page with no text at all is a scan with no layer, which is the worst
    case of the same thing; when *every* sampled page is empty the answer is
    yes.  Judged on the median page, so one table of single letters (an
    annex of symbols) does not condemn a good file.
    """
    if not page_texts or not any(t.strip() for t in page_texts):
        return True
    scores = [damage(t) for t in page_texts if t.strip()]
    return statistics.median(scores) > DAMAGE_THRESHOLD


# --------------------------------------------------------------------------- #
# what Tesseract read
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class Word:
    """One word with its box in pixels and the line Tesseract put it on."""

    text: str
    x0: int
    top: int
    x1: int
    bottom: int
    confidence: float
    line: tuple[int, int, int]


def read_words(png: bytes, single_thread: bool = False) -> list[Word]:
    """Every word Tesseract finds on one page image (PNG bytes), psm 3.

    `single_thread` pins Tesseract's OpenMP to one thread, for when several
    pages are read at once: four processes of four threads each are slower
    than four of one on four cores, and eat the machine.
    """
    env = ocr._environment()
    if single_thread:
        env["OMP_THREAD_LIMIT"] = "1"
    done = subprocess.run(
        [ocr._binary() or "tesseract", "stdin", "stdout", "-l", "pol", "--psm", "3",
         "-c", "preserve_interword_spaces=0", "tsv"],
        input=png, capture_output=True, timeout=ocr.TIMEOUT_S * 3, env=env)
    if done.returncode != 0:
        raise RuntimeError(done.stderr.decode("utf-8", "replace").strip()[:200]
                           or "tesseract failed")
    words: list[Word] = []
    reader = csv.DictReader(io.StringIO(done.stdout.decode("utf-8")),
                            delimiter="\t", quoting=csv.QUOTE_NONE)
    for row in reader:
        text = (row.get("text") or "").strip()
        if row.get("level") != "5" or not text:
            continue
        words.append(Word(
            text, int(row["left"]), int(row["top"]),
            int(row["left"]) + int(row["width"]), int(row["top"]) + int(row["height"]),
            float(row["conf"]),
            (int(row.get("block_num") or 0), int(row.get("par_num") or 0),
             int(row.get("line_num") or 0))))
    return words


def clean_words(words: list[Word]) -> list[Word]:
    """The words of a page with Tesseract's three habits taken out.

    * A word that is only punctuation and low-confidence is ink, not text.
    * A quotation mark or bullet that stands alone at either end of a line is
      a page edge or a fold, and is dropped; one inside a word, or on a word
      that is more than the mark, is kept.  A mark glued to the front of a
      line's first word (`"Art. 55.`) is cut off it.
    * A `$` before a digit, alone or glued to it, is the section sign.
    """
    inked = [w for w in words
             if any(ch.isalnum() for ch in w.text)
             or w.confidence >= MIN_PUNCTUATION_CONFIDENCE]

    lines: dict[tuple[int, int, int], list[Word]] = {}
    for word in inked:
        lines.setdefault(word.line, []).append(word)
    ordered = [sorted(members, key=lambda w: w.x0) for _, members in sorted(lines.items())]

    dropped: set[int] = set()
    cut: dict[int, str] = {}
    for position, members in enumerate(ordered):
        if len(members) > 1 and _only(members[0].text, _STRAY_MARKS):
            dropped.add(id(members[0]))
        if len(members) > 1 and _only(members[-1].text, _STRAY_MARKS):
            dropped.add(id(members[-1]))
        for word in members[1:-1]:
            if _only(word.text, _STRAY_QUOTES):
                dropped.add(id(word))
        # A quotation mark glued to a word is real only if its partner is
        # near: the old statutes do not quote across a page, and a margin
        # tick or a speck on the paper reads as a mark.
        for at, word in enumerate(members):
            text = word.text
            if len(text) < 2 or id(word) in dropped:
                continue
            others = sum(1 for w in members if w is not word and any(c in w.text for c in "„”“"))
            if word.confidence < LOW_CONFIDENCE and not others:
                text = text.strip(_STRAY_QUOTES) or text
            text = text.lstrip(_SPECKS) or text
            if text[-1] in "«»‹›" and len(text) > 1 and text[-2].isalpha():
                # the hyphen at the end of a wrapped word, which Tesseract takes for a guillemet
                text = text[:-1] + "-"
            text = text.rstrip(_SPECKS) or text
            if text[0] in _STRAY_QUOTES and len(text) > 1:
                after = " ".join(w.text for w in members[at:])[1:] + " " + " ".join(
                    w.text for m in ordered[position + 1:position + QUOTE_REACH] for w in m)
                if not any(ch in after for ch in _CLOSING):
                    text = text.lstrip(_STRAY_QUOTES) or text
            if len(text) > 1 and text[-1] in _STRAY_QUOTES:
                before = " ".join(w.text for m in ordered[max(0, position - QUOTE_REACH + 1):position]
                                  for w in m) + " " + " ".join(w.text for w in members[:at + 1])[:-1]
                if not any(ch in before for ch in _OPENING):
                    text = text.rstrip(_STRAY_QUOTES) or text
            if text != word.text:
                cut[id(word)] = text

    result: list[Word] = []
    kept = [w for w in inked if id(w) not in dropped]
    for position, word in enumerate(kept):
        text = cut.get(id(word), word.text)
        following = kept[position + 1].text if position + 1 < len(kept) else ""
        if text in {"Art", "Arł", "Ant"} and following[:1].isdigit() and _first_of_line(word, lines):
            text = "Art."          # the full stop of the abbreviation, lost to the speck it sits on
        elif text == "$" and following[:1].isdigit():
            text = "§"
        elif text[:1] == "$" and text[1:2].isdigit():
            text = "§" + text[1:]
        result.append(word if text == word.text else
                      Word(text, word.x0, word.top, word.x1, word.bottom,
                           word.confidence, word.line))
    return result


#: Words that occur at least this often among the confidently read words of the
#: file itself are the file's lexicon: an act repeats its own vocabulary ("postępowanie",
#: "wierzyciel") hundreds of times, so a word read right three times is a word.
LEXICON_MIN_COUNT = 3

#: A candidate must itself be this common, so a rare word is never the cure.
CANDIDATE_MIN_COUNT = 5

#: A word read with at least this confidence is not touched by `correct_words`.
CORRECTION_MAX_CONFIDENCE = 90

_ALPHABET = "aąbcćdeęfghijklłmnńoópqrsśtuvwxyzźż"
_CORE = re.compile(r"^(\W*)([^\W\d_]+)(\W*)$")


def build_lexicon(pages: dict[int, list[Word]]) -> collections.Counter:
    """The lowercase words (4+ letters) the file reads confidently and often.

    A word cut by the end of a line (`spra-` / `wy`) is a fragment, not a
    word, and the first word of a line after one is the other half; neither
    is counted, or the commonest fragments of the act would become its
    "vocabulary" and correct real words into them.
    """
    counts: collections.Counter = collections.Counter()
    for words in pages.values():
        for line in _lines_in_order(words):
            for at, word in enumerate(line):
                if at == 0 and line is not None and _after_hyphen(line, pages):
                    continue
                core = _CORE.match(word.text)
                if core and len(core.group(2)) >= 4 and word.confidence >= 80 \
                        and not (at == len(line) - 1 and word.text.endswith("-")):
                    counts[core.group(2).lower()] += 1
    lexicon = collections.Counter({w: c for w, c in counts.items() if c >= LEXICON_MIN_COUNT})
    lexicon.confident = set(counts)          # type: ignore[attr-defined]
    return lexicon


def _lines_in_order(words: list[Word]) -> list[list[Word]]:
    lines: dict[tuple[int, int, int], list[Word]] = {}
    for word in words:
        lines.setdefault(word.line, []).append(word)
    return [sorted(members, key=lambda w: w.x0) for _, members in sorted(lines.items())]


#: line id -> whether the line before ended in a hyphen; filled by `_mark_hyphenated`.
_HYPHENATED: dict[int, bool] = {}


def _mark_hyphenated(pages: dict[int, list[Word]]) -> None:
    _HYPHENATED.clear()
    for words in pages.values():
        previous = None
        for line in _lines_in_order(words):
            _HYPHENATED[id(line[0])] = bool(previous and previous[-1].text.endswith("-"))
            previous = line


def _after_hyphen(line: list[Word], pages) -> bool:
    return _HYPHENATED.get(id(line[0]), False)


def _neighbours(word: str, lexicon) -> list[str]:
    """Lexicon words one slip away from `word` - a substituted or transposed
    letter, or one dropped or added *inside* the word.  A change at either end
    is an inflection (`dłużni` / `dłużnik`), which is a different word."""
    found = set()
    for i in range(1, len(word) - 1):
        for c in _ALPHABET:
            if c != word[i]:
                found.add(word[:i] + c + word[i + 1:])
        found.add(word[:i] + word[i + 1:])
        for c in _ALPHABET:
            found.add(word[:i] + c + word[i:])
        if word[i] != word[i + 1]:
            found.add(word[:i] + word[i + 1] + word[i] + word[i + 2:])
    return [w for w in found if w in lexicon and w != word]


def correct_words(pages: dict[int, list[Word]], lexicon) -> list[str]:
    """Put right a word that is one slip from exactly one word the file itself uses.

    Only a word that is not in the lexicon, has five or more letters, was read
    with doubt (confidence under 90) and does not touch a line break is
    considered; the candidate must be the only one, or at least three times as
    common as the next.  Measured on KPC (1964) against the act's current text,
    that fixes 3 in 4 of the words it touches and leaves the other
    errors for a person.  Returns what was changed, one line each.
    """
    changes: list[str] = []
    _mark_hyphenated(pages)
    for number, words in sorted(pages.items()):
        for line in _lines_in_order(words):
            first_after_hyphen = _HYPHENATED.get(id(line[0]), False)
            for at, word in enumerate(line):
                core = _CORE.match(word.text)
                if not core or word.confidence >= CORRECTION_MAX_CONFIDENCE:
                    continue
                if (at == 0 and first_after_hyphen) or (at == len(line) - 1 and word.text.endswith("-")):
                    continue
                original = core.group(2)
                lowered = original.lower()
                if len(lowered) < 5 or lowered in lexicon \
                        or lowered in getattr(lexicon, "confident", ()):
                    continue                  # a word read surely even once is left alone
                options = sorted(_neighbours(lowered, lexicon), key=lambda w: -lexicon[w])
                if not options or lexicon[options[0]] < CANDIDATE_MIN_COUNT \
                        or (len(options) > 1 and lexicon[options[0]] < 3 * lexicon[options[1]]):
                    continue
                fixed = options[0]
                if original[:1].isupper():
                    fixed = fixed[:1].upper() + fixed[1:]
                index = words.index(word)
                words[index] = Word(core.group(1) + fixed + core.group(3), word.x0, word.top,
                                    word.x1, word.bottom, word.confidence, word.line)
                changes.append(f"s. {number}: {original} -> {fixed}")
    return changes


def repair_article_numbers(pages: dict[int, list[Word]]) -> list[str]:
    """Put right an article number Tesseract misread, where the neighbours say what it was.

    Articles run in order, so a number that is neither its predecessor's
    successor nor close to its own successor's predecessor, between two
    articles that agree on what comes between them (`1006`, `1807`, `1008`),
    is a misread digit: `0` taken for `8` or `6`, a full stop for a `1`.
    Changed only when the two neighbours agree and the read number is at most
    two digits off what they imply; a numbering that jumps (a lettered
    article, `125¹` read as `1251`) is left alone.  Returns what was changed,
    one line each, which `rescan_pages` keeps beside the reading.
    """
    heads: list[tuple[int, int, int]] = []        # page, index in the page's list, number
    for number, words in sorted(pages.items()):
        for at in range(len(words) - 1):
            if words[at].text != "Art." or not _starts_line(words, at):
                continue
            digits = re.fullmatch(r"(\d{1,5})[.,]?", words[at + 1].text)
            if digits:
                heads.append((number, at + 1, int(digits.group(1))))
    changes: list[str] = []
    for i in range(1, len(heads) - 1):
        before, here, after = heads[i - 1][2], heads[i][2], heads[i + 1][2]
        expected = before + 1
        if here == expected or after - 1 != expected or here == after:
            continue
        if _edits(str(here), str(expected)) > 2:
            continue
        page, at, _ = heads[i]
        word = pages[page][at]
        pages[page][at] = Word(re.sub(r"\d+", str(expected), word.text, count=1),
                               word.x0, word.top, word.x1, word.bottom,
                               word.confidence, word.line)
        heads[i] = (page, at, expected)
        changes.append(f"s. {page}: Art. {here} -> Art. {expected}")
    return changes


def _starts_line(words: list[Word], at: int) -> bool:
    return all(w.x0 >= words[at].x0 for w in words if w.line == words[at].line)


def _edits(a: str, b: str) -> int:
    """Levenshtein distance; the strings are a handful of digits."""
    row = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        new = [i]
        for j, cb in enumerate(b, 1):
            new.append(min(row[j] + 1, new[j - 1] + 1, row[j - 1] + (ca != cb)))
        row = new
    return row[-1]


def _first_of_line(word: Word, lines: dict[tuple[int, int, int], list[Word]]) -> bool:
    return all(other.x0 >= word.x0 for other in lines.get(word.line, ()))


def _only(text: str, alphabet: str) -> bool:
    return bool(text) and all(ch in alphabet for ch in text)


# --------------------------------------------------------------------------- #
# from words to the characters the layout stage reads
# --------------------------------------------------------------------------- #


def align_margins(words: list[Word], page_width_px: int) -> list[Word]:
    """Move each column of a page to the margin the whole act is set to.

    A scan's page is wherever the paper lay: the same flush-left column starts
    at 18 pt on one page of KPC and at 78 on the next, and the layout stage
    reads the *indentation* of a line - an article opens a few points in from
    the column's edge - against a ladder measured over the whole file.  Across
    pages the ladder blurs into seven rungs and half the articles are taken for
    running text.  Here the left edge of each of a page's columns (its commonest
    line start, found by histogram, so the indented first lines of articles
    do not drag it) is moved to a fixed place, and the column's indentation is
    left exactly as printed.  Skew within a page is not corrected.
    """
    starts: dict[tuple[int, int, int], int] = {}
    for word in words:
        starts[word.line] = min(word.x0, starts.get(word.line, word.x0))
    if len(starts) < 8:
        return words
    bin_px = max(6, page_width_px // 100)
    histogram: dict[int, int] = {}
    for x in starts.values():
        histogram[x // bin_px] = histogram.get(x // bin_px, 0) + 1
    first = max(histogram, key=lambda b: (histogram[b], -b))
    apart = [b for b in histogram if abs(b - first) * bin_px >= page_width_px * 0.25]
    second = max(apart, key=lambda b: (histogram[b], -b), default=None)
    if second is not None and histogram[second] < histogram[first] * 0.25:
        second = None
    peaks = sorted(b for b in (first, second) if b is not None)
    targets = [page_width_px * 0.06, page_width_px * 0.55]
    if len(peaks) == 1:
        targets = targets[:1]

    shifts: dict[tuple[int, int, int], int] = {}
    for column, peak in enumerate(peaks):
        near = sorted(x for x in starts.values()
                      if peak * bin_px - bin_px <= x < peak * bin_px + 2 * bin_px)
        margin = near[len(near) // 2]
        for key, x in starts.items():
            owner = min(range(len(peaks)), key=lambda c: abs(x - peaks[c] * bin_px))
            if owner == column:
                shifts[key] = int(targets[column] - margin)
    return [Word(w.text, w.x0 + shifts.get(w.line, 0), w.top, w.x1 + shifts.get(w.line, 0),
                 w.bottom, w.confidence, w.line) for w in words]


def characters(words: list[Word], page_height: float, scale: float,
               first_index: int = 0) -> list[dict]:
    """pdfplumber-shaped characters for one page's words.

    `scale` is points per pixel.  Words of a line share one vertical extent,
    the median of theirs, and the page one font size, the median line height,
    so a line is a row of equal glyphs and the layout stage's size-based
    judgements see a page typeset in one size - which a 1960s Dziennik is.
    """
    lines: dict[tuple[int, int, int], list[Word]] = {}
    for word in words:
        lines.setdefault(word.line, []).append(word)
    extents = {}
    for key, members in lines.items():
        tall = [w for w in members if len(w.text) >= 4] or members
        extents[key] = (statistics.median(w.top for w in tall),
                        statistics.median(w.bottom for w in tall))
    if not extents:
        return []
    height = statistics.median(b - t for t, b in extents.values()) * scale
    size = round(max(height * 0.8, 4.0), 1)

    out: list[dict] = []
    index = first_index
    for key, members in sorted(lines.items(), key=lambda kv: extents[kv[0]][0]):
        top_px, bottom_px = extents[key]
        middle = (top_px + bottom_px) / 2 * scale
        top, bottom = middle - height / 2, middle + height / 2
        previous_end = None
        for word in sorted(members, key=lambda w: w.x0):
            x0, x1 = word.x0 * scale, word.x1 * scale
            if previous_end is not None and x0 > previous_end:
                out.append(_char(" ", previous_end, x0, top, bottom, size, index))
                index += 1
            step = (x1 - x0) / len(word.text)
            for n, ch in enumerate(word.text):
                out.append(_char(ch, x0 + n * step, x0 + (n + 1) * step,
                                 top, bottom, size, index))
                index += 1
            previous_end = x1
    return out


def _char(text: str, x0: float, x1: float, top: float, bottom: float,
          size: float, index: int) -> dict:
    return {"text": text, "x0": x0, "x1": x1, "top": top, "bottom": bottom,
            "doctop": top, "size": size, "fontname": "Tesseract", "idx": index}


# --------------------------------------------------------------------------- #
# the whole file
# --------------------------------------------------------------------------- #


def enabled() -> bool:
    """Whether a damaged layer may be re-read; `POLISH_LAW_TOOLKIT_PONOWNY_ODCZYT_SKANOW=nie` says no."""
    return os.environ.get("POLISH_LAW_TOOLKIT_PONOWNY_ODCZYT_SKANOW", "auto").strip().lower() \
        not in {"nie", "0", "false", "no", "off"}


def corrections_enabled() -> bool:
    """`POLISH_LAW_TOOLKIT_OCR_POPRAWKI_SLOWNIKOWE=nie` leaves the words as Tesseract read them."""
    return os.environ.get("POLISH_LAW_TOOLKIT_OCR_POPRAWKI_SLOWNIKOWE", "tak").strip().lower() \
        not in {"nie", "0", "false", "no", "off"}


def can_run() -> bool:
    return enabled() and ocr.available()


def _cache_root() -> Path:
    from ..config import _default_root
    return _default_root() / "ocr-skany"


def _cache_file(pdf_bytes: bytes) -> Path:
    digest = hashlib.sha256(pdf_bytes).hexdigest()
    key = hashlib.sha256(f"{RESCAN_VERSION}/{DPI}/{ocr.engine()}".encode()).hexdigest()[:10]
    return _cache_root() / f"{digest}-{key}.json"


def workers() -> int:
    """Pages read at once; one Tesseract each, on one thread each.

    Two by default: a Tesseract page is some 300 MB and the machine this runs
    on most often has little memory to spare.  A many-core one raises it with
    `POLISH_LAW_TOOLKIT_OCR_ROWNOLEGLE`; the reading is 4x faster on four.
    """
    try:
        return max(1, int(os.environ.get("POLISH_LAW_TOOLKIT_OCR_ROWNOLEGLE", "2")))
    except ValueError:
        return 2


def rescan_pages(pdf_bytes: bytes, pages: list[int] | None = None,
                 reference=None) -> dict[int, list[dict]]:
    """Tesseract's reading of the file as characters, by 1-based page number.

    Kept on disk beside the downloaded files, by the file's hash and the
    engine's: a 67-page act is minutes of work, and a second import, a
    `reparse` or the test of a new rule must not pay it again.  `pages`
    narrows what is read (and cached) to those pages.  `reference` is a
    function returning the act's current HTML, or `None` (see `reference.py`);
    it is only called once the words are in hand.  What the cache keeps is
    Tesseract's raw words; the cleaning and the numbering repair run on every
    call, so a better rule needs no new reading.
    """
    import pypdfium2
    from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED

    path = _cache_file(pdf_bytes)
    held: dict[str, list] = {}
    if path.is_file():
        try:
            held = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            held = {}

    document = pypdfium2.PdfDocument(pdf_bytes)
    try:
        wanted = pages or list(range(1, len(document) + 1))
        count = workers()
        changed = False
        pending: dict = {}

        def collect(done) -> None:
            for future in done:
                number = pending.pop(future)
                held[str(number)] = [[w.text, w.x0, w.top, w.x1, w.bottom, w.confidence, *w.line]
                                     for w in future.result()]
                if len(pending) == 0 or len(held) % 20 == 0:
                    _save(path, held)

        with ThreadPoolExecutor(max_workers=count) as pool:
            for number in wanted:
                key = str(number)
                if key in held and f"{key}:size" in held:
                    continue
                page = document[number - 1]
                image = page.render(scale=DPI / 72, grayscale=True).to_pil()
                held[f"{key}:size"] = [image.size[0], page.get_width(), page.get_height()]
                buffer = io.BytesIO()
                image.save(buffer, format="PNG")
                del image
                pending[pool.submit(read_words, buffer.getvalue(), count > 1)] = number
                changed = True
                while len(pending) >= count * 2:
                    done, _ = wait(pending, return_when=FIRST_COMPLETED)
                    collect(done)
            while pending:
                done, _ = wait(pending, return_when=FIRST_COMPLETED)
                collect(done)
    finally:
        document.close()
    if changed:
        _save(path, held)

    cleaned = {number: clean_words([Word(r[0], r[1], r[2], r[3], r[4], r[5], (r[6], r[7], r[8]))
                                    for r in held[str(number)]])
               for number in wanted}
    repairs = repair_article_numbers(cleaned)
    if corrections_enabled():
        repairs += correct_words(cleaned, build_lexicon(cleaned))
        if reference is not None:
            from .reference import correct_from_reference
            repairs += correct_from_reference(cleaned, reference)
    if repairs and held.get("repairs") != repairs:
        held["repairs"] = repairs
        _save(path, held)
    out: dict[int, list[dict]] = {}
    index = 0
    for number in wanted:
        width_px, width_pt, height_pt = held[f"{number}:size"]
        chars = characters(align_margins(cleaned[number], width_px), height_pt,
                           width_pt / width_px, first_index=index)
        index += len(chars)
        out[number] = chars
    return out


def _save(path: Path, held: dict) -> None:
    """Written whole and swapped in, and every ten pages on the way: a reading
    interrupted at page 60 of 67 is not read again from page 1."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(held, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
