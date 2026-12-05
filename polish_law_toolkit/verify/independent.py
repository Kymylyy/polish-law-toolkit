"""Reading the PDF a second time, with a different library, and comparing.

Every other check in this package sets the stored provisions against the
lines `pdf.extract` produced - and so inherits whatever that reader got wrong
before the comparison began.  A line it took for page furniture, a margin
note it clustered into the body, a heading it never saw: each is missing, or
present, on *both* sides of every comparison, and every check agrees with
itself.  That is the shape `docs/proces-importu.md` §13 describes for
`article_recount` - a check sharing the mechanism it is meant to be checking.

This one does not share it.  The file is read again with PDFium - the engine
Chrome renders PDFs with, through `pypdfium2` - where the importer reads with
pdfplumber and the pdfminer beneath it; its words are aligned against the words rebuilt from
the stored units, footnotes, margin notes and the act's title, and whatever
is left over on either side is reported: text of the PDF the program does
not have, and text in the program the PDF does not print.  Separately, the
headings PDFium finds at the start of a line are counted against the headings
stored.

PDFium rather than pypdf, which the audit that led here used: the same
reading, fifteen times faster (1.8 s against 26.5 s for the 182 pages of the
GloBE act), which is the difference between a check every import can afford
and one nobody runs.

An audit run this way over 106 consolidated texts found the KKS sanctions and
three chapter headings of the GloBE act deleted as page furniture, margin
notes spliced into provisions and chapters printed behind "<" left unread -
none of which any other check reported.  It is deliberately generous: a
leftover is reported unless it is recognisably one of the known harmless
shapes (a page stamp, a footnote reference, a word split differently, a table
read in another order).  A reviewer can approve what turns out to be noise;
nothing can recover a finding that was never shown.
"""

from __future__ import annotations

import bisect
import difflib
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

from ..diffing.intrusions import FURNITURE_SHAPES
from ..diffing.model import EXPLAINED_BY_DEFAULT, Difference, SourceLine, field
from ..pdf.artefakty import FIELD_ERRORS
from ..pdf.model import ACT_OPENING_WORDS
from .repairs import _RANGE

#: Roles of source lines the importer sets aside on purpose that are
#: nonetheless the act's own words, kept elsewhere: its title block and an
#: annex's own header.  PDF text found only among these is explained.
#:
#: Not `front_matter`.  That is the importer's judgement of where the act
#: begins, which is precisely what this reading is meant to check - trusting
#: it hid the whole first page of the GloBE act's O rendition, art. 1
#: included, set aside as another act's.  What precedes the act is found here
#: independently, as everything before the act's own title
#: (`pdf.model.ACT_OPENING_WORDS`).
_SET_ASIDE_ROLES = frozenset({"title_block", "annex_header"})

#: Its own tokenizer, not `words.WORD_RE` - the two differ only in whether an
#: underscore counts as a word character (`\w` does; `WORD_RE`'s explicit
#: Polish alphabet does not), which never shows up in a consolidated statute.
#: Left apart on purpose: unifying them would change every finding this
#: reading has ever produced, forcing every stored `Check`/`Difference`
#: fingerprint to be recomputed, for a difference legal text does not
#: exercise. See CLAUDE.md's testing rule - a change with no observable
#: behaviour to pin is not one to make speculatively.
_WORD = re.compile(r"\w+")
#: A footnote reference glued to the word before it: "krajowych1)".
_GLUED_REF = re.compile(r"(?<=[^\W\d_]{2})\d{1,3}$|(?<=\d[a-z])\d{1,3}$")
_SUPERSCRIPT = re.compile("[⁰¹²³⁴-⁹]+")
#: The journal address on the first page, above the act ("Dz. U. 2024 poz. 1685").
_FRONT_ADDRESS = re.compile(
    r"^\s*(?:Dz\.\s*U\.|M\.\s*P\.)\s*\d{4}\s*(?:r\.)?\s*(?:Nr\s*\d+\s*)?poz\.\s*\d+\s*$", re.I)

#: Length of the word shingles that anchor the alignment.  Long enough that a
#: shingle occurring once on each side is the same passage.
_SHINGLE = 6
#: Gaps between anchors larger than this (in word pairs) are not refined with
#: difflib - they are reported as they stand, which keeps a badly broken text
#: from taking minutes.
_REFINE_LIMIT = 4_000_000

#: The unit types whose printed marker is the label ("Art. 5", "§ 2",
#: "Rozdział 3"), and those whose marker is only their number ("2.", "3)", "a)").
_LABELLED = frozenset({"article", "paragraph", "chapter", "division", "subdivision",
                       "title", "book", "part", "annex"})
_NUMBERED = frozenset({"section", "point", "letter"})

_HEADING_LINE = re.compile(
    r"^\s*[\[<]?\s*(DZIAŁ|Dział|ROZDZIAŁ|Rozdział|ODDZIAŁ|Oddział|TYTUŁ|Tytuł|KSIĘGA|Księga|CZĘŚĆ|Część)"
    r"\s+(\d+[a-z]{0,3}(?:\[\d+[a-z]{0,2}\])?|[IVXLCDM]+[A-Za-z]{0,2}|[A-ZĄĆĘŁŃÓŚŹŻ]{3,}(?:\s[a-z])?)\s*$")
_HEADING_TYPES = {"division": "dział", "chapter": "rozdział", "subdivision": "oddział",
                  "title": "tytuł", "book": "księga", "part": "część"}

#: An article header on a line of its own, behind the bracket a wording losing
#: force or not yet in force is printed in: "Art. 86a.", "<Art. 86a.", "[ Art. 5.".
#: A range printed under one header ("Art. 29–36.") is one key.
_ARTICLE_LINE = re.compile(
    r"^\s*[\[<]?\s*Art\.\s*(\d+[a-zł]{0,6}(?:\[\d+[a-z]{0,2}\])?"
    r"(?:\s*[–—-]\s*\d+[a-zł]{0,6})?)\s*\.")

#: The page furniture this reading drops before comparing: the shapes
#: `edge_text` knows, less the one for a line of numbers only.  That one is
#: right at the edge of a page, where such a line is a page number or a
#: table's column numbering; applied to the whole page it also dropped every
#: row of a table of rates ("0 324 324 324"), so the ryczałt act's tables came
#: out as 1,400 numbers the program has and the PDF supposedly does not - and a
#: table row the import had lost would have been dropped on this side too, and
#: never seen.  Column numbering is recognised by its own shape instead.
_READER_FURNITURE = tuple(shape for shape in FURNITURE_SHAPES if shape.pattern != r"^[\d\s/|]+$")

