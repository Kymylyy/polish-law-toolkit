"""Rendering of the superscript indices used in Polish unit numbers.

Kancelaria Sejmu typesets ``art. 505¹`` and ``art. 130¹ᵃ`` as raised text, which
comes out of the PDF as ``505[1]`` and ``130[1a]``.  The bracket form is kept
while the structure is being parsed - it is unambiguous and easy to match - and
turned back into real superscripts on the way into the database.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, timedelta

_SUPERSCRIPT = {
    "0": "⁰", "1": "¹", "2": "²", "3": "³", "4": "⁴",
    "5": "⁵", "6": "⁶", "7": "⁷", "8": "⁸", "9": "⁹",
    "a": "ᵃ", "b": "ᵇ", "c": "ᶜ", "d": "ᵈ", "e": "ᵉ", "f": "ᶠ", "g": "ᵍ",
    "h": "ʰ", "i": "ⁱ", "j": "ʲ", "k": "ᵏ", "l": "ˡ", "m": "ᵐ", "n": "ⁿ",
    "o": "ᵒ", "p": "ᵖ", "r": "ʳ", "s": "ˢ", "t": "ᵗ", "u": "ᵘ", "v": "ᵛ",
    "w": "ʷ", "x": "ˣ", "y": "ʸ", "z": "ᶻ",
}

SUPERSCRIPT_TO_PLAIN = {v: k for k, v in _SUPERSCRIPT.items()}

#: Every code point Unicode gives a superscript form, mapped to the one this table picks.
#: Built from the compatibility decompositions (`<super>`) so a variant nobody listed
#: here - `ᶦ`, a superscript typed in another block - still folds to the same character.
_CANONICAL_SUPERSCRIPT = {
    chr(cp): _SUPERSCRIPT[plain]
    for cp in range(0x110000)
    if unicodedata.decomposition(chr(cp)).startswith("<super>")
    and (plain := unicodedata.normalize("NFKC", chr(cp))) in _SUPERSCRIPT
}

INDEX_RE = re.compile(r"\[(\d+[a-z]{0,2})\]")


def to_superscript(value: str) -> str | None:
    """``1a`` -> ``¹ᵃ``; ``None`` when a character has no superscript form."""
    out = []
    for ch in value:
        mapped = _SUPERSCRIPT.get(ch)
        if mapped is None:  # Unicode has no superscript "q"
            return None
        out.append(mapped)
    return "".join(out)


def canonical_superscripts(text: str) -> str:
    """Spell every superscript digit and letter with its one canonical code point.

    Unicode spreads superscripts over several blocks and a few characters have more
    than one form, so the same unit number can reach us spelt differently.  A name that
    is compared or looked up has to be spelt one way: ``art. 505¹ᵃ`` always uses the
    characters of `_SUPERSCRIPT`, whichever block the source took them from.
    """
    return "".join(_CANONICAL_SUPERSCRIPT.get(ch, ch) for ch in text)


def superscript_indices(text: str) -> str:
    """Replace every ``[n]`` index in a string with its superscript form.

    Applies to unit numbers and to the cross-references that run through the
    text of an act ("o którym mowa w art. 477⁸ § 2").
    """
    if not text or "[" not in text:
        return text

    def repl(match: re.Match[str]) -> str:
        return to_superscript(match.group(1)) or match.group(0)

    return INDEX_RE.sub(repl, text)


#: Unicode has no single block of superscripts: `¹²³` live in Latin-1, `⁰⁴-⁹ⁱⁿ` in
#: Superscripts and Subscripts, `ᵃᵇᶜ…` in Phonetic Extensions and `ʰʲʳʷʸˡˢˣ` in Spacing
#: Modifier Letters.  A font that has some of those and not the others draws the rest
#: from another font, so one index reads as several type sizes and baselines.
_SUPERSCRIPT_RUN = re.compile("[" + "".join(SUPERSCRIPT_TO_PLAIN) + "]+")
_TAG = re.compile(r"(<[^>]*>)")


def superscripts_as_sup(html: str) -> str:
    """Set every run of Unicode superscripts in an HTML string as ``<sup>`` over plain characters.

    ``art. 130¹ᵃ`` becomes ``art. 130<sup>1a</sup>``: the browser or editor raises the
    plain characters itself, so every index is drawn in one face whatever the font.
    Only text between tags is touched - an attribute value (`data-name="art. 130¹ᵃ"`,
    `data-latex`) is an identifier or a formula, and rewriting it would change what it
    names.
    """
    if not html or not _SUPERSCRIPT_RUN.search(html):
        return html
    parts = _TAG.split(html)
    for at in range(0, len(parts), 2):          # even entries are the text between tags
        parts[at] = _SUPERSCRIPT_RUN.sub(
            lambda m: "<sup>" + "".join(SUPERSCRIPT_TO_PLAIN[c] for c in m.group()) + "</sup>",
            parts[at])
    return "".join(parts)


#: A text changing another act quotes the wording it inserts or substitutes between these.
OPEN_QUOTE = "„"
CLOSE_QUOTE = "”"

#: The same pair as some acts' typesetting actually sets it.  `ˮ` (U+02EE,
#: MODIFIER LETTER DOUBLE APOSTROPHE) closes a quotation in some, and `,,`
#: opens one in others - both alongside the ordinary pair.
OPEN_MARKS = ("„", ",,")
CLOSE_MARKS = ("”", "ˮ")

#: Every character that is a quotation mark to something in this package -
#: to strip off a payload, or to normalise away before two readings of one
#: sentence are compared.  Kept in one place because the two lists had drifted:
#: the stripper knew `ˮ` and not `“`, the comparison the other way round, and
#: an act that used the mark its reader had not heard of went unread.
QUOTE_CHARS = "„”“ˮ\"»«"


def quote_span_step(balance: int, text: str) -> tuple[bool, int]:
    """Advance a running „…” balance by one line, and say whether it falls inside a quotation.

    A structural quotation - new legislative wording a changing text inserts or substitutes - opens on one line and closes many lines, often many pages,
    later.  An ordinary quoted phrase ("zwanej dalej „Radą GLOBE”") opens and
    closes on the same line.  Only the first kind should be read as one
    continuous span: a line is "inside" it if the balance was still positive
    either before or after this line is folded in - never merely because the
    line happens to contain a quote mark.
    """
    # Every mark that closes, not just the ordinary one: a quotation the Sejm
    # closed with `ˮ` would otherwise never be seen to close, and the balance
    # would stay open for the rest of the act - suppressing every article
    # marker after it (see `builder.TreeBuilder._open`).
    #
    # Only the closing side is widened.  `,,` opens a quotation in some
    # typesetting, but it is also what an interleaved two-column extraction
    # makes of an ordinary list of numbers ("Nr 208,,"), and counting it as an
    # opener leaves those documents stuck open - the very failure this guards
    # against.  An unrecognised opener costs one missed citation; an
    # unrecognised closer costs every article after it.
    opens = text.count(OPEN_QUOTE)
    closes = sum(text.count(mark) for mark in CLOSE_MARKS)
    before = balance > 0
    balance = max(0, balance + opens - closes)
    after = balance > 0
    return (before or after), balance


def fold_with_brackets(text: str, balance: int, bracket: str, at_open: int
                       ) -> tuple[int, str, int, bool]:
    """Fold one line's „…” marks in order, with the bracket they may sit in.

    Kancelaria Sejmu fences a wording that is losing force in "[ ]" and one not
    yet in force in "< >", often several times on a line - `[„dokument handlowy…”]
    <„dokument zastępujący e-SAD>` in the KKS - and sometimes closes a quotation
    with the bracket instead of the mark: `e-SAD>`.  A citation opened *inside* a
    bracket cannot outlive it, so the closing bracket restores the balance to
    what it was when the bracket opened (K10.3).  Returns the new balance, the
    bracket still open, the balance it opened at, and whether this line ended a
    citation that way.

    A bracket opens at the start of a line, or after a space and in front of a
    quotation mark, a paragraph sign, a digit or "Art." - never at a raised
    index (`398[4]`), which is blanked first.
    """
    clean = INDEX_RE.sub(lambda m: " " * len(m.group(0)), text)
    # The line's own balance is what it always was - opens minus closes, one
    # subtraction per line, which is what every caller was written against.  The
    # character walk only finds where a bracket ends a citation and by how much.
    _, line_balance = quote_span_step(balance, text)
    walking, reduction = balance, 0
    ended_a_citation = False
    for position, ch in enumerate(clean):
        if ch == OPEN_QUOTE:
            walking += 1
        elif ch in CLOSE_MARKS:
            walking = max(0, walking - 1)
        elif not bracket and ch in "[<":
            before = clean[position - 1] if position else " "
            after = clean[position + 1: position + 2]
            if position == 0 or (before.isspace() and (
                    after in ("„", "§") or after.isdigit() or after.isspace()
                    or clean.startswith("Art", position + 1))):
                bracket, at_open = ch, walking
        elif bracket and ch == ("]" if bracket == "[" else ">"):
            if walking > at_open:
                reduction += walking - at_open
                walking = at_open
                ended_a_citation = True
            bracket = ""
    balance = max(0, line_balance - reduction)
    return balance, bracket, at_open, ended_a_citation


#: What a line that would open a provision or a systematisation unit looks like,
#: for telling which lines a citation held back.
_HEADER_SHAPE = re.compile(
    r"^\s*(?:Art\.\s*\d|(?:DZIAŁ|Dział|ROZDZIAŁ|Rozdział|Oddział)\s+[IVXLC\d])")


class QuoteSpan:
    """A running „…” balance over a sequence of lines, with a way out.

    Three places fold this balance and two of them decide structure with it:
    `parsing.builder.TreeBuilder` suppresses every article and systematisation
    marker while it is open, and `verify.content._check_article_recount`
    repeats the fold so it does not count articles a changing text merely quotes.  They were two hand-copied loops that had to agree line for line -
    the comments in each said so - and a third, `diffing.reading`, differed
    from both in ways nobody had written down.  One object, three callers.

    **The way out is the point.**  The balance had no upper bound and no
    reset, so a single `„` the typesetter never closed suppressed every
    article header to the end of the file.  It is not hypothetical: the consolidated text of the VAT published on 2023-07-07 opens one on page 266, inside
    the `<…>` apparatus for wording not yet in force, and closes the fragment
    with `.>` instead of `”`.  Every one of the act's remaining 145 articles,
    from art. 107 on, was read as quoted wording and filed into art. 106r.
    `text.quote_span_step`'s own comment predicted exactly this - "an
    unrecognised closer costs every article after it" - and nothing acted on
    it.

    `rule` is what decides that a line ends a citation whatever the quote
    marks say; `parsing.markers.OwnArticleColumn` is the one that exists.  It
    is injected rather than imported so this module goes on importing nothing
    from the package, which is what lets `diffing` and `verify` both use it.
    `None` gives the old behaviour exactly, which is what the callers with no
    geometry to offer get.
    """

    __slots__ = ("balance", "rule", "healed", "opened_before", "bracket",
                 "balance_at_open", "closed_by_bracket", "opened_at", "inside",
                 "held_back", "healed_runs")

    def __init__(self, rule=None) -> None:
        self.balance = 0
        self.rule = rule
        #: `(page, text)` per line that had to break a citation open on it.
        self.healed: list[tuple[int, str]] = []
        #: Whether the *previous* lines left a citation open over this one -
        #: read before this line's own marks are folded in.  This is the
        #: question the builder and the recount both ask, and asking it after
        #: the fold would put the line that opens a quotation inside it.
        self.opened_before = False
        #: The bracket a printed wording is inside right now - "[" or "<" - and
        #: how deep the citation balance stood when it opened.  A citation
        #: opened *inside* the bracket cannot outlive it (K10.3): Kancelaria
        #: Sejmu fences a whole wording in "[ ]" or "< >", so whatever the
        #: typesetting left open in there ends with the fence.
        self.bracket = ""
        self.balance_at_open = 0
        #: `(page, text)` per line whose closing bracket ended a citation.
        self.closed_by_bracket: list[tuple[int, str]] = []
        #: Where the citation now open began (K10.2): `(page, text)` of the line
        #: whose „ opened it, how many lines have gone by inside it, and which of
        #: them were shaped like a header the citation held back.  Kept so a
        #: citation that had to be broken can be shown from its first line to
        #: its last instead of only at the end.
        self.opened_at: tuple[int, str] | None = None
        self.inside = 0
        self.held_back: list[tuple[int, str]] = []
        #: One record per broken citation: where it opened, where it was broken,
        #: how many lines it spanned and the headers it suppressed (K10.1).
        self.healed_runs: list[dict] = []

    def step(self, text: str, *, page: int = 0, x0: float | None = None,
             centered: bool = False) -> bool:
        """Advance by one line; say whether it touches an open citation at all.

        The return value is `quote_span_step`'s own - open before this line or
        opened by it - which is what `diffing.reading` asks.  Callers deciding
        whether to *suppress* something read `opened_before` instead.

        An empty line is nothing at all and does not advance the balance,
        which is what `TreeBuilder.feed` already did by returning before the
        fold; keeping that here rather than at each call site is one less way
        for the three to drift.
        """
        if not text:
            self.opened_before = self.balance > 0
            return self.opened_before
        self.opened_before = self.balance > 0
        if (self.opened_before and self.rule is not None
                and self.rule(text, x0=x0, centered=centered)):
            self.balance = 0
            self.opened_before = False
            self.healed.append((page, text))
            self.healed_runs.append({"opened": self.opened_at, "broken": (page, text),
                                     "lines": self.inside, "held_back": self.held_back})
            self.opened_at, self.inside, self.held_back = None, 0, []
        if self.opened_before:
            self.inside += 1
            if _HEADER_SHAPE.match(text):
                self.held_back.append((page, text))
        before_marks = self.balance
        self.balance, self.bracket, self.balance_at_open, by_bracket = fold_with_brackets(
            text, self.balance, self.bracket, self.balance_at_open)
        if before_marks == 0 and self.balance > 0:
            self.opened_at, self.inside, self.held_back = (page, text), 0, []
        elif self.balance == 0:
            self.opened_at, self.inside, self.held_back = None, 0, []
        touching = before_marks > 0 or self.balance > 0 or by_bracket
        if by_bracket:
            self.closed_by_bracket.append((page, text))
        if self.rule is not None:
            self.rule.observe(text, x0=x0, centered=centered,
                              inside=self.opened_before)
        return touching

    @property
    def left_open(self) -> bool:
        """Whether the sequence ended with a citation still open.

        Which, after `rule` has had its say, is a document nobody can account
        for: a quotation mark opened and never balanced, and no article header
        set where this act sets its own to break it.  Worth reporting rather
        than carrying silently - see `verify.content._check_unclosed_citation`.
        """
        return self.balance > 0


def day_before(when: str) -> str:
    """The day before a date, so a version can be read as it stood *before*.

    Which is the state a change was written against: it names
    provisions of the act as it then was, not as it will be once carried out.
    """
    try:
        return (date.fromisoformat(when[:10]) - timedelta(days=1)).isoformat()
    except ValueError:
        return when
