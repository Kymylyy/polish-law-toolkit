"""Recognising Polish editorial-unit markers.

Polish legislative drafting rules (*Zasady techniki prawodawczej*) give every act
the same vocabulary of units, but each act uses only part of it and nests them to
a different depth.  A code such as the Code of Civil Procedure runs
``część -> księga -> tytuł -> dział -> rozdział -> oddział -> artykuł ->
paragraf -> punkt -> litera``, while a tax act typically goes straight from
``rozdział`` to ``artykuł -> ustęp -> punkt -> litera -> tiret``.

Numbers are not plain integers either.  A unit inserted between two existing ones
keeps its neighbour's number and adds a suffix: ``art. 24a``, ``ust. 1a``,
``pkt 1a``.  Codes instead use a superscript index - ``art. 4¹``, ``pkt 4¹`` -
which the Sejm's PDFs typeset as ``Art. 4[1].`` and ``4[1])``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..text import SUPERSCRIPT_TO_PLAIN, superscript_indices

# ------------------------------------------------------------------ unit kinds

#: rank -> the smaller the number, the higher up the hierarchy.  Opening a unit
#: closes every open unit whose rank is greater than or equal to its own.
UNIT_RANK = {
    "part": 10,          # część
    "book": 20,          # księga
    "title": 30,         # tytuł
    "division": 40,      # dział
    "chapter": 50,       # rozdział
    "subdivision": 60,   # oddział
    "article": 100,      # artykuł
    "paragraph": 110,    # paragraf (§) - subdivides an article in the codes
    "section": 120,      # ustęp
    "point": 130,        # punkt
    "letter": 140,       # litera
    "tiret": 150,        # tiret
    "double_tiret": 160,  # podwójne tiret
}

#: Indentation column a unit's own text sits in, as a step on the document's
#: indent ladder.  Used to tell a wrapped line from a *część wspólna*.
CONTENT_LEVEL = {
    "article": 0,
    "paragraph": 0,
    "section": 0,
    "point": 1,
    "letter": 2,
    "tiret": 3,
    "double_tiret": 4,
}

SYSTEMATISATION = ("part", "book", "title", "division", "chapter", "subdivision")

#: Singular Polish name and the abbreviation used when citing the unit.
UNIT_LABELS = {
    "part": ("część", "cz."),
    "book": ("księga", "ks."),
    "title": ("tytuł", "tyt."),
    "division": ("dział", "dz."),
    "chapter": ("rozdział", "rozdz."),
    "subdivision": ("oddział", "oddz."),
    "article": ("artykuł", "art."),
    "paragraph": ("paragraf", "§"),
    "section": ("ustęp", "ust."),
    "point": ("punkt", "pkt"),
    "letter": ("litera", "lit."),
    "tiret": ("tiret", "tiret"),
    "double_tiret": ("podwójne tiret", "podwójne tiret"),
    # Text that interrupts an enumeration and belongs to the provision holding
    # it, not to the item above: "– zwane także środkami trwałymi;" between
    # pkt 3 and pkt 4 of art. 16a ust. 2 of the CIT.  It has no printed marker,
    # so it is never read off a line - only a person's correction creates one -
    # and it is left out of UNIT_RANK and CONTENT_LEVEL on purpose: it neither
    # closes nor owns anything, and opening the next item simply ends it.  Its
    # number is the position of the item it follows, which is what keeps its
    # citation ("ust. 2 wrzutka po 3") stable from one version to the next.
    "interlude": ("wrzutka", "wrzutka po"),
    "annex": ("załącznik", "zał."),
    "preamble": ("preambuła", ""),
    "act": ("akt", ""),
}

# ------------------------------------------------------------------- patterns

#: The letters a unit's number may be suffixed with, in the order drafting adds
#: them.  It is not the Latin alphabet: `q` and `v` are not used, and `ł` sits
#: between `l` and `m`.  Art. 17 ust. 1 of the CIT act prints the whole run -
#: "4l) 4ł) 4m) 4n) 4o) 4p) 4pa) 4r) ... 4u) 4w) 4x) 4y) 4z)" - which is where
#: this order is read off, rather than from the alphabet.
SUFFIX_LETTERS = "abcdefghijklłmnoprstuwxyz"

# "24", "24a", "4[1]", "7aa", "130[1a]" - the bracket is a superscript index and
# may itself carry a letter, as in art. 130-1a of the Code of Civil Procedure.
# ASCII, and staying that way: no index in the corpus carries a Polish letter,
# Unicode has no superscript form for one, and a number keeping its brackets
# because it could not be raised would carry them into its URL as well.
_INDEX = r"\[\d+[a-z]{0,2}\]"

#: The suffix an inserted unit carries.  It runs through the *Polish* alphabet,
#: so ``art. 16l`` is followed by ``art. 16ł`` and only then by ``art. 16m`` -
#: which is how both tax acts number the provision on leasing depreciation,
#: ``art. 16ł`` of the CIT act and ``art. 22ł`` of the PIT act, and how their
#: ``ust. 1ł`` and ``pkt 4ł`` are numbered too.
#:
#: Only the *first* letter of the suffix may carry a diacritic.  Anything after
#: it is a second insertion, made under that letter, and those never got past
#: ``b`` in the corpus, let alone as far as ``ł``.  The restriction earns its
#: keep twice over: Polish word tails are full of these letters, so a
#: line-wrapped "(przycho-" / "dów)" taken as a litera is eighteen phantom
#: units, and the OCR of a 1964 scan reads "Art. 674." as "Art. 6ił.", which a
#: class taking a diacritic anywhere would open an article on.
_SUFFIX = r"[a-ząćęłńóśźż][a-z]{0,2}"

_NUM = rf"\d+(?:{_SUFFIX})?(?:{_INDEX})?[a-z]{{0,3}}"
_LET = rf"{_SUFFIX}(?:{_INDEX})?"

# Case matters.  An article *header* is always written "Art."; a cross-reference
# inside running text is written "art.", and a line wrapping onto one would
# otherwise open a phantom article ("... o którym mowa w \n art. 124 ust. 1").
ARTICLE_RE = re.compile(rf"^Art\.\s*(?P<num>{_NUM}(?:\s*[–—-]\s*{_NUM})?)\s*\.\s*")
PARAGRAPH_RE = re.compile(rf"^§\s*(?P<num>{_NUM})\s*\.\s*")
# An ustęp marker is a bare number, so it needs a guard against matching an
# amount ("1.000.000 zł"): what follows the dot has to be a space or - because
# the typesetting occasionally drops that space - a capital letter.
SECTION_RE = re.compile(rf"^(?P<num>{_NUM})\s*\.(?=\s|[A-ZĄĆĘŁŃÓŚŹŻ])\s*")

# A run of provisions repealed at once is printed as a range - "4h)-4j)", and
# just as often "4l-4o)" with only the closing bracket - so the points between
# the ends are never printed.  The lookahead is what keeps that branch honest:
# a range is only ever printed where the whole item is the note saying they are
# gone, so anything else backtracks to the plain single-number reading, and a
# wrapped citation breaking the line at "12-14) oraz art. 15" stays what it was.
_REPEAL_NOTE = r"(?:uchylon|pominięt|skreślon)"
_RANGE = (rf"(?:\s*\)?\s*[–—-]\s*(?P<num_to>{{num}})"
          rf"(?=\s*\)\s*\(\s*{_REPEAL_NOTE}))?")
POINT_RE = re.compile(rf"^(?P<num>{_NUM}){_RANGE.format(num=_NUM)}\s*\)\s*")
LETTER_RE = re.compile(rf"^(?P<num>{_LET}){_RANGE.format(num=_LET)}\s*\)\s*")
DOUBLE_TIRET_RE = re.compile(r"^[–—-]\s+[–—-]\s+")
TIRET_RE = re.compile(r"^[–—-]\s+")

#: Ordinal words used for część/księga ("KSIĘGA PIERWSZA").
ORDINAL_WORDS = {
    "PIERWSZA": 1, "PIERWSZY": 1, "DRUGA": 2, "DRUGI": 2, "TRZECIA": 3, "TRZECI": 3,
    "CZWARTA": 4, "CZWARTY": 4, "PIĄTA": 5, "PIĄTY": 5, "SZÓSTA": 6, "SZÓSTY": 6,
    "SIÓDMA": 7, "SIÓDMY": 7, "ÓSMA": 8, "ÓSMY": 8, "DZIEWIĄTA": 9, "DZIEWIĄTY": 9,
    "DZIESIĄTA": 10, "DZIESIĄTY": 10, "JEDENASTA": 11, "DWUNASTA": 12,
    "OGÓLNA": 0, "SZCZEGÓLNA": 0, "WSTĘPNY": 0, "OGÓLNE": 0,
}

_HEADING_WORDS = {
    "CZĘŚĆ": "part",
    "KSIĘGA": "book",
    "TYTUŁ": "title",
    "DZIAŁ": "division",
    "ROZDZIAŁ": "chapter",
    "ODDZIAŁ": "subdivision",
}
HEADING_RE = re.compile(
    # `(?!\w)` matters twice over.  Without it after the keyword, "DZIAŁ" matches
    # the opening of "działalność" and every wrapped line starting with that word
    # becomes a phantom heading.  Without it after the number, the Roman-numeral
    # branch eats the first letters of an ordinal word - "KSIĘGA DRUGA" parsed as
    # numeral "DR" followed by the title "UGA".
    r"^(?i:(?P<word>CZĘŚĆ|KSIĘGA|TYTUŁ|DZIAŁ|ROZDZIAŁ|ODDZIAŁ))(?!\w)"
    # A number carries up to three suffix letters (`Rozdział 1aa` of the
    # excise act, `DZIAŁ IVFA` of the KPC): with one allowed, the rest failed
    # the `(?!\w)` below, the number was dropped and "1aa" became the title
    # of a chapter with no number.
    r"(?:\s+(?P<num>\d+[a-z]{0,3}(?:\[\d+[a-z]{0,2}\])?|[IVXLCDM]+[A-Za-z]{0,2}"
    r"|[A-ZĄĆĘŁŃÓŚŹŻ]{2,}(?:\s+[a-z])?))?(?!\w)"
    r"\s*[.:]?\s*(?P<rest>.*)$"
)

ANNEX_RE = re.compile(
    r"^(?P<bracket>[\[<])?\s*Załącznik(?:i)?\b(?:\s*(?:nr|Nr)\s*(?P<num>\d+[a-z]?))?", re.I)


@dataclass(frozen=True, slots=True)
class Marker:
    """A recognised unit marker at the start of a line."""

    unit_type: str
    number: str          # display form, e.g. "4¹", "1a", "a"
    raw: str             # exactly as printed, e.g. "4[1]"
    length: int          # characters consumed from the line

    #: When the marker is a printed range, every number it covers - `("4h",
    #: "4i", "4j")` - the first of which is `raw`.  One unit is opened per
    #: entry, because the numbering they leave behind is dense and each of them
    #: is a provision a reader may cite.  Empty for an ordinary marker, and
    #: empty for a range too broken to enumerate: `raw` is then the range as
    #: printed and it stays a single unit, the way a range of articles does.
    numbers: tuple[str, ...] = ()

    #: The bracket the marker was printed inside of - "[" for a provision
    #: losing force, "<" for one not yet in force, "" for an ordinary one.
    #: Kancelaria Sejmu wraps the *whole* provision, marker included, so this
    #: is never part of the marker itself - a citation still reads "lit. b",
    #: never "lit. [b" - the caller folds it onto the unit's own text instead.
    prefix: str = ""


def _display_number(raw: str) -> str:
    """``4[1]`` -> ``4¹``, ``130[1a]`` -> ``130¹ᵃ``."""
    return superscript_indices(raw)


#: The figures a dział or a tytuł is numbered in, and the value of each.
_ROMAN_DIGITS = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}

#: Same shape as `_ROMAN_OR_DIGITS` below, split so the suffix of a unit
#: inserted later - "DZIAŁ IVa" - can be read off separately from the figure.
#:
#: Case-sensitive on the figures, and that is the whole point: "c" and "d" are
#: perfectly good Roman figures in the wrong case, so a case-insensitive class
#: reads "DZIAŁ IIIc" as the figures IIIC and puts dział III after dział C.
_ROMAN_NUMBER_RE = re.compile(r"^(?P<num>[IVXLCDM]+)(?P<suffix>[A-Za-z]{0,2})$")


def _roman_value(numeral: str) -> int:
    """``IX`` -> 9.  A figure standing before a larger one is subtracted."""
    values = [_ROMAN_DIGITS[ch] for ch in numeral.upper()]
    return sum(-v if v < nxt else v for v, nxt in zip(values, values[1:] + [0]))


def _roman_numeral(value: int) -> str:
    """The canonical figures of a number: 4 -> ``IV``, 100 -> ``C``."""
    out = ""
    for amount, figures in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"),
                            (90, "XC"), (50, "L"), (40, "XL"), (10, "X"), (9, "IX"),
                            (5, "V"), (4, "IV"), (1, "I")):
        while value >= amount:
            out += figures
            value -= amount
    return out


def _systematisation_number(raw: str) -> tuple[int, str] | None:
    """``IV`` -> ``(4, "")``, ``PIERWSZA a`` -> ``(1, "pierwszaa")``, else ``None``.

    Neither of the two numberings a systematisation unit uses sorts
    alphabetically: "IX" belongs after "V", and "PIERWSZA" before "DRUGA".  The
    word is kept in the letter field rather than dropped, so that two heads
    sharing a value - CZĘŚĆ OGÓLNA and CZĘŚĆ SZCZEGÓLNA are both 0 in
    `ORDINAL_WORDS` - still have an order instead of tying.

    The word is tried first.  No entry of `ORDINAL_WORDS` is spelled out of
    Roman figures alone, but reading it first keeps that from mattering if one
    ever is.
    """
    word, _, suffix = raw.partition(" ")
    value = ORDINAL_WORDS.get(word.upper())
    if value is not None:
        return value, (word + suffix.strip()).lower()
    figures = _ROMAN_NUMBER_RE.match(raw)
    if figures:
        numeral, suffix = figures.group("num"), figures.group("suffix")
        # "IIC" is not the figures of any number - 100 is written C - so it is
        # dział II with the suffix C that an inserted unit carries.  Read as
        # figures it sorted after dział III and every such neighbour pair
        # looked like numbering going backwards.
        while len(numeral) > 1 and _roman_numeral(_roman_value(numeral)) != numeral.upper():
            numeral, suffix = numeral[:-1], numeral[-1] + suffix
        return _roman_value(numeral), suffix.lower()
    return None


#: The letters an enumeration runs through, in order.  Not the Latin alphabet:
#: Polish drafting uses neither q nor v, so `pkt 4p` is followed by `pkt 4r` and
#: `pkt 4u` by `pkt 4w`.  Art. 17 ust. 1 of the CIT act runs them out in full -
#: 4a … 4p, 4pa, 4r … 4u, 4w, 4x, 4y, 4z - and neither letter occurs anywhere in
#: the corpus, while their neighbours occur in the hundreds.
ALPHABET = "abcdefghijklmnoprstuwxyz"


def letter_index(letters: str) -> int | None:
    """Where a suffix sits in that alphabet: "" -> 0, a -> 1, p -> 16, r -> 17.

    `None` for anything the numbering does not use, which is then left alone
    rather than guessed at.
    """
    value = 0
    for char in letters:
        position = ALPHABET.find(char)
        if position < 0:
            return None
        value = value * len(ALPHABET) + position + 1
    return value


#: How a Polish letter compares against the ASCII ones around it.  Its own code
#: point is no help - `ł` is U+0142, past the whole alphabet, so a key that took
#: the letter as written would sort `art. 16ł` after `art. 16z` instead of
#: between `art. 16l` and `art. 16m`.
#:
#: Each one is written instead as the letter it is drawn over, followed by a
#: character no suffix can contain and every letter sorts before.  That places
#: it exactly where the alphabet does: after its base letter and after
#: everything inserted under that letter, and before the next letter.  `ź` and
#: `ż` share the base `z` and are told apart by which mark follows.  Every
#: all-ASCII key comes out byte for byte what it was.
_POLISH_LETTERS = str.maketrans({
    "ą": "a{", "ć": "c{", "ę": "e{", "ł": "l{", "ń": "n{",
    "ó": "o{", "ś": "s{", "ź": "z{", "ż": "z}",
})


def number_sort_key(unit_type: str, raw: str) -> str:
    """A lexicographically sortable key that respects legal numbering.

    Three conventions are in play and they disagree:

    * a suffix on a numbered unit sorts *alphabetically*, because an article
      inserted between ``art. 112a`` and ``art. 112b`` is numbered ``112aa`` -
      so ``112a < 112aa < 112b``;
    * a *litera* is read the same way, its first character standing in for the
      base a numbered unit spells out in figures - ``c < ca < cb < d``.  That is
      an insertion, and it is what the corpus prints without exception: every
      one of the 207 enumerations carrying a two-character litera is of this
      shape, and none of them runs past ``n``.  The rival reading, where ``aa``
      is the litera after ``z`` because the alphabet ran out, shares its
      spelling exactly and so cannot live in the same order; :func:`follows`
      is where it is honoured instead;
    * a systematisation unit is numbered in Roman figures or spelled out, and
      neither reads as letters: ``DZIAŁ V < DZIAŁ IX``, ``KSIĘGA PIERWSZA <
      KSIĘGA DRUGA``.

    A superscript index is the finest step of all: ``art. 4 < 4¹ < 4² < art. 5``.
    """
    raw = raw or ""
    base_m = re.match(r"^(\d+)", raw)
    base = int(base_m.group(1)) if base_m else 0
    idx_m = re.search(r"\[(\d+)([a-z]{0,2})\]", raw)
    index = int(idx_m.group(1)) if idx_m else 0
    index_letters = idx_m.group(2) if idx_m else ""
    letters = "".join(
        re.findall(r"[a-zA-ZąćęłńóśźżĄĆĘŁŃÓŚŹŻ]+", re.sub(_INDEX, "", raw))
    ).lower().translate(_POLISH_LETTERS)
    if unit_type == "letter" and not base_m:
        base = letter_index(letters[:1]) or 0
        letters = letters[1:]
    if unit_type in SYSTEMATISATION and not base_m:
        # Only here: "i", "v", "x" and "ix" are perfectly good Roman figures,
        # and a litera numbered with one must go on sorting as a letter.
        numbered = _systematisation_number(raw)
        if numbered is not None:
            base, letters = numbered
    # A space pads shorter suffixes and sorts before any letter, so "" < "a" < "aa" < "b".
    return f"{base:06d}|{letters:<10}|{index:03d}|{index_letters:<2}"


#: A bound of a printed range, split into its number and its suffix letters.
#: Anything else - a superscript index above all, as in the Code of Civil
#: Procedure's "479[88a]-479[88j])" - is not a range this can enumerate.
_RANGE_BOUND = re.compile(r"^(\d+)([a-ząćęłńóśźż]*)$")

#: No enumeration printed as a range runs longer than this.  The cap is what
#: keeps a misread line - a wrapped citation, a span of years - from minting
#: dozens of provisions nobody ever wrote.
MAX_RANGE = 60


def expand_range(lo: str, hi: str) -> list[str] | None:
    """Every number a range printed as ``lo-hi`` covers, ends included.

    A consolidated text collapses a run of repealed provisions onto one line -
    ``4h)-4j) (uchylone),`` - so the numbers in between are never printed.  They
    are still provisions, and the numbering they leave behind is dense, so they
    are reconstructed here rather than left as a gap.

    Returns ``None`` where the range cannot be read with certainty, which is the
    caller's signal to keep it as a single unit rather than invent items: a
    bound carrying a superscript index, a multi-letter suffix, bounds that do
    not climb, or a span longer than `MAX_RANGE`.
    """
    lo, hi = lo or "", hi or ""
    if len(lo) == len(hi) == 1 and lo in SUFFIX_LETTERS and hi in SUFFIX_LETTERS:
        # A litera is numbered by the letter alone: "a)-c)" is a, b, c.  Only
        # the single letters run in a sequence this can follow; `z` is followed
        # by `aa`, and where a range crosses that step it is left whole.  The
        # lengths are checked because `in` on a string is a substring test, and
        # "ab" really is a substring of the sequence.
        start, stop = SUFFIX_LETTERS.index(lo), SUFFIX_LETTERS.index(hi)
        if not 0 <= start < stop or stop - start >= MAX_RANGE:
            return None
        return list(SUFFIX_LETTERS[start:stop + 1])

    low, high = _RANGE_BOUND.match(lo), _RANGE_BOUND.match(hi)
    if not (low and high):
        return None
    lo_base, lo_suffix = low.groups()
    hi_base, hi_suffix = high.groups()

    if lo_base != hi_base:
        # "7-13": a plain run of numbers.  A suffix on either end would mean the
        # range crosses from one number's letters into another's, and where it
        # starts and stops is then a guess.
        if lo_suffix or hi_suffix:
            return None
        first, last = int(lo_base), int(hi_base)
        if not 0 < last - first < MAX_RANGE:
            return None
        return [str(n) for n in range(first, last + 1)]

    # One number's letters: "4h-4j", and "6-6b" where the run opens on the bare
    # number before its first suffixed sibling.
    if len(lo_suffix) > 1 or len(hi_suffix) != 1:
        return None
    stop = SUFFIX_LETTERS.find(hi_suffix)
    start = SUFFIX_LETTERS.find(lo_suffix) if lo_suffix else 0
    if stop < 0 or start < 0 or stop <= (start if lo_suffix else -1):
        return None
    numbers = [] if lo_suffix else [lo_base]
    numbers += [f"{lo_base}{letter}" for letter in SUFFIX_LETTERS[start:stop + 1]]
    return numbers if len(numbers) <= MAX_RANGE else None


class OwnArticleColumn:
    """Learns where this document sets its own article headers, and uses it
    to tell one from an article it merely quotes.

    The signal is geometric and it is clean.  A text changing another act that quotes wording
    for it indents what it quotes: in the tekst ujednolicony of
    DU/2024/1685 the act's own 164 article headers sit at x0 = 96.5 and the 47
    it quotes into the Ordynacja podatkowa sit at 121.9 and 145.8.  In the
    consolidated text of the VAT published on 2023-07-07 - where a citation
    opened on page 266 and never closed - all 371 headers sit at 96.5, the 226
    the parser opened and the 145 it then suppressed alike.  So a header in
    the column this document has already used for its own articles is this
    act's own, whatever a quote mark opened pages earlier says.

    **Learned from the document, never assumed.**  There is no such thing as
    the column: the Kancelaria's modern setting indents the header one step
    from the text, the older consolidations centre it (x0 around 240), and an
    `O` rendition of a 1960s journal sets two columns whose headers sit
    anywhere between 39 and 79.  A constant would be right for one regime and
    wrong for the rest, so this counts what it sees.

    Only headers seen *outside* a citation teach it, which is what keeps a
    quoted one from voting for its own column; and a column has to carry
    `SHARE` of everything seen before it counts, so the single quoted header
    that opens a citation - and is therefore read before the citation is open
    - cannot establish one on its own.

    The cost is stated rather than discovered: an act that quotes another
    act's articles in its own header column, without a quotation mark opening
    on a line of its own, will have those read as its own.  That is a handful
    of phantom articles, caught by `article_order` and by
    `verify.history.articles_lost`; the alternative is what this replaces,
    which is losing the back half of a statute in silence.
    """

    #: How many of its own headers a document has to show before the rule
    #: will break a citation on one.  Three is deliberately more than the
    #: fixtures that quote articles ever reach before their quotation opens,
    #: so a document too small to have taught this rule anything reads
    #: exactly as it did before.
    MIN_HEADERS = 3
    #: What share of the headers seen a column must hold to count as one this
    #: document uses.  Low, because a two-column journal page splits its
    #: headers between two genuine columns.
    SHARE = 0.2
    #: How far from a learned column a header may sit and still be in it.
    #: Glyph positions wobble by fractions of a point between pages.
    TOLERANCE = 2.0

    __slots__ = ("_columns", "_centred", "_seen")

    def __init__(self) -> None:
        self._columns: dict[int, int] = {}
        self._centred = 0
        self._seen = 0

    def observe(self, text: str, *, x0: float | None, centered: bool,
                inside: bool) -> None:
        """Count a header this document set itself, if that is what this is."""
        if inside or x0 is None or not ARTICLE_RE.match(text):
            return
        self._seen += 1
        self._columns[round(x0)] = self._columns.get(round(x0), 0) + 1
        if centered:
            self._centred += 1

    def __call__(self, text: str, *, x0: float | None, centered: bool) -> bool:
        """Whether this line is an article header of *this* act, and so ends
        any citation still open over it."""
        if self._seen < self.MIN_HEADERS or not ARTICLE_RE.match(text):
            return False
        if self._centred * 2 >= self._seen:
            # A setting that centres its headers says so far more reliably
            # than x0 does: centring is measured against the page, so it
            # survives the column shifting that `_order_columns` applies.
            return centered
        if x0 is None:
            return False
        floor = self._seen * self.SHARE
        return any(count >= floor and abs(x0 - column) <= self.TOLERANCE
                   for column, count in self._columns.items())


#: A designation the typesetting printed as a range and the parser stored under
#: that printing - `Art. 29-36`, one row in `units` standing for eight
#: provisions.  Anchored at both ends, because this reads a stored designation
#: rather than the head of a line.
_STORED_RANGE = re.compile(rf"^\s*(?P<lo>{_NUM})\s*[–—-]\s*(?P<hi>{_NUM})\s*$")


def covered_numbers(number: str) -> tuple[str, ...]:
    """Every provision a stored designation stands for, itself included.

    A consolidated text collapses a run of repealed provisions onto one line
    and the parser stores it under the printing, so `art. 29-36` is a single
    row while the next consolidated text may set the same eight articles apart
    and store eight of them.  Comparing two versions' designations without
    this reads that difference in typesetting as seven articles lost and one
    gained - which is the false alarm the PIT already carries, where the 2000
    consolidation prints `art. 27c-27e` and the 2010 one prints `27c`, `27d`
    and `27e`.

    Falls back to the designation itself wherever the range cannot be read
    with certainty - `expand_range` refuses a bound carrying a superscript
    index, a multi-letter suffix, bounds that do not climb, or a span longer
    than `MAX_RANGE` - so the result is always the full set of what this row
    accounts for, never an invented one.
    """
    match = _STORED_RANGE.match(number or "")
    if match is None:
        return (number,)
    covered = expand_range(match.group("lo"), match.group("hi"))
    return tuple(covered) if covered else (number,)


def follows(unit_type: str, previous: str, following: str) -> bool:
    """May `following` legally come after `previous` in one enumeration?

    Almost always this is just :func:`number_sort_key` moving forward.  The
    exception is the one thing that key cannot carry: a litera spelled `aa` is
    both the litera inserted after `a` and the litera after `z` where the
    alphabet ran out, and the two want opposite places in the same order.  What
    tells them apart is not the spelling but the *position* - `aa` after `a` is
    an insertion, `aa` after `z` is a continuation - so it is settled here,
    where the neighbour is known, rather than in a key that never sees one.

    The key itself reads the insertion, because that is what the corpus prints;
    this adds the continuation back on top of it.
    """
    if number_sort_key(unit_type, following) > number_sort_key(unit_type, previous):
        return True
    if unit_type != "letter":
        return False
    # The alphabet ran out: only from its very last letter, and only onto a
    # two-or-more-character one, which is the only shape that reading has.
    return (letter_index(previous or "") == len(ALPHABET)
            and len(following or "") > 1)


_ROMAN_OR_DIGITS = re.compile(r"^([IVXLCDM]+[A-Za-z]{0,2}|\d+[a-z]{0,3}(?:\[\d+[a-z]{0,2}\])?)$", re.I)
_ORDINAL_WORD = re.compile(r"^([A-ZĄĆĘŁŃÓŚŹŻ]{2,})(?:\s+[a-z])?$")


def _is_unit_number(num: str) -> bool:
    """Is this token the unit's number, or the first word of its title?

    Numbers come in three shapes: Arabic (`1a`), Roman (`IIIA`, `Va`) and - for
    a część or a księga - spelled out (`PIERWSZA`).  Any of them may carry the
    suffix letter of a unit inserted later, as in `KSIĘGA PIERWSZA a`.
    """
    if _ROMAN_OR_DIGITS.match(num):
        return True
    m = _ORDINAL_WORD.match(num)
    return bool(m and m.group(1).upper() in ORDINAL_WORDS)


def match_heading(text: str) -> tuple[str, str, str] | None:
    """Match a systematisation heading line: ``(unit_type, number, trailing)``."""
    m = HEADING_RE.match(text.strip())
    if not m:
        return None
    unit_type = _HEADING_WORDS[m.group("word").upper()]
    num = re.sub(r"\s+", " ", (m.group("num") or "").strip())
    rest = (m.group("rest") or "").strip()
    if num and not _is_unit_number(num):
        # e.g. "DZIAŁ PRZEPISY" - the word after the keyword is the title.
        rest = f"{num} {rest}".strip()
        num = ""
    return unit_type, _display_number(num), rest


def _ranged_marker(unit_type: str, m: re.Match) -> Marker:
    """A punkt or litera marker, one unit or a whole printed range of them."""
    raw = m.group("num")
    upper = m.group("num_to")
    if not upper:
        return Marker(unit_type, _display_number(raw), raw, m.end())
    covered = expand_range(raw, upper)
    if covered is None:
        # The ends do not describe a run this can enumerate, so the range is
        # kept whole rather than guessed at - exactly what `Art. 139-145.` does.
        printed = f"{raw}–{upper}"
        return Marker(unit_type, _display_number(printed), printed, m.end())
    return Marker(unit_type, _display_number(raw), raw, m.end(), tuple(covered))


def match_marker(text: str, *, allow_section: bool, allow_letter: bool) -> Marker | None:
    """Match the first editorial-unit marker on a line, if any.

    ``allow_section`` and ``allow_letter`` let the caller suppress readings that
    would be ambiguous in the current context - a bare ``1.`` is an *ustęp* only
    where an ustęp may start, and ``a)`` is a *litera* only inside a punkt.
    """
    for unit_type, pattern in (("article", ARTICLE_RE), ("paragraph", PARAGRAPH_RE)):
        m = pattern.match(text)
        if m:
            raw = m.group("num")
            return Marker(unit_type, _display_number(raw), raw, m.end())

    if (m := DOUBLE_TIRET_RE.match(text)):
        return Marker("double_tiret", "", "", m.end())
    if (m := TIRET_RE.match(text)):
        return Marker("tiret", "", "", m.end())

    if (m := POINT_RE.match(text)):
        return _ranged_marker("point", m)
    if allow_letter and (m := LETTER_RE.match(text)):
        return _ranged_marker("letter", m)
    if allow_section and (m := SECTION_RE.match(text)):
        raw = m.group("num")
        return Marker("section", _display_number(raw), raw, m.end())
    return None


#: What a typed marker's number may look like: a litera is spelled with
#: letters, everything else with figures (Arabic or Roman), either of
#: which may carry a superscript index and an inserted unit's suffix.
_NAMED_NUMBER = {
    False: re.compile(rf"(?:{_NUM}|[IVXLCDM]+[A-Za-z]?)", re.IGNORECASE),
    True: re.compile(_LET),
}

def marker_named(value: str) -> Marker | None:
    """A marker a person typed, e.g. ``pkt 2`` or ``ust. 1k``, as a Marker.

    The inverse of :func:`citation_fragment`, and the one way an operator can
    tell the parser that a line opens a unit it did not see.  Deliberately
    accepts only one step - a marker opens *one* unit, and a citation naming a
    whole path ("art. 15 ust. 1k pkt 2") is answering a different question, so
    it is turned down here rather than guessed at.

    The keyword is matched case-insensitively and with its full stop optional,
    because a reviewer types "lit b" as readily as "lit. b"; the *number* keeps
    the case it was given, because a rozdział is numbered in Roman figures and
    "IVa" lowercased is not a number this act has.

    `length` is zero: nothing is consumed from the line, because the operator
    is saying what the line opens, not where its text begins.
    """
    wanted = " ".join((value or "").split()).strip()
    if not wanted:
        return None
    for unit_type, (name, abbrev) in UNIT_LABELS.items():
        # Annexes, interludes and the like have a label but no rank: the
        # builder cannot open one from a marker (UNIT_RANK is how it places a
        # unit), so naming one is "not a marker", not a crash at the next parse.
        if unit_type not in UNIT_RANK:
            continue
        for form in (abbrev, name):
            head = (form or "").rstrip(".")
            if not head or not wanted.lower().startswith(head.lower()):
                continue
            raw = wanted[len(head):].lstrip(". ").strip()
            if not raw:
                if unit_type in ("tiret", "double_tiret"):
                    return Marker(unit_type, "", "", 0)
                continue
            if not _NAMED_NUMBER[unit_type == "letter"].fullmatch(raw):
                continue
            return Marker(unit_type, _display_number(raw), raw, 0)
    return None

def steps_named(value: str) -> list[Marker]:
    """A whole citation a person typed, step by step.

    ``art. 15 ust. 1k pkt 2`` becomes the three markers it names, in order, so
    a correction pointing a line at a provision can be matched against the
    units the builder actually has open.  Returns nothing where any step fails
    to read - a citation understood in part is worse than one refused, because
    the part that read is enough to look convincing.
    """
    words = " ".join((value or "").split()).split(" ")
    steps: list[Marker] = []
    index = 0
    while index < len(words):
        for width in (2, 1):
            marker = marker_named(" ".join(words[index:index + width]))
            if marker is not None:
                steps.append(marker)
                index += width
                break
        else:
            return []
    return steps


def citation_fragment(unit_type: str, number: str, ordinal: int | None = None) -> str:
    """Render one step of a citation path, e.g. ``art. 24a`` or ``lit. a``."""
    _, abbrev = UNIT_LABELS.get(unit_type, (unit_type, unit_type))
    if unit_type in ("tiret", "double_tiret"):
        return f"{abbrev} {ordinal}" if ordinal else abbrev
    if unit_type == "paragraph":
        return f"§ {number}"
    if not number:
        return abbrev
    return f"{abbrev} {number}"


def _slug_number(number: str) -> str:
    """``4¹`` -> ``4-1``, ``130¹ᵃ`` -> ``130-1a`` - safe inside a URL path."""
    out: list[str] = []
    in_index = False
    for ch in number:
        plain = SUPERSCRIPT_TO_PLAIN.get(ch)
        if plain is None:
            out.append(ch)
            in_index = False
        else:
            if not in_index:
                out.append("-")
                in_index = True
            out.append(plain)
    return re.sub(r"\s+", "-", "".join(out))


def slug_fragment(unit_type: str, number: str, ordinal: int | None = None) -> str:
    """URL-safe form of one citation step, e.g. ``art_24a``, ``pkt_4-1``."""
    short = {
        "part": "cz", "book": "ks", "title": "tyt", "division": "dz",
        "chapter": "rozdz", "subdivision": "oddz", "article": "art",
        "paragraph": "par", "section": "ust", "point": "pkt", "letter": "lit",
        "tiret": "tiret", "double_tiret": "podtiret", "interlude": "wrzutka",
        "annex": "zal",
        "preamble": "preambula",
    }.get(unit_type, unit_type)
    if not number:
        return f"{short}_{ordinal}" if ordinal else short
    return f"{short}_{_slug_number(number)}"