#: How often a character must occur in PDFium's reading, and never in the
#: stored text, before it is taken for a glyph the two readers decode
#: differently rather than for text.  See `_glyph_map`.
_GLYPH_EVIDENCE = 20
#: The share of the words carrying such a character that must become stored
#: words once it is replaced, for the replacement to be trusted.
_GLYPH_AGREEMENT = 0.6

#: How alike the two sides of a gap must be, letter for letter with spaces
#: ignored, to count as one text the two readers split or decoded differently
#: - an OCR layer read into different words, a hyphenation - rather than words
#: one side has and the other lacks.  High on purpose: the importer never
#: rewrites a letter, so a genuine loss is a run of words missing outright,
#: which leaves the two sides far apart, while a reader's quirk changes a
#: letter or a space here and there.
_NEAR_SAME = 0.85

#: Leftovers per thousand stored words above which the text layer itself is
#: not one both readers agree on - the OCR layer of a scan, which PDFium reads
#: with letters missing ("sp go" for "społecznego") - and the findings are
#: given one per page instead of one per word.  Every text of the tax acts
#: stays well below (the worst, the 1993 CIT with its garbled table of
#: depreciation rates, at 7); the 1964 KPC scan is at 21.  The page is still
#: shown, with its first few leftovers: what a reviewer can do with a scan is
#: look at the page, not at 1,600 words.
_UNRELIABLE_DENSITY = 15
#: And never on a handful: a scan gives hundreds, while one leftover in a
#: forty-word text is already past the density and is just one leftover.
_UNRELIABLE_MINIMUM = 50
_PAGE_EXAMPLES = 5


# --------------------------------------------------------------------------- #
# words
# --------------------------------------------------------------------------- #


def _normalise(text: str) -> str:
    # PDFium prints a superscript index apart - "Art. 125 1." - so a stored
    # "125¹" is split the same way before the two are compared.
    text = _SUPERSCRIPT.sub(lambda m: " " + unicodedata.normalize("NFKC", m.group()), text)
    return unicodedata.normalize("NFKC", text).replace("­", "")


def _words(text: str) -> Iterable[tuple[str, str]]:
    """(comparison form, printed form) of every word."""
    for m in _WORD.finditer(_normalise(text or "")):
        key = _GLUED_REF.sub("", m.group().lower())
        if key:
            yield key, m.group()


class _Stream:
    """A run of words, each remembering where it came from."""

    def __init__(self) -> None:
        self.keys: list[str] = []
        self.shown: list[str] = []
        self.origin: list[Any] = []
        #: Where the act's own title begins, for a PDF stream: whatever comes
        #: before it is a notice or a masthead, not the act.
        self.act_start: int | None = None

    def add(self, text: str | None, origin: Any) -> None:
        for key, shown in _words(text or ""):
            self.keys.append(key)
            self.shown.append(shown)
            self.origin.append(origin)

    def span(self, start: int, end: int, limit: int = 300) -> str:
        return " ".join(self.shown[start:end])[:limit]


def _page_texts(pdf_bytes: bytes, pages: set[int] | None) -> Iterable[tuple[int, str]]:
    """Each page's text as PDFium reads it."""
    import pypdfium2 as pdfium  # imported here: only this check needs it

    document = pdfium.PdfDocument(pdf_bytes)
    try:
        for index in range(len(document)):
            number = index + 1
            if pages and number not in pages:
                continue
            page = document[index]
            textpage = page.get_textpage()
            try:
                yield number, textpage.get_text_range() or ""
            finally:
                textpage.close()
                page.close()
    finally:
        document.close()


def _read_pdf(pdf_bytes: bytes, pages: set[int] | None) -> tuple[_Stream, list[tuple[int, str]]]:
    """The PDF's words by page, as PDFium reads them, page furniture removed."""
    stream = _Stream()
    lines: list[tuple[int, str]] = []
    read = list(_page_texts(pdf_bytes, pages))
    # PDFium reads the Mac-encoded font exactly as the importer did, so a file set
    # in it is put right the same way before the two are compared (K15.2).
    from ..pdf import fontmap
    if fontmap.looks_mis_encoded(text for _, text in read):
        read = [(number, fontmap.repair(text)) for number, text in read]
    for number, page_text in read:
        for raw in page_text.splitlines():
            text = raw.strip()
            if not text or any(shape.match(text) for shape in _READER_FURNITURE):
                continue
            if _is_column_numbering(text):
                continue
            if _FRONT_ADDRESS.match(text):
                continue
            if stream.act_start is None and re.sub(r"\s+", "", text).upper() in ACT_OPENING_WORDS:
                stream.act_start = len(stream.keys)
            lines.append((number, text))
            stream.add(text, number)
    return stream, lines


def _is_column_numbering(text: str) -> bool:
    """A table's column numbers repeated at the top of each page ("1 2 3 4"),
    or a page number ("- 12 -"): nothing the act says."""
    numbers = re.findall(r"\d+", text)
    if not numbers or re.search(r"[^\d\s/|.—–-]", text):
        return False
    if len(numbers) == 1:
        return True
    return [int(n) for n in numbers] == list(range(int(numbers[0]), int(numbers[0]) + len(numbers)))


def _glyph_map(pdf_keys: Sequence[str], stored_keys: Sequence[str]) -> dict[str, str]:
    """Characters PDFium decodes differently from pdfplumber, throughout.

    One U text of the CIT act (1993) prints "ó" in a font whose encoding
    PDFium reads as "Û": 1,900 words in each direction, every one of them the
    same word.  A character that never occurs in the stored text, occurs
    often in PDFium's, and turns most of the words carrying it into stored
    words when replaced by one stored character, is that - a decoding, not
    text.  Only the PDF side is mapped: a stored text with such a character
    of its own is the importer's reading gone wrong, and stays reported.
    """
    stored_chars = set("".join(set(stored_keys)))
    vocabulary = set(stored_keys)
    counts: dict[str, int] = defaultdict(int)
    for key in pdf_keys:
        for ch in set(key):
            if ch not in stored_chars:
                counts[ch] += 1
    out: dict[str, str] = {}
    for ch, n in counts.items():
        if n < _GLYPH_EVIDENCE:
            continue
        words = {k for k in pdf_keys if ch in k}
        best, hits = None, 0
        for candidate in stored_chars:
            found = sum(1 for w in words if w.replace(ch, candidate) in vocabulary)
            if found > hits:
                best, hits = candidate, found
        if best is not None and hits >= _GLYPH_AGREEMENT * len(words):
            out[ch] = best
    return out


