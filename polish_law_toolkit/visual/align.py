"""Setting OCR against the lines the import stored, line by line.

`compare.compare_page` sets a page's OCR words against *a bag of the page's
words*, which is right for asking "does the page hold words the text lacks" and
blind to everything finer: a "nie" dropped from one line is still in the bag
because another line has one.  The stored text has more to give than a bag -
every line has a place on the page, a role and a unit - so here each OCR word
is first given to the stored line it sits on, and then each line is compared on
its own.

Pure functions over words and lines, like `compare`: nothing here renders a
page or reads a database, so every rule can be tested with a handful of
made-up words standing where the lines are.

The findings come in kinds (what was seen) and levels (how much to believe it).
A level is a statement about the *evidence*, never about the act: Tesseract
misreads, so a single weak word is a hint (`wskazowka`) and the same word read
with high confidence, on a line the rest of which matched, is strong
(`mocne`).  A disagreement on a line or unit a person has corrected is
`poprawione` - already decided - and what a person chose to skip is
`informacja`.
"""

from __future__ import annotations

import difflib
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable, Mapping, Sequence

from . import (ALIGN_MARGIN_X_PT, ALIGN_MARGIN_Y_PT, EDGE_BAND, LEVELS,
               LINE_READ_MIN, MAX_FINDINGS_PER_PAGE, NO_INK_SHARE,
               OCR_MIN_CONFIDENCE, OCR_STRONG_CONFIDENCE, OCR_WORD_SIMILARITY,
               PAGE_ALIGN_MIN_WORDS, PAGE_ALIGNED_MIN, UNCOVERED_MIN_WORDS,
               UNRECORDED_PAGE_MIN_WORDS)
from .compare import (_NUMBER, _digits, is_footnote_call, stored_numbers,
                      word_keys)
from .stored import StoredLine, StoredUnit

Box = tuple[float, float, float, float]


@dataclass(slots=True)
class PWord:
    """An OCR word with its box in points, top-down - the page's own units."""

    text: str
    confidence: float
    x0: float
    top: float
    x1: float
    bottom: float
    #: Tesseract's `(block, paragraph, line)`: which words it read off one line.
    line: tuple[int, int, int] = (0, 0, 0)
    #: Inside a formula or a drawn shape: not compared (see `run._ocr_page`).
    ignore: bool = False

    @property
    def centre(self) -> tuple[float, float]:
        return (self.x0 + self.x1) / 2, (self.top + self.bottom) / 2

    @property
    def usable(self) -> bool:
        return not self.ignore and self.confidence >= OCR_MIN_CONFIDENCE


#: A line of a column's text that sits this far *above* the one before it
#: starts a new column: lines of one column only ever go down the page.
COLUMN_BREAK_PT = 40.0


def undo_column_shift(boxes: Sequence[Box | None], shift: float) -> list[Box | None] | None:
    """Put a two-column page's right column back where the page has it.

    The reader moves every line of the right column left by `shift` so that
    indentation means the same on both halves (`pdf.extract._order_columns`),
    and the box stored from the line moves with it: left as it is, half the
    lines of such a page claim to sit over the other half and none of the right
    column's words has a line to be on.  The lines are in reading order - the
    left column, then the right - so the right column is what follows the one
    place the lines jump back up the page.

    `None` where that cannot be told: no single jump, or a line with no box.
    The caller then does not judge the page by its geometry at all.
    """
    if not shift:
        return list(boxes)
    if any(b is None for b in boxes):
        return None
    breaks = [i for i in range(1, len(boxes))
              if boxes[i][1] < boxes[i - 1][1] - COLUMN_BREAK_PT]
    if len(breaks) != 1:
        return None
    return list(boxes[:breaks[0]]) + [
        (b[0] + shift, b[1], b[2] + shift, b[3]) for b in boxes[breaks[0]:]]