#: How often a character must be in the stored text, and never in PDFium's, to
#: be a letter the importer decoded wrongly - see `_encoding_errors`.
_ENCODING_EVIDENCE = 20

#: The letters a Polish act can print.  A wrongly decoded font puts something
#: *else* where one of these belongs, so the character found in the stored text
#: is never one of them and the letter PDFium reads there always is.  Without
#: that, a correct "ó" would be called the importer's error whenever the file's
#: other reader happens to decode it as "Û".
_POLISH = frozenset("ąćęłńóśźżĄĆĘŁŃÓŚŹŻ")

_EDGE_PUNCTUATION = ".,;:!?()[]{}\"„”«»'’‘“"


def _tokens(text: str) -> Iterable[str]:
    """Whitespace tokens, lower-cased, with the punctuation round them stripped.

    Not `_words`: that keeps runs of word characters, and the mark pdfplumber writes for a
    wrongly decoded "ł" - `∏`, a mathematical symbol - is not a word character,
    so the very word it sits in would be cut in two and the character would
    never reach the evidence.
    """
    for token in _normalise(text or "").lower().split():
        token = token.strip(_EDGE_PUNCTUATION)
        if token:
            yield token


def _encoding_pairs(rows: Sequence[Mapping[str, Any]],
                    pdf_lines: Sequence[tuple[int, str]]) -> list[tuple[str, str, int]]:
    """`(character stored, letter PDFium reads there, stored words carrying it)`.

    The importer's counterpart of `_glyph_map`.  A non-ASCII character that the
    stored text uses often and PDFium never reads at all, and which turns most
    of the stored words carrying it into words PDFium does read when it is
    replaced by one letter, is a font decoded wrongly by pdfplumber: "us∏ug" for
    "usług".  Only the stored side can be wrong here by construction - a
    character PDFium reads too is text, not an encoding.
    """
    stored_tokens = [t for row in rows for field_name in ("heading", "intro_text", "text", "outro_text")
                     for t in _tokens(field(row, field_name) or "")]
    pdf_tokens = {t for _, text in pdf_lines for t in _tokens(text)}
    pdf_chars = set("".join(pdf_tokens))
    counts: dict[str, int] = defaultdict(int)
    for token in stored_tokens:
        for ch in set(token):
            if not ch.isascii() and ch not in pdf_chars and ch not in _POLISH:
                counts[ch] += 1
    letters = [ch for ch in pdf_chars if ch in _POLISH]
    out: list[tuple[str, str, int]] = []
    for ch, n in counts.items():
        if n < _ENCODING_EVIDENCE:
            continue
        carrying = [t for t in stored_tokens if ch in t]
        best, hits = None, 0
        for candidate in letters:
            found = sum(1 for t in carrying if t.replace(ch, candidate) in pdf_tokens)
            if found > hits:
                best, hits = candidate, found
        if best is not None and hits >= _GLYPH_AGREEMENT * len(carrying):
            out.append((ch, best, n))
    return out


def _with_letters_put_right(rows: Sequence[Mapping[str, Any]],
                            pairs: list[tuple[str, str, int]]) -> list[dict[str, Any]]:
    table = str.maketrans({bad: good for bad, good, _ in pairs})
    out = []
    for row in rows:
        copy = dict(row)
        for name in ("heading", "intro_text", "text", "outro_text"):
            if copy.get(name):
                copy[name] = copy[name].translate(table)
        out.append(copy)
    return out


def _encoding_errors(rows: Sequence[Mapping[str, Any]], pairs: list[tuple[str, str, int]]
                     ) -> list[Difference]:
    """One finding per wrongly decoded character: the pair, how many words, which pages.

    Not one finding per word, which is what hid it among thousands of
    leftovers (K15.1).
    """
    out: list[Difference] = []
    for bad, good, words in pairs:
        carriers = [row for row in rows if any(
            bad in (field(row, name) or "") for name in ("heading", "intro_text", "text", "outro_text"))]
        pages = sorted({field(row, "page_from") or 0 for row in carriers})
        first = carriers[0]
        text = next(field(first, n) for n in ("heading", "intro_text", "text", "outro_text")
                    if bad in (field(first, n) or ""))
        example = next(t for t in text.split() if bad in t)
        shown = f"{pages[0]}" if len(set(pages)) == 1 else f"{pages[0]}–{pages[-1]}"
        out.append(Difference(
            unit_id=first["id"], page=pages[0], kind="encoding_error",
            source_text=f"plik drukuje „{good}” (np. „{example.replace(bad, good)}”)",
            stored_text=(f"zapisano „{bad}” zamiast „{good}”: {words} słów, "
                         f"s. {shown}, np. „{example}”"),
        ))
    return out


def _split_glued(stream: _Stream, other_side: set[str]) -> None:
    """Split, in place, words one reader glued that the other kept apart.

    pdfplumber reads the 2004 VAT act's one-letter prepositions onto the
    word after ("iinfrastrukturą", "zwyjątkiem") and a table's numbers onto
    its "ex" ("150ex"); PDFium keeps them apart, and every such word was a
    finding on each side.  A word the other side never prints, which falls
    into two words it does print, is taken for the two.  A word lost or
    added outright does not fall into two such pieces by accident often
    enough to hide: its pieces stay leftovers and are reported as before.
    """
    keys: list[str] = []
    shown: list[str] = []
    origin: list[Any] = []
    act_start = stream.act_start
    for index, (key, printed, where) in enumerate(zip(stream.keys, stream.shown, stream.origin)):
        if index == stream.act_start:
            act_start = len(keys)
        cut = 0
        # Not a number: "1022" is not "10 22", and a page of an act's
        # positions read with other spacing is already one text (`_same_text`).
        if key not in other_side and len(key) >= 3 and not key.isdigit():
            cut = next((i for i in range(1, len(key))
                        if key[:i] in other_side and key[i:] in other_side), 0)
        if not cut:
            keys.append(key)
            shown.append(printed)
            origin.append(where)
            continue
        keys += [key[:cut], key[cut:]]
        # `printed` and `key` differ in length exactly when a footnote-ref
        # digit was glued onto the end of this word and `_GLUED_REF` stripped
        # it from `key` alone (`_words`) - the prefix up to `cut` still lines
        # up, so `printed` itself can still be split there. Only a case
        # neither of those explains - not seen so far, but not provably
        # impossible - falls back to the lower-cased `key` for what is shown.
        if printed.lower().startswith(key[:cut]):
            shown += [printed[:cut], printed[cut:]]
        else:
            shown += [key[:cut], key[cut:]]
        origin += [where, where]
    stream.keys, stream.shown, stream.origin = keys, shown, origin
    stream.act_start = act_start


def _stored(rows: Sequence[Mapping[str, Any]]) -> _Stream:
    """The stored provisions as the page prints them: marker, heading,
    wording, the units inside, the część wspólna after them."""
    children: dict[Any, list[Mapping[str, Any]]] = defaultdict(list)
    ids = {row["id"] for row in rows}
    roots = []
    for row in rows:
        (children[row["parent_id"]] if row["parent_id"] in ids else roots).append(row)
    stream = _Stream()
    stack: list[tuple[Mapping[str, Any], bool]] = [(r, False) for r in reversed(roots)]
    while stack:
        row, closing = stack.pop()
        uid = row["id"]
        if closing:
            stream.add(field(row, "outro_text"), uid)
            continue
        if row["unit_type"] in _LABELLED:
            stream.add(field(row, "label"), uid)
        elif row["unit_type"] in _NUMBERED:
            stream.add(field(row, "number_raw") or field(row, "number"), uid)
        stream.add(field(row, "heading"), uid)
        stream.add(field(row, "intro_text"), uid)
        stream.add(field(row, "text"), uid)
        stack.append((row, True))
        for child in reversed(children.get(uid, [])):
            stack.append((child, False))
    return stream


# --------------------------------------------------------------------------- #
# alignment
# --------------------------------------------------------------------------- #


def _align(a: list[str], b: list[str]) -> list[tuple[int, int, int]]:
    """Matching blocks (i, j, size) between two long word lists, in order.

    One `SequenceMatcher` over a whole code is far too slow, so shingles that
    occur exactly once on each side anchor a monotone skeleton (the longest
    increasing run of their positions) and only the stretches between anchors
    go through difflib.
    """
    def unique_shingles(words: list[str]) -> dict[tuple[str, ...], int]:
        seen: dict[tuple[str, ...], int] = {}
        repeated: set[tuple[str, ...]] = set()
        for i in range(len(words) - _SHINGLE + 1):
            key = tuple(words[i:i + _SHINGLE])
            if key in seen:
                repeated.add(key)
            else:
                seen[key] = i
        return {k: v for k, v in seen.items() if k not in repeated}

    left, right = unique_shingles(a), unique_shingles(b)
    pairs = sorted((left[k], right[k]) for k in left.keys() & right.keys())
    tails: list[int] = []
    tail_at: list[int] = []
    back = [-1] * len(pairs)
    for n, (_i, j) in enumerate(pairs):
        k = bisect.bisect_left(tails, j)
        if k == len(tails):
            tails.append(j)
            tail_at.append(n)
        else:
            tails[k] = j
            tail_at[k] = n
        back[n] = tail_at[k - 1] if k else -1
    chain = []
    n = tail_at[-1] if tail_at else -1
    while n >= 0:
        chain.append(pairs[n])
        n = back[n]
    chain.reverse()

    anchors: list[list[int]] = []
    for i, j in chain:
        if anchors:
            ai, aj, size = anchors[-1]
            if i == ai + size - _SHINGLE + 1 and j == aj + size - _SHINGLE + 1:
                anchors[-1][2] += 1
                continue
            if i < ai + size or j < aj + size:
                continue
        anchors.append([i, j, _SHINGLE])

    blocks: list[tuple[int, int, int]] = []
    pa = pb = 0
    for i, j, size in anchors + [[len(a), len(b), 0]]:
        if (i > pa or j > pb) and (i - pa) * (j - pb) <= _REFINE_LIMIT:
            matcher = difflib.SequenceMatcher(None, a[pa:i], b[pb:j], autojunk=False)
            blocks.extend((pa + m.a, pb + m.b, m.size)
                          for m in matcher.get_matching_blocks() if m.size)
        if size:
            blocks.append((i, j, size))
        pa, pb = i + size, j + size
    return blocks


@dataclass(slots=True)
class AlignmentScore:
    """How much of a stretch of stored wording the PDF's own words back up.

    Not a verdict - PDFium misreads a scanned page as readily as anything
    else does (see `_UNRELIABLE_DENSITY`), so a low score does not by itself
    mean the wording is wrong. What it is good for is a comparison: given
    two candidate wordings for the same page, the one PDFium backs more is
    the one worth a person's eyes first. See `regression.compare`.
    """

    pdf_words: int
    stored_words: int
    matched_words: int

    @property
    def coverage(self) -> float:
        """Share of the stored words PDFium also reads on the page - 0 if there are none."""
        return self.matched_words / self.stored_words if self.stored_words else 0.0


def word_alignment_score(pdf_bytes: bytes, rows: Sequence[Mapping[str, Any]], *,
                         pages: set[int] | None = None) -> AlignmentScore:
    """Align `rows`' words against the PDF's, without producing findings.

    A thin wrapper on the machinery `independent_reading` already runs -
    `_read_pdf`, `_stored`, `_align` - for a caller that wants one number
    instead of a list of `Difference`: `regression.compare`'s judge, asking
    whether a unit's new wording is better- or worse-attested by the PDF
    than the wording it replaced. `pages` narrows the PDF side to the page
    (or pages) the unit is on, the way `independent_reading`'s own caller
    would narrow a check to one printing.
    """
    stream, _lines = _read_pdf(pdf_bytes, pages)
    stored = _stored(rows)
    blocks = _align(stream.keys, stored.keys)
    matched = sum(size for _, _, size in blocks)
    return AlignmentScore(pdf_words=len(stream.keys), stored_words=len(stored.keys),
                          matched_words=matched)


def _gaps(blocks: list[tuple[int, int, int]], len_a: int, len_b: int):
    """Unmatched ranges on each side, each with the position facing it."""
    a_gaps, b_gaps = [], []
    pa = pb = 0
    for i, j, size in blocks + [(len_a, len_b, 0)]:
        if i > pa:
            a_gaps.append((pa, i, pb))
        if j > pb:
            b_gaps.append((pb, j, pa))
        pa, pb = i + size, j + size
    return a_gaps, b_gaps