def assign(words: Sequence[PWord], boxes: Sequence[Box | None]) -> list[int | None]:
    """For each word, the index of the stored line it sits on, or `None`.

    By the word's *centre* inside the line's box with a small margin, not by
    the boxes overlapping: a word whose box grazes the line above is still on
    its own line.  Where two boxes claim a centre - a tight leading, a
    superscript - the nearer line centre wins, then the larger overlap.  Two
    columns need no handling of their own: their boxes do not share a centre.
    """
    out: list[int | None] = []
    for word in words:
        cx, cy = word.centre
        best, best_key = None, None
        for i, box in enumerate(boxes):
            if box is None:
                continue
            x0, top, x1, bottom = box
            if not (x0 - ALIGN_MARGIN_X_PT <= cx <= x1 + ALIGN_MARGIN_X_PT
                    and top - ALIGN_MARGIN_Y_PT <= cy <= bottom + ALIGN_MARGIN_Y_PT):
                continue
            overlap = (max(0.0, min(word.x1, x1) - max(word.x0, x0))
                       * max(0.0, min(word.bottom, bottom) - max(word.top, top)))
            key = (abs(cy - (top + bottom) / 2), -overlap)
            if best_key is None or key < best_key:
                best, best_key = i, key
        out.append(best)
    return out


@dataclass(slots=True)
class LineResult:
    """What one stored line and the OCR words on it came to."""

    index: int
    line: StoredLine
    box: Box | None
    words: list[PWord] = field(default_factory=list)
    stored_total: int = 0
    matched: int = 0
    #: Stored words OCR did not account for - what a neighbour's stray word may be.
    unmatched_stored: list[str] = field(default_factory=list)
    #: OCR words (as letter keys) with no stored counterpart.
    extra: list[tuple[str, PWord]] = field(default_factory=list)
    #: `(stored, seen)` for every word OCR read as the same word: equal, or a
    #: near miss.  What the character statistics are made of.
    pairs: list[tuple[str, str]] = field(default_factory=list)

    @property
    def ratio(self) -> float:
        """Share of the stored words OCR found; a line with none is read in full."""
        return self.matched / self.stored_total if self.stored_total else 1.0