def _absorb(left: list[int], left_keys: list[str], right: list[int], right_keys: list[str],
            passes: int = 4) -> tuple[set[int], set[int]]:
    """Match leftovers against each other regardless of order.

    Several monotone passes rather than one: a margin note printed after the
    page's footnotes but stored after all of them, or a table read column by
    column, cannot be found by a single in-order alignment.
    """
    used_left: set[int] = set()
    used_right: set[int] = set()
    for _ in range(passes):
        li = [k for k in left if k not in used_left]
        ri = [k for k in right if k not in used_right]
        if not li or not ri:
            break
        matcher = difflib.SequenceMatcher(
            None, [left_keys[k] for k in li], [right_keys[k] for k in ri], autojunk=False)
        found = 0
        for m in matcher.get_matching_blocks():
            if m.size >= 2 or (m.size == 1 and len(left_keys[li[m.a]]) > 3):
                used_left.update(li[m.a:m.a + m.size])
                used_right.update(ri[m.b:m.b + m.size])
                found += m.size
        if not found:
            break
    return used_left, used_right


def _same_text(pdf_side: str, stored_side: str) -> bool:
    """Whether two facing leftovers are one text read two ways (see
    `_NEAR_SAME`).  Numbers must agree exactly: "art. 30" against "art. 31"
    is one character apart and a different provision."""
    if pdf_side == stored_side:
        return True
    if re.sub(r"\D", "", pdf_side) != re.sub(r"\D", "", stored_side):
        return False
    # A leftover pages long is not a word split differently, and comparing it
    # letter by letter is quadratic.
    if max(len(pdf_side), len(stored_side)) > 2_000:
        return False
    matcher = difflib.SequenceMatcher(None, pdf_side, stored_side, autojunk=False)
    return matcher.quick_ratio() >= _NEAR_SAME and matcher.ratio() >= _NEAR_SAME


def _runs(indices: Iterable[int]) -> list[tuple[int, int]]:
    out: list[list[int]] = []
    for i in sorted(indices):
        if out and i == out[-1][1]:
            out[-1][1] = i + 1
        else:
            out.append([i, i + 1])
    return [(s, e) for s, e in out]


def _significant(keys: Sequence[str], footnote_numbers: set[str]) -> bool:
    """Whether a leftover run is worth a reviewer's time.

    Numbers alone are not: a footnote reference printed apart from its word,
    a table's column numbering, a page number PDFium reads into the flow.
    Anything with a word in it is.
    """
    if all(k in footnote_numbers for k in keys):
        return False
    if any(not k.isdigit() for k in keys):
        return True
    # A table's column numbering, kept by the importer inside the table and
    # dropped from this reading as page furniture (`_is_column_numbering`).
    return len(keys) >= 3 and not _is_column_numbering(" ".join(keys))


# --------------------------------------------------------------------------- #
# entry point
# --------------------------------------------------------------------------- #


def independent_reading(
    pdf_bytes: bytes,
    rows: Sequence[Mapping[str, Any]],
    *,
    footnotes: Sequence[Mapping[str, Any]] = (),
    margin_notes: Sequence[str] = (),
    title: str | None = None,
    source_lines: Sequence[SourceLine] = (),
    pages: set[int] | None = None,
    stats: dict[str, Any] | None = None,
) -> list[Difference]:
    """What an independent reading of the file finds that the stored text does
    not agree with.  See the module docstring.

    `stats`, when given, is filled with what the independent coverage check
    (K1.1) needs and the findings alone cannot say: how many words PDFium read
    on each page, and how many of them - and how many stored ones - the
    comparison could not account for, the explained ones left out.
    """
    pdf, pdf_lines = _read_pdf(pdf_bytes, pages)
    # The other way round, and the one that matters more (K15.1): a character
    # the *importer* wrote that PDFium never reads, whose replacement by a letter
    # of PDFium's turns the stored words into the words the file prints -
    # "dzia∏alnoÊci" for "działalności".  pdfplumber is the one decoding the font
    # wrongly there, so the stored text is wrong and is reported, where the map
    # below - which only ever assumed PDFium to be the one in error - made it
    # vanish.  The comparison then runs on the corrected words, or the one fault
    # would come back as a leftover per word.
    pairs = _encoding_pairs(rows, pdf_lines)
    encoding_errors = _encoding_errors(rows, pairs) if pairs else []
    compared = _with_letters_put_right(rows, pairs) if pairs else rows
    stored = _stored(compared)
    page_of_unit = {row["id"]: field(row, "page_from") or 0 for row in rows}
    glyphs = _glyph_map(pdf.keys, stored.keys)
    if glyphs:
        table = str.maketrans(glyphs)
        pdf.keys = [key.translate(table) for key in pdf.keys]
    pdf_words, stored_words = set(pdf.keys), set(stored.keys)
    _split_glued(stored, pdf_words)
    _split_glued(pdf, stored_words)

    blocks = _align(pdf.keys, stored.keys)
    a_gaps, b_gaps = _gaps(blocks, len(pdf.keys), len(stored.keys))

    # A word broken differently on the two sides - "U S T AWA", "wyrów-nawczy",
    # a letter PDFium splits off an old font - is the same text.
    facing = {start: (start, end) for start, end, _ in b_gaps}
    same_a, same_b = set(), set()
    # Numbers standing in each other's place - "art. 31" printed, "art. 30"
    # stored - are reported however short: `_significant` passes over a lone
    # number because a footnote reference or a page number is one, but those
    # are on one side only, never facing a different number on the other.
    substituted_a: set[int] = set()
    substituted_b: set[int] = set()
    for start, end, at in a_gaps:
        other = facing.get(at)
        if not other:
            continue
        pdf_side, stored_side = pdf.keys[start:end], stored.keys[other[0]:other[1]]
        if _same_text("".join(pdf_side), "".join(stored_side)):
            same_a.add(start)
            same_b.add(other[0])
        elif all(k.isdigit() for k in pdf_side + stored_side):
            substituted_a.add(start)
            substituted_b.add(other[0])
    a_gaps = [g for g in a_gaps if g[0] not in same_a]
    b_gaps = [g for g in b_gaps if g[0] not in same_b]
    facing_stored = {i: at for start, end, at in a_gaps for i in range(start, end)}
    facing_pdf = {i: at for start, end, at in b_gaps for i in range(start, end)}

    # What the program keeps outside the provisions: footnotes, margin notes,
    # the act's title - and the lines it set aside on purpose.
    aside = _Stream()
    #: Where each of those words is printed (K15.3): the pages of the lines the
    #: note was assembled from.  Words with no known place (the title, a note whose
    #: lines were not recorded) may stand in for text anywhere, as before.
    aside_pages: list[frozenset[int] | None] = []
    note_pages: dict[tuple[str, int], set[int]] = {}
    for line in source_lines:
        if line.role in ("footnote", "margin") and line.note_number is not None:
            note_pages.setdefault((line.role, line.note_number), set()).add(line.page)

    def put(text: str | None, origin: str, pages: set[int] | None = None) -> None:
        before = len(aside.keys)
        aside.add(text, origin)
        aside_pages.extend([frozenset(pages) if pages else None] * (len(aside.keys) - before))

    put(title, "title")
    for note in footnotes:
        put(f"{note['number']} {note['text']}", "footnote", note_pages.get(("footnote", int(note["number"]))))
    for number, note in enumerate(margin_notes, start=1):
        put(note, "margin", note_pages.get(("margin", number)))
    for line in source_lines:
        if line.role in _SET_ASIDE_ROLES:
            put(line.text, "set_aside", {line.page} if line.page else None)

    preamble_end = pdf.act_start or 0
    pdf_left = [i for start, end, _ in a_gaps for i in range(start, end) if i >= preamble_end]
    stored_left = [i for start, end, _ in b_gaps for i in range(start, end)]
    # A missing run is explained by a note only when that note stands on its page or
    # the next one - text that "went missing" from page 4 and is found in a footnote
    # on page 40 is a coincidence of words, not an explanation (K15.3).
    near = {p + d for p in {pdf.origin[i] for i in pdf_left if isinstance(pdf.origin[i], int)}
            for d in (-1, 0, 1)}
    allowed = [i for i in range(len(aside.keys))
               if aside_pages[i] is None or aside_pages[i] & near]
    used, _ = _absorb(pdf_left, pdf.keys, allowed, aside.keys)
    pdf_left = [i for i in pdf_left if i not in used]
    # Text on both sides but in another order - a table read by columns, a
    # note placed elsewhere - is not text lost.
    moved_pdf, moved_stored = _absorb(pdf_left, pdf.keys, stored_left, stored.keys)
    pdf_left = [i for i in pdf_left if i not in moved_pdf]
    stored_left = [i for i in stored_left if i not in moved_stored]

    footnote_numbers = {str(n["number"]) for n in footnotes}
    # A word set letter-spaced on the page ("U S T AWA") against the same
    # word kept whole elsewhere - the title, most often.
    whole_words = set(aside.keys) | set(stored.keys)
    labels = _Labeller(pdf, stored, aside, source_lines, aside_pages)
    out: list[Difference] = []
    missing_by_page: dict[int, int] = defaultdict(int)
    excess_by_page: dict[int, int] = defaultdict(int)
    #: The same shortfall and surplus, per provision (K2.5): the provision a
    #: missing run would have continued, and the one holding a surplus run.
    missing_by_unit: dict[Any, int] = defaultdict(int)
    excess_by_unit: dict[Any, int] = defaultdict(int)
    pdf_spans: list[tuple[int, int, int]] = []
    for start, end in _runs(pdf_left):
        keys = pdf.keys[start:end]
        if start not in substituted_a and (
                not _significant(keys, footnote_numbers) or "".join(keys) in whole_words):
            continue
        # The provision the missing words would have continued - the one
        # stored just before the gap.  A sentence cut from the head of a page
        # is the end of the provision open at the foot of the one before.
        at = facing_stored.get(start, 0)
        unit_id = stored.origin[min(max(at - 1, 0), len(stored.origin) - 1)] if stored.origin else None
        pdf_kind = labels.pdf_side(start, end, at)
        if pdf_kind not in EXPLAINED_BY_DEFAULT:
            missing_by_page[pdf.origin[start]] += end - start
            missing_by_unit[unit_id] += end - start
        pdf_spans.append((len(out), start, end))
        out.append(Difference(
            unit_id=unit_id, page=pdf.origin[start], kind=pdf_kind,
            source_text=(pdf.span(max(0, start - 6), start, 80) + " ⟦" + pdf.span(start, end)
                         + "⟧ " + pdf.span(end, end + 6, 80)).strip(),
            stored_text="",
        ))
    for start, end in _runs(stored_left):
        keys = stored.keys[start:end]
        if start not in substituted_b and not _significant(keys, footnote_numbers):
            continue
        unit_id = stored.origin[start]
        at = facing_pdf.get(start, 0)
        stored_kind = labels.stored_side(start, end, at, unit_id)
        stored_page = (pdf.origin[min(at, len(pdf.origin) - 1)] if pdf.origin
                       else page_of_unit.get(unit_id, 0))
        if stored_kind not in EXPLAINED_BY_DEFAULT:
            excess_by_page[stored_page] += end - start
            excess_by_unit[unit_id] += end - start
        out.append(Difference(
            unit_id=unit_id,
            page=stored_page,
            kind=stored_kind,
            source_text=pdf.span(max(0, at - 6), at + 8, 160),
            stored_text=(stored.span(max(0, start - 6), start, 80) + " ⟦" + stored.span(start, end)
                         + "⟧ " + stored.span(end, end + 6, 80)).strip(),
        ))
    if len(out) >= _UNRELIABLE_MINIMUM and len(out) > _UNRELIABLE_DENSITY * len(stored.keys) / 1000:
        out = _by_page(out)
    else:
        # Neighbouring gaps of one kind on one page, in one provision, are one finding
        # (K15.4): words missing at three places of the same sentence are one question
        # to a person, not three cards.  Only for a file that is read well - one read
        # this badly is reported page by page instead.
        out = _merge_neighbours(out, pdf_spans, pdf)
    out.extend(encoding_errors)
    out.extend(_heading_recount(pdf_lines, rows))
    if stats is not None:
        words_by_page: dict[int, int] = defaultdict(int)
        for index, page in enumerate(pdf.origin):
            if index >= preamble_end:
                words_by_page[page] += 1
        words_by_unit: dict[Any, int] = defaultdict(int)
        for origin in stored.origin:
            words_by_unit[origin] += 1
        stats.update(pdf_words=dict(words_by_page), missing=dict(missing_by_page),
                     excess=dict(excess_by_page), stored_words=len(stored.keys),
                     pdf_lines=pdf_lines, unit_words=dict(words_by_unit),
                     unit_missing=dict(missing_by_unit), unit_excess=dict(excess_by_unit),
                     unit_pages={row["id"]: field(row, "page_from") or 0 for row in rows},
                     unit_names={row["id"]: field(row, "citation") or "" for row in rows})
    return out