def compare_line(line: StoredLine, words: Sequence[PWord], index: int = 0,
                 box: Box | None = None) -> LineResult:
    """One stored line against the usable OCR words that sit on it.

    Sequence-aware on purpose, unlike the bag the page-wide comparison uses: on
    one line the order of the words is the order of the text, and a diff of the
    two sequences says which words are the same word, which were read as a near
    miss and which have no counterpart.  `difflib` pairs a near miss (>= 0.8)
    so that Tesseract's habitual misreadings are not reported as findings.
    """
    usable = sorted((w for w in words if w.usable), key=lambda w: w.x0)
    stored = word_keys(line.text)
    seen: list[tuple[str, PWord]] = [(k, w) for w in usable for k in word_keys(w.text)]
    result = LineResult(index, line, box, usable, stored_total=len(stored))
    matcher = difflib.SequenceMatcher(None, stored, [k for k, _ in seen], autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            result.matched += i2 - i1
            result.pairs += [(stored[i1 + n], stored[i1 + n]) for n in range(i2 - i1)]
            continue
        free = list(range(i1, i2))
        for j in range(j1, j2):
            key, word = seen[j]
            close = difflib.get_close_matches(
                key, [stored[i] for i in free], n=1, cutoff=OCR_WORD_SIMILARITY)
            if close:
                i = next(i for i in free if stored[i] == close[0])
                free.remove(i)
                result.matched += 1
                result.pairs.append((stored[i], key))
            else:
                result.extra.append((key, word))
        result.unmatched_stored += [stored[i] for i in free]
    return result


# ------------------------------------------------------------------- findings

def _clip(text: str, limit: int = 200) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _box(box: Box | None) -> list[float] | None:
    return [round(v, 1) for v in box] if box else None


def _union(words: Sequence[PWord]) -> Box:
    return (min(w.x0 for w in words), min(w.top for w in words),
            max(w.x1 for w in words), max(w.bottom for w in words))


def _meets(a: Box, b: Box) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _finding(kind: str, level: str, result: LineResult | None, *, ocr: str = "",
             words: Sequence[str] = (), confidence: float | None = None,
             box: Box | None = None, stored: str | None = None,
             why: str | None = None) -> dict:
    line = result.line if result else None
    # A decision a person has already made is never a defect, whatever the
    # evidence: the page and the stored text are meant to differ there.
    if line is not None and line.corrected and level in ("mocne", "wskazowka"):
        level = "poprawione"
    found = {
        "kind": kind, "level": level,
        "ordinal": line.ordinal if line else None,
        "unit_id": line.unit_id if line else None,
        "box": _box(box if box is not None else (result.box if result else None)),
        "ocr": _clip(ocr), "stored": _clip(stored if stored is not None
                                           else (line.text if line else "")),
        "words": list(words),
        "confidence": None if confidence is None else round(confidence),
    }
    if why:
        found["why"] = why
    return found


#: Why the program counts an OCR word as the reader's own misreading rather than
#: as a difference in the text (K18.1, K18.2).  Written on the finding as a code
#: and said in words by `check.OCR_WHY`; the explanation rests on the OCR alone,
#: so a person can look at every one of them on the "Wyjaśnione" tab.
OCR_DIGIT_AS_LETTER = "cyfra_jako_litera"
OCR_RUN_TOGETHER = "slowa_razem"


def _explained(result: "LineResult", word: PWord, key: str, why: str) -> dict:
    return _finding("ocr_misread", "wyjasnione", result, ocr=word.text, words=[key],
                    confidence=word.confidence,
                    box=(word.x0, word.top, word.x1, word.bottom), why=why)


def _strength(confidence: float) -> str:
    return "mocne" if confidence >= OCR_STRONG_CONFIDENCE else "wskazowka"


@dataclass(slots=True)
class PageJudgement:
    findings: list[dict] = field(default_factory=list)
    #: Per-page counts for the character statistics (`chars`).
    chars: dict = field(default_factory=dict)
    #: `wiersze` (compared line by line) or `strona` (the page could not be
    #: placed on the stored lines and was compared as a whole).
    method: str = "wiersze"
    aligned_share: float = 1.0


def judge_page(
    words: Sequence[PWord], lines: Sequence[StoredLine], page_height: float, *,
    boxes: Sequence[Box | None] | None = None,
    units: Mapping[int, StoredUnit] | None = None, blobs: Sequence[Box] = (), graphic_boxes: Sequence[Box] = (),
    ink_share: Callable[[Box], float] | None = None,
) -> PageJudgement:
    """Everything the page's OCR has to say about the lines stored for it.

    `boxes` are the lines' boxes where the page has them, top-down in points,
    with a two-column page's right column already put back
    (`undo_column_shift`); by default they are read off the lines.  `blobs`
    are the boxes of ink no stored line accounts for, `graphic_boxes`
    the drawn shapes, and `ink_share(box)` the share of dark pixels inside one
    box - the last is what tells a stored line OCR could not read from a stored
    line the page does not show.  Without `ink_share` the second is never
    claimed.
    """
    if boxes is None:
        boxes = [ln.box(page_height) for ln in lines]
    owner = assign(words, boxes)
    usable = [w for w in words if w.usable]
    if not lines:
        return PageJudgement(attach_blocks(_lost_page(usable), words))
    placed = sum(1 for w, o in zip(words, owner) if w.usable and o is not None)
    share = placed / len(usable) if usable else 1.0
    if len(usable) >= PAGE_ALIGN_MIN_WORDS and share < PAGE_ALIGNED_MIN:
        # A rotated page, a crop box that moved: the words are not where the
        # lines say they are, and any finding made from that would be about the
        # geometry.  Said once, and the caller compares the page as a whole.
        return PageJudgement(
            [_finding("page_unaligned", "wskazowka", None,
                      ocr=f"{placed} z {len(usable)} słów OCR leży na zapisanych wierszach",
                      stored="strona porównana jako całość")],
            method="strona", aligned_share=share)

    per_line: list[list[PWord]] = [[] for _ in lines]
    for word, index in zip(words, owner):
        if index is not None:
            per_line[index].append(word)
    results = [compare_line(ln, per_line[i], i, boxes[i]) for i, ln in enumerate(lines)]

    findings: list[dict] = []
    findings += _missing_words(results)
    findings += _numbers(results)
    findings += _roles(results, page_height)
    findings += _uncovered(results, graphic_boxes, ink_share)
    findings += _outside(words, owner, blobs, graphic_boxes)
    counted: dict = {}
    if units is not None:
        from .markers import check_markers

        marked, unseen = check_markers(results, units)
        findings += marked
        if unseen:
            counted["markers_unseen"] = unseen

    rank = {level: i for i, level in enumerate(LEVELS)}
    findings.sort(key=lambda f: rank[f["level"]])
    if len(findings) > MAX_FINDINGS_PER_PAGE:
        cut = len(findings) - MAX_FINDINGS_PER_PAGE
        findings = findings[:MAX_FINDINGS_PER_PAGE]
        findings.append({"kind": "truncated", "level": "informacja", "ordinal": None,
                         "unit_id": None, "box": None, "ocr": "", "stored": "",
                         "words": [], "confidence": None, "obcieto": cut})
    attach_blocks(findings, words)
    return PageJudgement(findings, {**_character_counts(results), **counted},
                         "wiersze", share)


#: How much of an OCR block a finding keeps, in characters, centred on the
#: fragment: a block is a paragraph, and a definition list read as one
#: paragraph runs to pages.
OCR_BLOCK_CHARS = 800


def _key(text: str) -> str:
    return "".join(ch for ch in text.lower() if ch.isalnum())


def attach_blocks(findings: list[dict], words: Sequence[PWord]) -> list[dict]:
    """Give each finding the whole block of text the OCR read around it.

    A finding said only the word the OCR read differently ("3"), which is not
    enough to judge whether the OCR or the import is wrong: the reader needs
    the passage as the OCR saw it, with the word in it.  So each finding with a
    box gets the paragraph Tesseract read it in (`PWord.line` is
    `(block, paragraph, line)`), its lines kept apart, and where in it the
    finding stands:

    - `ocr_block` - the paragraph's text, a line of the OCR per line, clipped to
      `OCR_BLOCK_CHARS` around the fragment;
    - `ocr_mark` - `[start, end]` of the fragment in `ocr_block`;
    - `ocr_block_box` - the paragraph's box, top-down points, for the crop of
      the page image beside it.

    The fragment is the words whose centre falls inside the finding's box,
    narrowed to the ones the finding quotes where it quotes any - a marker's
    box is its whole line, and the marker is its first word.  With no word
    inside the box, the nearest one.  Words the reader set aside (a formula, a
    drawn shape) are in no block.
    """
    usable = [w for w in words if not w.ignore and w.text.strip()]
    if not usable:
        return findings
    for finding in findings:
        box = finding.get("box")
        if not box:
            continue
        x0, top, x1, bottom = box
        inside = [w for w in usable
                  if x0 <= w.centre[0] <= x1 and top <= w.centre[1] <= bottom]
        quoted = {_key(t) for t in (finding.get("ocr") or "").split()} - {""}
        narrowed = [w for w in inside if _key(w.text) in quoted]
        fragment = narrowed or inside
        if not fragment:
            cx, cy = (x0 + x1) / 2, (top + bottom) / 2
            fragment = [min(usable, key=lambda w: (w.centre[0] - cx) ** 2
                                                  + (w.centre[1] - cy) ** 2)]
        paragraph = fragment[0].line[:2]
        members = sorted((w for w in usable if w.line[:2] == paragraph),
                         key=lambda w: (w.line[2], w.x0))
        chosen = {id(w) for w in fragment if w.line[:2] == paragraph}
        text, start, end, current = "", None, None, None
        for word in members:
            if current is not None:
                text += "\n" if word.line[2] != current else " "
            current = word.line[2]
            if id(word) in chosen and start is None:
                start = len(text)
            text += word.text
            if id(word) in chosen:
                end = len(text)
        if start is None:
            start = end = 0
        if len(text) > OCR_BLOCK_CHARS:
            left = max(0, min(start - OCR_BLOCK_CHARS // 2, len(text) - OCR_BLOCK_CHARS))
            right = left + OCR_BLOCK_CHARS
            head, tail = ("…" if left else ""), ("…" if right < len(text) else "")
            text = head + text[left:right] + tail
            start, end = start - left + len(head), min(end, right) - left + len(head)
        finding["ocr_block"] = text
        finding["ocr_mark"] = [start, end]
        finding["ocr_block_box"] = _box(_union(members))
    return findings


def _lost_page(usable: Sequence[PWord]) -> list[dict]:
    """A page the import stored nothing for, that the page nevertheless shows.

    Judged before alignment and before any drawn-shape exemption: a page that
    is one big picture of text (a scan with no text layer) is exactly the page
    whose picture holds what the database lacks.
    """
    strong = [w for w in usable if w.confidence >= OCR_STRONG_CONFIDENCE
              and word_keys(w.text)]
    if len(strong) < UNRECORDED_PAGE_MIN_WORDS:
        return []
    ordered = sorted(strong, key=lambda w: (w.top, w.x0))
    return [_finding(
        "outside_lines", "mocne", None,
        ocr=" ".join(w.text for w in ordered[:25]),
        words=[k for w in ordered[:8] for k in word_keys(w.text)],
        confidence=sum(w.confidence for w in strong) / len(strong),
        box=_union(strong), stored="(strona bez żadnego zapisanego wiersza)")]


#: What Tesseract reads a `1` or a `0` as, and the other way round.  Folded
#: together only to ask whether an OCR word is a *garbled stored token that
#: holds a digit* - `1a` read as `la`, `11a` as `la` - never to equate words.
_DIGIT_LOOKALIKES = str.maketrans("lIi|oOSsZzŻżgq", "11110055222299")


def _fold(token: str) -> str:
    return re.sub(r"\W", "", token).translate(_DIGIT_LOOKALIKES).lower()


def _garbled_numbered_token(word: str, near: Sequence["LineResult"]) -> bool:
    """Whether `word` is plausibly a stored token with a digit in it, misread.

    An article `1a` or `11a` is a digit and a letter, and the letter-only keys
    the comparison is made of keep just the `a`; Tesseract reads the digit as an
    `l` and reports `la`, a "word" no line has.  Not a finding about the text.
    """
    seen = _fold(word)
    if not seen:
        return False
    for line in near:
        for token in line.line.text.split():
            if not any(c.isdigit() for c in token):
                continue
            folded = _fold(token).replace("e", "c")
            if folded and difflib.SequenceMatcher(
                    None, seen.replace("e", "c"), folded).ratio() >= 0.6:
                return True
    return False


def _run_together(key: str, near: Sequence["LineResult"]) -> bool:
    """Whether `key` is two adjacent stored words that OCR read without the gap.

    `a w` is one word to Tesseract when the space is narrow, and `aw` is then a
    "word" no line has.
    """
    for line in near:
        keys = word_keys(line.line.text)
        if any(a + b == key for a, b in zip(keys, keys[1:])):
            return True
    return False


def _lookalike_of_stored(word: str, near: Sequence["LineResult"]) -> bool:
    """Whether `word` is a stored token with its digits and letters swapped.

    `24l.` read as `241.`, `g)` as `9)`: the same characters to a person,
    different ones to a number comparison.  Folded on both sides, any token.
    """
    seen = _fold(word)
    return bool(seen) and any(
        _fold(token) == seen for line in near for token in line.line.text.split())


def _missing_words(results: Sequence[LineResult]) -> list[dict]:
    """Words OCR read on a line that the line's stored text does not have.

    Only on a line OCR mostly agrees with, so one that is garbled or cut
    differently does not report every word on it; and not a word a neighbour
    could not account for itself, which is a word that drifted across a line
    boundary and not a word the text lacks.  A *neighbour* and not the page: a
    dropped "nie" is on the page twice over, in other sentences.
    """
    out: list[dict] = []
    for r in results:
        if r.ratio < LINE_READ_MIN or not r.stored_total:
            continue
        near = Counter(k for n in results
                       if n is not r and abs(n.index - r.index) <= 2
                       for k in n.unmatched_stored)
        around = [n for n in results if abs(n.index - r.index) <= 2]
        for key, word in r.extra:
            if len(key) < 2:
                continue
            # Not a finding about the text, but not silence either: the program
            # explains the word by the OCR's own habits, and that explanation is
            # its own judgement of the reader that made the word (K18.1).
            if _garbled_numbered_token(word.text, around):
                out.append(_explained(r, word, key, OCR_DIGIT_AS_LETTER))
                continue
            if _run_together(key, around):
                out.append(_explained(r, word, key, OCR_RUN_TOGETHER))
                continue
            if near[key] > 0:
                near[key] -= 1
                continue
            out.append(_finding(
                "word_missing", _strength(word.confidence), r, ocr=word.text,
                words=[key], confidence=word.confidence,
                box=(word.x0, word.top, word.x1, word.bottom)))
    return out


def _numbers(results: Sequence[LineResult]) -> list[dict]:
    """Numbers OCR read on a line that the line - and its page - does not have.

    A digit string absent from the whole page is a number the import lost or
    changed; one present elsewhere on the page is a word that drifted to the
    wrong line and is nobody's finding.  Single digits are list markers and
    column indices and are everywhere, so they are only ever a hint.
    """
    page2 = stored_numbers((r.line.text for r in results), 2)
    page1 = stored_numbers((r.line.text for r in results), 1)
    out: list[dict] = []
    for r in results:
        if r.ratio < LINE_READ_MIN:
            continue
        known = stored_numbers([r.line.text], 1)
        seen = [(w, [(m, _digits(m.group())) for m in _NUMBER.finditer(w.text)])
                for w in r.words if not is_footnote_call(w.text)]
        printed = {d for _, found in seen for _, d in found}
        stored_tokens = [_digits(m.group()) for m in _NUMBER.finditer(r.line.text)]
        left_over = [d for d in stored_tokens if d not in printed]
        reported: set[str] = set()
        around = [m for m in results if abs(m.index - r.index) <= 1]
        for n, (word, found) in enumerate(seen):
            for _m, digits in found:
                if digits in known or digits in reported:
                    continue
                if _lookalike_of_stored(word.text, around):
                    # Only a token *spelled* otherwise is the OCR's misreading.  The very
                    # same token on a neighbouring line is a word that drifted across a
                    # line boundary: nobody's finding, and nothing to explain.
                    if not any(word.text == t for n in around for t in n.line.text.split()):
                        reported.add(digits)
                        out.append(_explained(r, word, digits, OCR_DIGIT_AS_LETTER))
                    continue
                # Two halves of one spaced amount: `1` `250,00` for `1 250,00`.
                joined = set()
                if n + 1 < len(seen) and len(seen[n + 1][1]) == 1:
                    joined.add(digits + seen[n + 1][1][0][1])
                if n and len(seen[n - 1][1]) == 1:
                    joined.add(seen[n - 1][1][0][1] + digits)
                if joined & known:
                    continue
                if digits in (page2 if len(digits) >= 2 else page1):
                    continue
                reported.add(digits)
                # A number only the OCR sees is a hint, however sure it is of itself
                # (K18.2): it becomes a finding for a person only when PDFium reads
                # it too, which `vote` establishes at read time.
                out.append(_finding(
                    "number_differs" if left_over else "number_missing",
                    "wskazowka", r, ocr=word.text,
                    words=[digits], confidence=word.confidence,
                    box=(word.x0, word.top, word.x1, word.bottom),
                    stored=r.line.text if not left_over
                    else f"{left_over[0]} — {r.line.text}"))
    return out


def _roles(results: Sequence[LineResult], page_height: float) -> list[dict]:
    """Lines the page shows that the import filed where text should not be.

    Judged only where OCR confirmed the line is really there - at least two of
    its words, or its one word - because the role says what the *parser* made
    of the line and the question is whether the page agrees it is text.
    """
    out: list[dict] = []
    for r in results:
        if r.stored_total == 0 or r.matched < min(2, r.stored_total):
            continue
        said = " ".join(w.text for w in r.words)
        confidence = min(w.confidence for w in r.words)
        role = r.line.role
        if role == "orphan":
            out.append(_finding("unrecorded_text", "mocne", r, ocr=said,
                                confidence=confidence))
        elif role == "running_head" and r.box is not None:
            _x0, top, _x1, bottom = r.box
            if not (bottom <= page_height * EDGE_BAND
                    or top >= page_height * (1 - EDGE_BAND)):
                out.append(_finding("unrecorded_text", "wskazowka", r, ocr=said,
                                    confidence=confidence))
        elif role == "skipped":
            out.append(_finding("skipped_text", "informacja", r, ocr=said,
                                confidence=confidence))
    return out


def _uncovered(results: Sequence[LineResult], graphic_boxes: Sequence[Box],
               ink_share: Callable[[Box], float] | None) -> list[dict]:
    """Stored lines of some length that OCR found nothing on at all.

    The assessment of what `ocr_extra` only listed.  With no ink inside the
    line's box the text is not shown - hidden, white, or a duplicate laid over
    another - which is strong; with ink OCR merely failed to read it.  Only
    next to lines OCR did read: a page it could not read says nothing of one
    line, and a line in a drawn shape or a formula is read by nobody.
    """
    out: list[dict] = []
    for r in results:
        if (r.stored_total < UNCOVERED_MIN_WORDS or r.words or r.box is None
                or r.line.role == "blank"):
            continue
        around = [n for n in results if abs(n.index - r.index) == 1]
        if not any(n.words and n.ratio >= LINE_READ_MIN for n in around):
            continue
        if any(_meets(r.box, g) for g in graphic_boxes):
            continue
        share = ink_share(r.box) if ink_share else None
        level = "mocne" if share is not None and share <= NO_INK_SHARE else "wskazowka"
        out.append(_finding("uncovered_line", level, r,
                            ocr="(OCR nic tu nie odczytał)"
                            + (" i na obrazie nie ma tuszu" if level == "mocne" else "")))
    return out


def _outside(words: Sequence[PWord], owner: Sequence[int | None],
             blobs: Sequence[Box], graphic_boxes: Sequence[Box]) -> list[dict]:
    """Groups of OCR words on the page that sit on no stored line.

    Two or more confident words read off one line by Tesseract, so a speck or
    a stamp's single letter is not one.  Strong where the group lies on unread
    ink - which is where layer 1 already points - a hint otherwise.
    """
    groups: dict[tuple, list[PWord]] = {}
    for word, index in zip(words, owner):
        if index is not None or not word.usable:
            continue
        if word.confidence < OCR_STRONG_CONFIDENCE or not word_keys(word.text):
            continue
        key = (word.line, round(word.centre[1] / 6)) if word.line == (0, 0, 0) \
            else (word.line,)
        groups.setdefault(key, []).append(word)
    out: list[dict] = []
    for group in groups.values():
        if len(group) < 2:
            continue
        box = _union(group)
        if any(_meets(box, g) for g in graphic_boxes):
            continue
        on_ink = any(_meets(box, b) for b in blobs)
        out.append(_finding(
            "outside_lines", "mocne" if on_ink else "wskazowka", None,
            ocr=" ".join(w.text for w in sorted(group, key=lambda w: w.x0)),
            words=[k for w in group for k in word_keys(w.text)][:12],
            confidence=sum(w.confidence for w in group) / len(group), box=box,
            stored="(żaden zapisany wiersz)"))
    return out


def _character_counts(results: Sequence[LineResult]) -> dict:
    """How often each non-ASCII letter of the stored text was seen, and as what.

    `{"seen": {"ó": 31}, "swapped": {"Û": {"ó": 4}}}`: of the words OCR read as
    the stored word - equal, or a near miss - every non-ASCII letter counts as
    seen, and a one-character substitution inside a word of the same length is
    recorded as that character read as another.  What `chars.confusions` adds
    up over a whole text to find a font whose characters decode wrongly.
    """
    seen: Counter = Counter()
    swapped: dict[str, Counter] = {}
    for r in results:
        for stored, read in r.pairs:
            for char in stored:
                if ord(char) > 127:
                    seen[char] += 1
            if stored != read and len(stored) == len(read):
                diff = [(a, b) for a, b in zip(stored, read) if a != b]
                if len(diff) == 1 and ord(diff[0][0]) > 127:
                    swapped.setdefault(diff[0][0], Counter())[diff[0][1]] += 1
    if not seen and not swapped:
        return {}
    return {"seen": dict(seen), "swapped": {k: dict(v) for k, v in swapped.items()}}