def _merge_neighbours(out, spans, pdf):
    """Fold findings of one kind, page and provision that lie within `_MERGE_GAP` words."""
    drop: set[int] = set()
    merged: dict[int, tuple[int, int]] = {}
    last = None
    for index, start, end in spans:
        d = out[index]
        if (last is not None and d.stored_text == "" and d.kind not in EXPLAINED_BY_DEFAULT
                and last[3] == (d.kind, d.page, d.unit_id) and start - last[2] <= _MERGE_GAP):
            first = merged.get(last[0], (last[1], last[2]))[0]
            merged[last[0]] = (first, end)
            drop.add(index)
            last = (last[0], first, end, last[3])
            continue
        last = (index, start, end, (d.kind, d.page, d.unit_id)) if d.stored_text == "" else None
    result = []
    for index, d in enumerate(out):
        if index in drop:
            continue
        if index in merged:
            first, end = merged[index]
            d = Difference(
                unit_id=d.unit_id, page=d.page, kind=d.kind,
                source_text=(pdf.span(max(0, first - 6), first, 80) + " ⟦" + pdf.span(first, end, 300)
                             + "⟧ " + pdf.span(end, end + 6, 80)).strip(),
                stored_text="")
        result.append(d)
    return result


# --------------------------------------------------------------------------- #
# labels
# --------------------------------------------------------------------------- #


#: The running head of the old printed Dziennik Ustaw and the Kancelaria's
#: print date, as they read once spliced into a provision: "4475 Dziennik
#: Ustaw Nr 83", "Dzienni k Ustaw", "2026 09 16".
_FURNITURE_WORDS = ("dziennikustaw", "monitorpolski", "kancelariasejmu")
_PRINT_DATE = re.compile(r"\b(?:19|20)\d\d (?:0[1-9]|1[0-2]) (?:0[1-9]|[12]\d|3[01])\b")
#: How far either way, in words, the other side is searched for a leftover
#: printed in another order - a table's rows, a column read before its
#: neighbour.  About a page.
_NEARBY = 400
#: A leftover this short (in letters) is a fragment of a word rather than
#: text: "found" among the notes or at a page's edge it would prove nothing,
#: so only a word split differently (`reading_variant`) is looked for.
_FRAGMENT = 8
#: Gaps this close together (in words) are one finding (K15.4).
_MERGE_GAP = 5


class _Labeller:
    """What a leftover most likely is - the label a reviewer sees on it.

    Nothing is dropped here: every leftover is reported, and the label is only
    the program's reading of it.  Three labels are explanations
    (`diffing.EXPLAINED_BY_DEFAULT`), each resting on the words being found
    where the program keeps them; the rest describe a shape that is usually a
    reader's quirk but can hide a real loss, and wait for a verdict.
    """

    def __init__(self, pdf: _Stream, stored: _Stream, aside: _Stream,
                 source_lines: Sequence[SourceLine],
                 aside_pages: Sequence[frozenset[int] | None] = ()) -> None:
        self.pdf, self.stored = pdf, stored
        # Every word the importer's own reader saw on each page, whatever it did with
        # the line (K1.3d).  Text PDFium finds on a page that is not among them is
        # text pdfplumber never saw at all - a loss no rule of the importer caused,
        # so no other view would ever show it.
        words: dict[int, set[str]] = defaultdict(set)
        for line in source_lines:
            for key, _shown in _words(line.text or ""):
                words[line.page].add(key)
        self.page_words = words
        # Where each note word is printed (K15.3): a leftover is "in the notes" only
        # when a note stands on its page or the next one, or has no known place.
        by_page: dict[int, list[str]] = defaultdict(list)
        anywhere: list[str] = []
        for key, pages in zip(aside.keys, aside_pages or [None] * len(aside.keys)):
            if pages is None:
                anywhere.append(key)
            else:
                for page in pages:
                    by_page[page].append(key)
        self.notes_by_page = {page: "".join(keys) for page, keys in by_page.items()}
        self.notes_anywhere = "".join(anywhere)
        # Order-free: the same note "wejdzie w życie z dn. 1.07.2021 r." is
        # printed dozens of times, and the in-order pass that absorbs notes
        # pairs a copy with the wrong one often enough to leave hundreds over.
        self.notes = "".join(aside.keys)
        self.edge = _squash(" ".join(line.text for line in source_lines
                                     if line.role == "running_head"
                                     or line.kind in ("header", "footer")))
        self.signature = _squash(" ".join(line.text for line in source_lines
                                          if line.role == "signature"))
        self.expanded = {uid for line in source_lines
                         if line.role == "marker" and len(line.opened_ids or ()) >= 2
                         and _RANGE.match(line.text.strip())
                         for uid in line.opened_ids}

    def _in_notes(self, joined: str, page: Any) -> bool:
        if joined in self.notes_anywhere:
            return True
        if not isinstance(page, int):
            return joined in self.notes
        return any(joined in self.notes_by_page.get(p, "") for p in (page - 1, page, page + 1))

    def pdf_side(self, start: int, end: int, at: int) -> str:
        keys = self.pdf.keys[start:end]
        joined = "".join(keys)
        if len(joined) >= _FRAGMENT:
            if self._in_notes(joined, self.pdf.origin[start]):
                return "in_notes"
            # Only what `edge_text` would have questioned is set aside at the
            # edge unexplained - a running head that does not look like one.
            if joined in self.edge:
                # A running head sits first or last on its page, so the words
                # round it are on the page before and the page after.  Words
                # before and after it on its *own* page mean the line stands in
                # the middle of running text, whatever the importer called it
                # (K16.4) - so this no longer rests on `edge_text` alone.
                if (0 < start and end < len(self.pdf.keys)
                        and self.pdf.origin[start - 1] == self.pdf.origin[start]
                        == self.pdf.origin[end]):
                    return "edge_in_sentence"
                return "at_page_edge"
            if joined in self.signature:
                return "parser_decision"
            # A Word field error the reader cut off the line (`pdf.artefakty`)
            # is still printed in the file, so the second reading finds it;
            # the cut itself is one finding under "Poprawki parsera"
            # (`word_field_error`), and a second one here would ask twice.
            if joined in _FIELD_ERROR_KEYS:
                return "parser_decision"
        shape = self._shape(keys, joined, self.stored.keys, at)
        if shape:
            return shape
        page = self.pdf.origin[start]
        seen = self.page_words.get(page) if isinstance(page, int) else None
        words = [k for k in keys if not k.isdigit()]
        if seen and len(words) >= 3 and sum(1 for k in words if k not in seen) >= 0.6 * len(words):
            return "outside_reader"
        return "pdf_only"

    def stored_side(self, start: int, end: int, at: int, unit_id: Any) -> str:
        keys = self.stored.keys[start:end]
        joined = "".join(keys)
        if any(word in joined for word in _FURNITURE_WORDS) or _PRINT_DATE.search(" ".join(keys)):
            return "furniture_in_text"
        # "4l)–4o) (uchylone)" printed once, stored as four provisions - a
        # correction already under "Poprawki parsera" (`range_expanded`).
        if unit_id in self.expanded:
            return "parser_decision"
        return self._shape(keys, joined, self.pdf.keys, at) or "program_only"

    @staticmethod
    def _shape(keys: Sequence[str], joined: str, other: Sequence[str], at: int) -> str | None:
        if all(k.isdigit() for k in keys):
            have: dict[str, int] = defaultdict(int)
            for key in other[max(0, at - _NEARBY):at + _NEARBY]:
                have[key] += 1
            for key in keys:
                have[key] -= 1
            return "table_order" if all(n >= 0 for n in have.values()) else None
        if len(keys) <= 2 and joined in "".join(other[max(0, at - 3):at + 3]):
            return "reading_variant"
        if len(joined) >= _FRAGMENT and joined in "".join(other[max(0, at - _NEARBY):at + _NEARBY]):
            return "moved_on_page"
        return None


def _squash(text: str) -> str:
    return "".join(key for key, _ in _words(text))


_FIELD_ERROR_KEYS = _squash(" ".join(FIELD_ERRORS))


def _by_page(findings: list[Difference]) -> list[Difference]:
    """One finding per page and side, for a text the two readers do not read
    alike (`_UNRELIABLE_DENSITY`): the page to look at, with its first few
    leftovers and how many more there are.  What the program explains keeps
    its own findings - they need no looking at, and stay ticked."""
    from ..diffing import EXPLAINED_BY_DEFAULT

    grouped: dict[tuple[bool, int], list[Difference]] = defaultdict(list)
    out = []
    for finding in findings:
        if finding.kind in EXPLAINED_BY_DEFAULT:
            out.append(finding)
        else:
            grouped[(bool(finding.stored_text), finding.page)].append(finding)
    for (stored_side, page), group in sorted(grouped.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        side = "stored_text" if stored_side else "source_text"
        shown = " … ".join(getattr(f, side) for f in group[:_PAGE_EXAMPLES])
        if len(group) > _PAGE_EXAMPLES:
            shown += f" … (i {len(group) - _PAGE_EXAMPLES} więcej na tej stronie)"
        out.append(Difference(
            unit_id=group[0].unit_id, page=page, kind="scan_page",
            source_text=group[0].source_text if stored_side else shown,
            stored_text=shown if stored_side else "",
        ))
    return out


def _heading_recount(pdf_lines: Sequence[tuple[int, str]],
                     rows: Sequence[Mapping[str, Any]]) -> list[Difference]:
    """Headings PDFium finds on a line of their own, against those stored.

    The one comparison the word alignment cannot make: a heading whose words
    survive, glued onto the provision before it, aligns perfectly while the
    chapter itself is gone.  A heading printed inside a quotation - an
    act setting out another act's chapter - is on the page but not
    this act's, and is recognised by the stored wording quoting it.
    """
    printed: list[tuple[str, int]] = []
    for page, text in pdf_lines:
        m = _HEADING_LINE.match(_normalise(text))
        if m:
            # "Rozdział 1[1]" is how the Kancelaria prints 1¹; stored, it
            # normalises to "1 1".
            number = m.group(2).lower().replace("[", " ").replace("]", "")
            printed.append((f"{m.group(1).lower()} {number}", page))
            continue
        article = _ARTICLE_LINE.match(_normalise(text))
        if article:
            number = re.sub(r"\s+", "", article.group(1).lower()).replace("[", "").replace("]", "")
            printed.append((f"art. {number}", page))
    stored: list[tuple[str, Any, int]] = []
    wordings = []
    for row in rows:
        kind = _HEADING_TYPES.get(row["unit_type"])
        if kind:
            number = _normalise(field(row, "number") or "").strip().lower()
            stored.append((f"{kind} {number}".strip(), row["id"], field(row, "page_from") or 0))
        elif row["unit_type"] == "article":
            number = re.sub(r"\s+", "", _normalise(field(row, "number_raw") or field(row, "number") or "")
                            .lower()).replace("[", "").replace("]", "")
            stored.append((f"art. {number}", row["id"], field(row, "page_from") or 0))
        for name in ("intro_text", "text", "outro_text"):
            if field(row, name):
                wordings.append(re.sub(r"\s+", " ", _normalise(field(row, name)).lower()))

    def is_quoted(key: str) -> bool:
        # Inside a „…” that opened anywhere earlier in the same wording: an
        # act quotes a whole chapter - articles, heading and all -
        # under one opening mark ("dodaje się art. 14t–14zw w brzmieniu:
        # „Art. 14t. … Rozdział 1c …").
        pattern = re.compile(re.escape(key) + r"\b")
        for wording in wordings:
            for m in pattern.finditer(wording):
                before = wording[:m.start()]
                if before.count("„") > before.count("”"):
                    return True
        return False

    out: list[Difference] = []
    matcher = difflib.SequenceMatcher(None, [p[0] for p in printed], [s[0] for s in stored],
                                      autojunk=False)
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "equal":
            continue
        for key, page in printed[i1:i2]:
            if is_quoted(key):
                continue
            nearest = stored[min(j1, len(stored) - 1)][1] if stored else None
            out.append(Difference(
                unit_id=nearest, page=page, kind="heading_count",
                source_text=key, stored_text="nagłówka nie ma w programie"))
        for key, unit_id, page in stored[j1:j2]:
            out.append(Difference(
                unit_id=unit_id, page=page, kind="heading_count",
                source_text="", stored_text=f"„{key}” nie stoi w PDF-ie jako nagłówek"))
    return out
