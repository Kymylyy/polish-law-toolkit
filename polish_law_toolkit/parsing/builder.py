"""Build the editorial-unit tree from the classified lines of an act's PDF.

The parser leans on two signals at once:

**The marker** at the start of a line (``Art. 24a.``, ``§ 3.``, ``1a.``, ``2)``,
``b)``, ``–``) says *what kind* of unit may start there.

**The indentation** says *where it belongs*.  Kancelaria Sejmu sets every level
of nesting one step further right, and - crucially - a unit's own text always
returns to a fixed column.  A line that starts at a column *shallower* than the
unit currently open therefore closes that unit and continues its parent: that is
exactly the *część wspólna*, the text that follows an enumeration and applies to
all of its items.

Neither signal is sufficient alone.  A line opening with a dash may be a *tiret*
or an ordinary sentence broken across lines; a line opening with ``a)`` may be a
*litera* or the tail of a citation.  Four guards resolve those cases:

* a marker is only accepted at the indentation its level implies;
* enumerations are homogeneous, so a new child must match the type of the
  children its parent already has;
* numbering only ever moves forward, so ``a)`` after ``c)`` is not a litera;
* an ustęp opens a sentence, so a bare number followed by a lowercase word is
  an ordinal the line broke before - *w terminie do końca 18. miesiąca* - and
  no marker at all.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

from ..pdf.layout import PdfDocument, PdfLine, join_wrapped
from ..pdf.model import ANNEX_HEADING_X0
from ..corrections import (ANNEX_LINE, AS_HEADING, AS_TEXT, NO_ENUMERATION,
                           NO_HEADING_HERE, NOT_OPEN_HERE, OPENS_A_UNIT, READ, SKIP, SKIPPED_LINE,
                           UNREADABLE_MARKER, apply_wording)
from ..text import QuoteSpan, quote_span_step, superscript_indices
from .markers import (
    ANNEX_RE,
    CONTENT_LEVEL,
    UNIT_RANK,
    Marker,
    OwnArticleColumn,
    follows,
    marker_named,
    match_heading,
    match_marker,
    steps_named,
)
from .model import LineAssignment, ParseResult, Unit
from .tables import read_grid, read_table, ruled_tables, table_runs

#: Which unit types may legally open on the same line, in this order.
INLINE_CHAIN = {
    "article": ("paragraph", "section", "point"),
    "paragraph": ("section", "point"),
    "section": ("point",),
    "point": ("letter",),
    "letter": ("tiret",),
    "tiret": ("double_tiret",),
}

HANGING = ("point", "letter", "tiret", "double_tiret")

#: What each basic unit may contain.  Drafting rules forbid a unit from nesting
#: inside one of its own kind, which is what stops a wrapped line such as
#: "... o których mowa w lit. \n a) i b)" from opening a litera inside a litera.
ALLOWED_CHILD = {
    "article": {"paragraph", "section", "point", "letter", "tiret"},
    "paragraph": {"section", "point", "letter", "tiret"},
    "section": {"point", "letter", "tiret"},
    "point": {"letter", "tiret", "double_tiret"},
    "letter": {"tiret", "double_tiret"},
    "tiret": {"double_tiret"},
    "double_tiret": set(),
}



@dataclass(slots=True)
class _Ladder:
    """Maps a line's left edge onto a nesting depth."""

    columns: list[float]
    #: Where a unit's text is indented *from* its marker, every continuation
    #: falls between its own level's column and the next one down.  Rounding to
    #: the nearest column then depends on which it happens to sit closer to: a
    #: litera at x=106 wrapping to x=120 lands nearer 106 than the next column
    #: at 136 only by two points, and its continuation is handed to the punkt
    #: above it as a *część wspólna*.  Rounding up instead names the level whose
    #: content column it is, which is what it always is.
    round_up: bool = False

    def level(self, x0: float) -> int:
        if not self.columns:
            return 0
        if self.round_up:
            for i, col in enumerate(self.columns):
                if x0 <= col + 1:
                    return i
        best, best_d = 0, abs(x0 - self.columns[0])
        for i, col in enumerate(self.columns):
            d = abs(x0 - col)
            if d < best_d:
                best, best_d = i, d
        if x0 > self.columns[-1] + 8 and len(self.columns) > 1:
            step = (self.columns[-1] - self.columns[0]) / (len(self.columns) - 1)
            if step > 4:
                return len(self.columns) - 1 + round((x0 - self.columns[-1]) / step)
        return best


#: A line ending mid-word, the hyphen carrying the rest onto the next line.
#: Whatever follows is the tail of that word, so it cannot be opening a unit:
#: `(know-` / `how)` is one word, not the start of a lettered item.
MID_WORD_BREAK = re.compile(r"[0-9A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż]-$")

#: How a provision begins once its number is read off: a capital letter, the
#: "(" of "(uchylony)", or the „…” / […] / <…> marks a tekst ujednolicony sets
#: a quoted or a rival wording in.
#:
#: A Polish ordinal is written exactly like an ustęp number - "w terminie do
#: końca 18. miesiąca", "do końca 25. dnia" - so when the line wraps just
#: before one, the case of the next word is the only thing telling an ordinal
#: from a marker.  Nothing else can: the indentation is that of a continuation
#: either way in some texts, and 18 follows 1 perfectly well for the
#: monotonic-numbering guard.  See `_consume_markers`, which applies this only
#: to a bare number *opening* a line.
OPENS_A_PROVISION = re.compile(r"^[A-ZĄĆĘŁŃÓŚŹŻ(\[„<]")

#: The line that introduces a formula's variable glossary: "gdzie:" ("where:")
#: on a line of its own.  Distinctive specifically because it is the *entire*
#: stripped line - "gdzie:" appearing mid-sentence in running prose is not this.
GLOSSARY_CUE_RE = re.compile(r"^gdzie\s*:$")

#: The line that introduces a formula's legend of symbols, in any of the words drafting
#: uses for it: "gdzie:", "w którym poszczególne symbole oznaczają:", "przy czym:".  A
#: cue of its own is not enough to read what follows as a legend: it must stand right
#: after a formula (`TreeBuilder._after_formula`) and the lines after it must have the
#: shape of an entry (`LEGEND_ENTRY_RE`).
LEGEND_CUE_RE = re.compile(r"^(?:gdzie|w którym|przy czym)\b[^.;]*:\s*$", re.I)

#: One entry of a formula's legend: the symbol, a dash, what it stands for ("Z – kwotę
#: zwracanej częściowo akcyzy").  The symbol is short and has no spaces in it.
LEGEND_ENTRY_RE = re.compile(r"^\S{1,8}\s+[–—-]\s+\S")

#: How far, in points, a line must stand to the right of an entry's own start to be the
#: rest of that entry's sentence: the legend is set with the explanation hanging at a
#: column of its own, while the next entry or the next paragraph starts at the symbol's.
LEGEND_HANG = 5.0

#: What a consolidated text prints where a provision has been repealed, in
#: every gender and in the plural a repealed *range* is written in.  Reading it
#: is the only way the parser can know: a PDF carries no status of its own, and
#: an act that prints "(uchylony)" is saying exactly that.  `(pominięty)` is
#: deliberately not here - a provision omitted from this consolidated text has
#: not been repealed, it is simply not reprinted.
REPEALED_RE = re.compile(r"^\(\s*(?:uchylon|skreślon)\w*\s*\)", re.I)

#: The signature an act is published under - "Prezydent Rzeczypospolitej
#: Polskiej: A. Duda", or in an act of the PRL the chairman and secretary of
#: the Council of State.  Printed right after the last article in an O or I
#: rendition, and read as the last words of it: art. 164 of the GloBE act
#: ended "…z dniem następującym po dniu ogłoszenia. Prezydent Rzeczypospolitej
#: Polskiej: A. Duda".  Anchored at both ends, a name and nothing more after
#: the colon, so a provision about the President is never taken for one.
SIGNATURE_RE = re.compile(
    r"^(?:Prezydent\s+Rzeczypospolitej\s+Polskiej|Przewodniczący\s+Rady\s+Państwa"
    r"|Sekretarz\s+Rady\s+Państwa|Marszałek\s+Sejmu|Prezes\s+Rady\s+Ministrów"
    # A regulation is signed by whoever issued it - `Minister Finansów: wz. T.
    # Robaczyński`, `Minister Finansów, Funduszy i Polityki Regionalnej: T.
    # Kościński` - and, signed on the minister's behalf, `wz.` or `z up.`
    # stands between the colon and the name.  Without these the signature was
    # the last words of the last `§`.
    r"|(?:Minister|Prezes|Szef|Przewodniczący|Wojewoda|Główny|Generalny|Komendant|Dyrektor"
    r"|Naczelnik|Rzecznik|Kierownik|Wicepremier|Wiceprezes)\b[^:]{0,120})"
    r"\s*:\s*(?:(?:wz\.|z\s+up\.|p\.o\.)\s*)?"
    r"(?:[A-ZĄĆĘŁŃÓŚŹŻ]\.\s*)+[A-ZĄĆĘŁŃÓŚŹŻ][\w-]+\s*$")

#: Kancelaria Sejmu wraps a provision whose wording is losing force in "[ ]",
#: and one taking effect later in "< >" - the *whole* provision, marker
#: included, so the bracket sits in front of "b)", not in front of the words
#: after it.  `match_marker` never sees past it: every pattern is anchored at
#: the start of the line, so a bracket there reads as ordinary text and the
#: provision it opens is swallowed by whatever unit was already open.
_LOSING_OR_GAINING_FORCE = "[<"

#: A line that is nothing but a marker: "§ 5.", "2a.", "3)".
_LONE_MARKER = re.compile(r"^(?:§\s*\d+[a-zł]*\.|\d+[a-zł]*\.|\d+[a-zł]*\)|[a-zł]\))\s*$")

#: A line that stops on the word of a reference, before its number.
_ENDS_ON_A_BARE_REFERENCE = re.compile(r"(?:\b(?:art|ust|pkt|lit|poz|nr)\.?|§)\s*$", re.I)

#: A line that opens with a number or a letter marker - what completes it.
_OPENS_WITH_A_NUMBER = re.compile(r"^(?:§\s*)?(?:\d+[a-zł]*(?:[.)]|\s|$)|[a-zł]\))")

#: A bare footnote mark: "1)".
_LONE_FOOTNOTE_MARK = re.compile(r"^\d{1,3}\)$")

#: A line that ended its sentence or its item.
_CLOSES_A_SENTENCE = re.compile(r"[;:.,]\s*$")

#: The words a reference is introduced by, ending a line before the number the
#: reference wants: "…wszczęta, z zastrzeżeniem" / "§ 2." (art. 282a of the
#: Ordynacja).  Only what always takes a provision after it - "w" and "z" alone
#: would read ordinary prose as a reference.
_ENDS_ON_A_REFERENCE_PHRASE = re.compile(
    r"(?:\bz\s+zastrzeżeniem|\bzgodnie\s+z|\bo\s+których\s+mowa\s+w|\bo\s+którym\s+mowa\s+w"
    r"|\bw\s+rozumieniu|\bz\s+wyjątkiem|\bokreślon\w+\s+w)\s*$", re.I)

#: A line that breaks off on a word no sentence stops at: a conjunction or a
#: preposition still wanting its object - "…osób prawnych oraz".
_STOPS_MID_SENTENCE = re.compile(
    r"\b(?:oraz|lub|albo|ani|czy|bądź|i|w|z|na|do|o|od|dla|przez|przy|po)\s*$", re.I)

#: A line that stops right after naming - or just short of naming - a provision.
_ENDS_ON_A_CITATION = re.compile(
    r"(?:\b(?:art|ust|pkt|lit|poz|nr)\.?|§)\s*\d*[a-zł]*\s*$", re.I)

#: A line opening with a dash proper - not a hyphen, not a rule of dashes.
COMMON_PART_DASH = re.compile(r"^[–—]\s")

#: A line that closes its sentence or its item, so nothing of it is still to come.
_SENTENCE_END = re.compile(r"[.;]\]?$")

#: What introduces a list: a colon, perhaps with a footnote mark or a closing
#: bracket after it.
_ENDS_WITH_COLON = re.compile(r":\s*(?:\d+\)\s*)?[\]>]?\s*$")

#: What each of those two brackets says about the wording it wraps.
BRACKET_STATUS = {"[": "traci_moc", "<": "wejdzie_w_zycie"}


def _match_bracketed_marker(text: str, *, allow_section: bool,
                            allow_letter: bool) -> Marker | None:
    """`match_marker`, but also recognising a marker preceded by "[" or "<".

    Tries the ordinary reading first.  Only when that fails *and* the line
    starts with one of the two brackets does it try again one character in -
    so a bracket with no marker after it (a continuation line still inside an
    earlier "[...]" span) goes on reading as plain text, exactly as before.

    The bracket is reported as the marker's `prefix`, not folded into `raw` or
    `number`: a citation must still read "lit. b", never "lit. [b".  The
    caller (`_open_markers`/`_forced_markers`) is what puts it back, onto the
    front of the unit's own text.
    """
    marker = match_marker(text, allow_section=allow_section, allow_letter=allow_letter)
    if marker is not None:
        return marker
    if not text or text[0] not in _LOSING_OR_GAINING_FORCE:
        return None
    # A space may stand between the bracket and the marker - "< 8a) przydzielania…"
    # in the VAT of 2023 - which cost the point its place (K11.6).
    rest = text[1:]
    gap = len(rest) - len(rest.lstrip())
    inner = match_marker(rest[gap:], allow_section=allow_section, allow_letter=allow_letter)
    if inner is None:
        return None
    return Marker(inner.unit_type, inner.number, inner.raw, inner.length + 1 + gap,
                  numbers=inner.numbers, prefix=text[0])


def _match_bracketed_heading(text: str) -> tuple[tuple[str, str, str] | None, str]:
    """`match_heading`, but also for a heading printed behind "[" or "<".

    Kancelaria Sejmu brackets a whole chapter that is losing force or not yet
    in force, heading included: `<Rozdział 1ca` of the VAT act, `<DZIAŁ IVFA`
    of the KPC.  `match_heading` is anchored at the start of the line, so the
    bracket hid the heading, the line was read as text of whatever provision
    was open, and every article of the new chapter was filed under the old
    one.  The bracket comes back as the second item, for the heading's title
    to carry - the same way `_match_bracketed_marker` keeps it on a
    provision's text rather than in its number.
    """
    head = match_heading(text)
    if head is not None or not text or text[0] not in _LOSING_OR_GAINING_FORCE:
        return head, ""
    head = match_heading(text[1:])
    return (head, text[0]) if head is not None else (None, "")


def _join_lines(parts: list[tuple[str, bool]], vocabulary: dict[str, int] | None) -> str:
    """Join a unit's accumulated lines, keeping a quoted span's line breaks.

    Ordinary text is rewrapped by :func:`join_wrapped`, exactly as before this
    existed; only a run of lines inside a quoted span - the ones
    flagged by :func:`quote_span_step` - is not: reflowing it would invent a
    shape the original typesetting does not have, the same reason
    `_build_annexes` keeps a Załącznik's lines untouched.
    """
    groups: list[tuple[bool, list[str]]] = []
    for text, verbatim in parts:
        if groups and groups[-1][0] == verbatim:
            groups[-1][1].append(text)
        else:
            groups.append((verbatim, [text]))
    rendered = [
        "\n".join(t.strip() for t in texts if t.strip()) if verbatim
        else join_wrapped(texts, vocabulary)
        for verbatim, texts in groups
    ]
    return " ".join(r for r in rendered if r)


class TreeBuilder:
    def __init__(self, ladder: list[float], vocabulary: dict[str, int] | None = None,
                 outdented: bool = False, fixes: Any = None):
        self.ladder = _Ladder(ladder, round_up=outdented)
        self.vocabulary = vocabulary
        #: What a person corrected about this file, already resolved onto line
        #: indices by `corrections.locate`.  Consulted at exactly the three
        #: points in `feed` where this class decides anything about a line, and
        #: nowhere else; see `polish_law_toolkit.corrections` for why a correction is
        #: replayed here rather than written into the database.
        self.fixes = fixes
        #: Corrections that named a provision not open where their line sits.
        #: Appending to a closed unit from here would put its text out of
        #: reading order - which `reading_order` would then rightly report - so
        #: the correction is declined, and said out loud rather than dropped.
        self.unplaced: list[tuple[Any, str]] = []
        #: Whether the act's own text sits *deeper* than the marker opening it.
        #: See :func:`markers_are_outdented`.
        self.outdented = outdented
        self.root = Unit(unit_type="act")
        self.stack: list[Unit] = [self.root]
        self._awaiting_heading: Unit | None = None
        # The "<" or "[" a heading was printed behind, held until its title
        # arrives on the next line so the title can carry it.
        self._heading_prefix = ""
        #: The unit currently in "gdzie:" formula-glossary mode, if any - set when
        #: a line reading exactly "gdzie:" continues that unit's own text, cleared
        #: once its enumeration closes.  This is the one place drafting practice
        #: does nest a unit inside its own kind: see ALLOWED_CHILD.
        self._glossary_open: Unit | None = None
        #: The unit whose last line was a formula (`PdfLine.block`): only a cue
        #: standing right after one opens a legend.  And the unit whose legend is
        #: open, with the column the last entry of it started at, `None` until one
        #: has.  See `_note_legend`.
        self._after_formula: Unit | None = None
        self._legend_unit: Unit | None = None
        self._legend_x: float | None = None
        #: Running „…” balance, so consecutive lines quoting new legislative
        #: wording can be told apart from an ordinary same-line quoted phrase.
        #: See `text.quote_span_step`.  Advanced from `_append_text`, which is
        #: not always called in line order - text held by `_hold` is appended
        #: only once `_resolve_pending` later settles it - so this is *not*
        #: what `_in_structural_quote` below is built from.
        self._quote_balance = 0
        #: A second, independent „…” balance, advanced once per line at the
        #: very top of `feed` regardless of what that line turns out to be -
        #: unlike `_quote_balance` above, this one is never deferred, which is
        #: what lets `_in_structural_quote` be trusted synchronously.  Held by
        #: a `QuoteSpan` so that the identical fold in
        #: `verify.content._check_article_recount` is the same code rather
        #: than a copy of it, and so that a citation the typesetter never
        #: closed is broken on this act's own next article header instead of
        #: swallowing everything after it.
        self._citation = QuoteSpan(OwnArticleColumn())
        #: Whether the line now being fed sits *inside* a structural quotation
        #: opened on an earlier line - as opposed to one that opens and closes
        #: within this same line ("zwanej dalej „Radą GLOBE”").  What a
        #: text changing another act quotes is new wording for *another* act, not this one's
        #: own structure: a systematisation heading or an article marker
        #: inside such a quotation must not be read as opening a unit of this
        #: act (see `_open` and the heading branches of `feed`).
        self._in_structural_quote = False
        #: Whether the line just fed broke a word across the line ending.
        self._word_carries = False
        self._seen_unit = False
        self._title_lines: list[str] = []
        #: Numbers of the footnote marks the title carries ("1)" over the act's
        #: name), which belong to no provision.
        self._title_footnote_refs: list[int] = []
        self._preamble_lines: list[str] = []
        # Every line that comes in leaves a record of what became of it.
        self.assignments: list[LineAssignment] = []
        self._preamble_lines_at: list[int] = []
        #: The page each preamble line stands on, so the preamble has a page of
        #: its own to open the file at (K8.2).
        self._preamble_pages: list[int] = []
        self._index = -1
        #: Set when the marker opening the line now being fed was turned down
        #: by the numbering guard alone - see `_numbering_turned_it_down`.
        #: Read at the end of `feed`, to record the line as `swallowed`.
        self._swallowed = False
        #: Why it was turned down, in words (K13.1): the number it repeated or
        #: failed to follow.  Empty unless `_swallowed`.
        self._swallow_reason = ""
        #: Set when the article being opened repeats the number of the one before it
        #: (K6.3a); read once, in `_open`, to write the note on the line.
        self._repeated_header = False
        #: The bracket a printed span of provisions is inside right now -
        #: "traci_moc" or "wejdzie_w_zycie", empty outside one.  Opened by a
        #: marker printed behind "[" or "<", closed by the line that ends in
        #: the matching "]" or ">".
        self._span = ""
        #: The unit whose bracket opened `_span`, and the units outside it that
        #: took the bracket over all the same - see `_open_span`.
        self._span_opener: Unit | None = None
        self._spanned: list[Unit] = []
        #: The text of the last line that said anything - what a lone marker
        #: on the next one is judged against (see `_wraps_a_reference`).
        self._last_text = ""
        #: The column the line that opened the current item stands in, and the
        #: item whose wrapped lines were taken back to it (`_goes_on_in_the_open_item`).
        self._item_marker_column: int | None = None
        self._rescued: tuple[Unit, float] | None = None
        #: A bracket that stood alone on its line, and the record of that line,
        #: waiting for the line behind it - see `_set_aside_lone_bracket`.
        self._dangling: tuple[str, LineAssignment] | None = None
        #: The body line after the one being fed, when the caller knows it.  A
        #: dash opening a line is judged by what follows it - see
        #: `_dash_inside_sentence` - and a builder fed line by line from
        #: elsewhere (a module's payload) has none, and judges nothing.
        self._following: PdfLine | None = None
        #: Lines that read as a *część wspólna* but may yet turn out to be the
        #: tail of the item above them.  Held until the next line says which.
        self._pending: list[tuple[PdfLine, str, LineAssignment]] = []
        self._pending_target: Unit | None = None
        self._pending_owner: Unit | None = None

    def _record(self, role: str, unit: Unit | None = None, opened: list[Unit] | None = None) -> None:
        self.assignments.append(
            LineAssignment(self._index, role, unit, list(opened or []),
                           refused_because=self._swallow_reason)
        )

    # ------------------------------------------------------------ stack utils

    @property
    def current(self) -> Unit:
        return self.stack[-1]

    def _pop_to(self, unit: Unit) -> None:
        while self.stack[-1] is not unit and len(self.stack) > 1:
            self._finish(self.stack.pop())

    def _close_rank(self, rank: int) -> None:
        while len(self.stack) > 1 and UNIT_RANK.get(self.stack[-1].unit_type, 999) >= rank:
            self._finish(self.stack.pop())

    def _stack_pos(self, unit: Unit | None) -> int:
        """Where a unit sits on the open stack, by identity, or -1."""
        for i, open_unit in enumerate(self.stack):
            if open_unit is unit:
                return i
        return -1

    def _parent_after_close(self, rank: int) -> Unit:
        """What :meth:`_close_rank` would leave current, without closing it.

        Naming the parent before the stack moves is what lets a held line be
        settled while the unit that would receive it is still open.
        """
        i = len(self.stack) - 1
        while i > 0 and UNIT_RANK.get(self.stack[i].unit_type, 999) >= rank:
            i -= 1
        return self.stack[i]

    def _finish(self, unit: Unit) -> None:
        if self._glossary_open is unit:
            self._glossary_open = None
        # Bracketed indices survive parsing unambiguously; they become real
        # superscripts only now, on the way out ("art. 477[8]" -> "art. 477⁸").
        intro = superscript_indices(_join_lines(unit._intro_lines, self.vocabulary))
        outro = superscript_indices(_join_lines(unit._outro_lines, self.vocabulary))
        if unit.children:
            unit.intro_text = intro or None
            unit.outro_text = outro or None
        else:
            unit.text = " ".join(p for p in (intro, outro) if p) or None
            if REPEALED_RE.match(unit.text or ""):
                unit.status = "repealed"
        self._legend_block(unit, intro, outro)
        unit._intro_lines = []
        unit._outro_lines = []
        unit._legend = []

    def _append_text(self, unit: Unit, line: PdfLine, text: str) -> None:
        if not text:
            return
        verbatim, self._quote_balance = quote_span_step(self._quote_balance, text)
        target = unit._outro_lines if unit.children else unit._intro_lines
        target.append((text, verbatim))
        self._note_legend(unit, line, text)
        if not unit.page_from:
            unit.page_from = line.page
        unit.page_to = line.page
        for ref in line.footnote_refs:
            if ref not in unit.footnote_refs:
                unit.footnote_refs.append(ref)

    def _note_legend(self, unit: Unit, line: PdfLine, text: str) -> None:
        """Remember the entries of a formula's legend, without touching the unit's text.

        "Z – kwotę zwracanej częściowo akcyzy (w złotych), K – udział kosztów ..." is a
        list - each symbol on a line, its explanation hanging at a column of its own -
        that the text runs together in one paragraph.  The text stays that paragraph
        for everyone (FTS, diffing, exports); the entries are kept in `Unit.blocks`
        (see `_legend_block`) so only what typesets a formula can set them on lines of
        their own.

        A legend is opened by a cue (`LEGEND_CUE_RE`) that stands right after a formula
        line: "gdzie:" or "w którym ...:" after anything else is ordinary prose and
        stays so.  Then a line with the shape of an entry opens an entry and a line set
        deeper than the entry's start is the rest of its sentence; anything else closes
        the legend.  Judged here, where each line is appended, because a line held back
        for what follows is only appended once it is settled, and this is the one
        place that sees the lines of a unit in the order they are read.
        """
        after_formula = self._after_formula is unit
        self._after_formula = unit if line.block else None
        if self._legend_unit is not unit:
            self._legend_unit = None
        if after_formula and LEGEND_CUE_RE.match(text):
            self._legend_unit, self._legend_x = unit, None
            return
        if self._legend_unit is not unit:
            return
        if (self._legend_x is not None and line.x0 > self._legend_x + LEGEND_HANG
                and unit._legend):
            unit._legend[-1] = join_wrapped([unit._legend[-1], text], self.vocabulary)
        elif LEGEND_ENTRY_RE.match(text):
            self._legend_x = line.x0
            unit._legend.append(text)
        else:
            self._legend_unit = None

    @staticmethod
    def _legend_block(unit: Unit, *texts: str) -> None:
        """Put the unit's legend into `Unit.blocks`, if its entries are in the text.

        The block's `text` is the entries as they stand in the unit's text, run
        together; the renderer finds it there and sets each entry on a line of its own.
        If the text does not carry them as they were collected (a hyphen resolved
        across two entries, say), there is nothing to find and the legend stays what
        it was - part of the paragraph.
        """
        entries = [superscript_indices(e) for e in unit._legend]
        joined = " ".join(entries)
        if len(entries) >= 2 and any(joined in t for t in texts):
            unit.blocks.append({"kind": "legend", "parts": entries, "text": joined})

    # ---------------------------------------------------------- held-back text
    #
    # A line returning to an ancestor's column is normally the *część wspólna*
    # closing that ancestor's enumeration.  But these texts are set by hand, and
    # a continuation line that loses its indent lands on exactly the same column
    # - "zakładowego;" in art. 6 ust. 9 of the PCC is one word of a punkt typeset
    # flush left.  Geometry cannot tell the two apart, and drafting can: a część
    # wspólna closes an enumeration, so one followed by another item of that same
    # enumeration is impossible.  So the line is held until the next one settles
    # it, and taking it back is recorded as `reattached` - a repair the reviewer
    # is shown rather than one made in silence.

    def _hold(self, target: Unit, line: PdfLine, text: str) -> None:
        if self._pending_target is None:
            self._pending_target = target
            self._pending_owner = self.current
        self._record("swallowed" if self._swallowed else "text", target)
        self._pending.append((line, text, self.assignments[-1]))

    def _resolve_pending(self, dest: Unit | None) -> None:
        """Settle the held lines now that `dest` says whether they closed anything.

        `dest` is the unit the line being read belongs under.  If that is the
        unit holding them, or something open inside it, its enumeration is still
        running and the held text was never a część wspólna.
        """
        if not self._pending:
            return
        held = self._pending
        target, owner = self._pending_target, self._pending_owner
        self._pending, self._pending_target, self._pending_owner = [], None, None

        carries_on = dest is not None and (
            dest is target or self._stack_pos(dest) > self._stack_pos(target)
        )
        if carries_on and owner is not None and owner is not target:
            for line, text, assignment in held:
                self._append_text(owner, line, text)
                assignment.unit = owner
                if assignment.role == "text":
                    # `swallowed` outranks the repair: a line whose marker was
                    # turned down is a lost provision wherever it ends up.
                    assignment.role = "reattached"
                assignment.reattached_from = target
            return

        self._pop_to(target)
        if self._glossary_open is target:
            self._glossary_open = None
        for line, text, assignment in held:
            self._append_text(target, line, text)
            assignment.unit = target

    # ------------------------------------------------------------- unit birth

    def _open_range(self, marker: Marker, line: PdfLine, level: int,
                    note: str, opened: list[Unit]) -> None:
        """Open the rest of a printed range, one sibling per number it covers.

        ``marker`` has already opened the first of them, and ``opened`` collects
        the others.  The siblings are opened at the *same* indentation, not
        nested: a range is a run of provisions side by side, not one inside the
        next.

        Each is given ``note`` - the "(uchylone)" the act prints once for the
        whole run - the moment it is opened, because opening the next sibling
        closes this one and settles its wording, and anything appended after
        that is dropped.  The caller hands the note over entirely rather than
        appending it again, or a sibling the numbering guard turns away would
        leave the note on the unit before it twice.

        However many provisions carry it, the note is still one line of the
        PDF, so the structural-quote balance steps once for all of them.
        """
        balance = self._quote_balance
        self._append_text(self.current, line, note)
        for number in marker.numbers[1:]:
            sibling = self._open(
                Marker(marker.unit_type, superscript_indices(number), number,
                       marker.length),
                line, level,
            )
            if sibling is None:
                break
            opened.append(sibling)
            self._append_text(sibling, line, note)
        _, self._quote_balance = quote_span_step(balance, note)

    def _find_parent_by_level(self, level: int) -> Unit | None:
        for unit in reversed(self.stack[1:]):
            if unit.unit_type in CONTENT_LEVEL and unit.content_level == level:
                return unit
        return None

    def _numbering_turned_it_down(self, parent: Unit, unit_type: str) -> bool:
        """Did `_may_open` reject this marker on its *number* alone?

        The three guards are not equally suspicious.  Containment and
        homogeneity turn markers down by the dozen in any act, and rightly so:
        they are what stops a citation wrapping onto "a) i b)" from opening a
        litera.  Numbering is the rare one - on the whole CIT consolidated text
        it fires five times - and it is the only one that can turn down a
        marker which really was opening a provision.  So a line it rejects is
        recorded as `swallowed` rather than quietly appended, and the review
        page reports a lost provision instead of a parser repair.
        """
        if parent.unit_type in ALLOWED_CHILD and unit_type not in ALLOWED_CHILD[parent.unit_type]:
            return False
        last = _last_item(parent)
        if last is None or last.unit_type != unit_type:
            return False
        return unit_type not in ("tiret", "double_tiret")

    def _may_open(self, parent: Unit, unit_type: str, number_raw: str,
                  prefix: str = "") -> bool:
        """Containment, homogeneity and monotonic-numbering guards."""
        if parent.unit_type in ALLOWED_CHILD and unit_type not in ALLOWED_CHILD[parent.unit_type]:
            # A "gdzie:" formula glossary is drafting's one deliberate exception to
            # "never nest a unit inside its own kind": its own arabic numbering
            # ("1)", "2)") always reads as `point`, so only that unit_type is ever
            # let through here, and only for the unit that just introduced it.
            if not (unit_type == "point" and self._glossary_open is parent):
                return False
        last = _last_item(parent)
        if last is None:
            return True
        if last.unit_type != unit_type:
            # An enumeration never mixes literas with tirets; a mismatch means we
            # misread running text as a marker.
            return False
        if unit_type in ("tiret", "double_tiret"):
            return True
        # An article printed twice in a row under one number with no bracket and no
        # note between them (CIT 2022, art. 24m, pp. 283 and 285): the second is the
        # changed wording, set without the apparatus.  Opened as an article of its
        # own - addressed `art_24m~2` - and written on the line for a person to
        # confirm (K6.3a, D-decision), not dropped as a repeat.
        # Only when the article before has wording of its own, or a first item: in a scanned issue (the
        # 1989 notaries act) a false "Art. 20" from a quotation, with nothing but
        # fragments of children, would otherwise let the real one open as a repeat.
        if (unit_type == "article" and not prefix and not self._in_structural_quote
                and number_raw == (last.number_raw or last.number or "")
                and ((last.text or "").strip() or (last.intro_text or "").strip()
                     or any(c.number == "1" for c in last.children))):
            self._repeated_header = True
            return True
        # Kancelaria Sejmu prints a provision about to change twice: the wording
        # in force in "[ ]", then the one to come in "< >", under the same
        # number.  That is not a number going backwards but the second wording of
        # one provision, so it opens a sibling.  Only for that printed pair: a
        # number repeated with no old wording before it is still turned down.
        if prefix == "<" and last.bracket in ("traci_moc", "wejdzie_w_zycie"):
            # The old wording may be a run - "[3) … 4) …]" - and the new one
            # then starts again at the first of them, not at the last.  And more
            # than one wording may be waiting to come into force: the Ordynacja's
            # art. 299c is printed `[old]`, `<new>` and a second `<new>`.
            earlier_wordings: list[str] = []
            for sibling in reversed(parent.children):
                if not sibling.bracket:
                    break
                earlier_wordings.append(sibling.number_raw or sibling.number or "")
            if number_raw in earlier_wordings:
                return True
        return follows(unit_type, last.number_raw or last.number or "", number_raw)

    def _dash_inside_sentence(self, parent: Unit, unit_type: str, line: PdfLine) -> bool:
        """Whether a dash opening this line is a dash in the middle of a sentence.

        "…w więcej niż jednym miejscu – naczelnikowi urzędu…" breaks across
        lines where it happens to, and a line that starts with the dash looks
        exactly like the first tiret of a list.  Two things tell them apart.
        A list is introduced - the line before it ends in a colon.  And where
        none is, the items still show: each one's own continuation hangs under
        it, further in than the dash, while a sentence goes on at the same
        column.  What follows must itself be text and not a marker, or the
        deeper provision after "– Prawo pocztowe." would pass for a hanging
        continuation.

        Judged only where the next line is known and on the same page: with
        nothing to see the line is left to open, as it always did, rather than
        refused on a guess.  A tiret a person says opens is never refused.
        """
        if unit_type not in ("tiret", "double_tiret") or _last_item(parent) is not None:
            return False
        following = self._following
        if following is None or following.page != line.page:
            return False
        before = self._last_text.strip()
        if not before or _ENDS_WITH_COLON.search(before):
            return False
        fixes = self.fixes.at(self._index) if self.fixes is not None else ()
        if any(f.kind == "line_opens" for f in fixes):
            return False
        if (following.x0 > line.x0 + 4
                and not match_marker(following.text.strip(), allow_section=True,
                                     allow_letter=True)):
            return False
        self._swallow_reason = ("myślnik w środku zdania - tekst przed nim nie "
                                "kończy się dwukropkiem")
        return True

    def _held_run_goes_on(self) -> bool:
        """Whether the line now read is more of a held common part.

        A common part opened by a dash is a sentence like any other and wraps:
        its own next lines are indented under it, exactly as the lines of an
        item are.  That indentation proves nothing about the enumeration above,
        so it must not settle the hold - only a next marker of that
        enumeration can.  Not while the held line already ends its sentence
        (nothing of it is still to come), and not inside a quotation, whose
        columns are another act's.
        """
        if not self._pending or self._swallowed or self._in_structural_quote:
            return False
        if not COMMON_PART_DASH.match(self._pending[0][1].lstrip()):
            return False
        return not _SENTENCE_END.search(self._pending[-1][1].rstrip())

    def _open(self, marker: Marker, line: PdfLine, level: int,
              first: bool = False) -> Unit | None:
        unit_type = marker.unit_type
        if self._in_structural_quote and UNIT_RANK[unit_type] <= UNIT_RANK["article"]:
            # An article (or a systematisation unit above it) quoted inside a
            # changing text's own sentence is wording for *another* act, not
            # a unit of this one - the numeric-monotonicity guard below
            # already rejects most of these by coincidence (a quoted "art.
            # 14t" sorts before this act's own "art. 140"), but a quoted
            # number that happens to sort *after* the last real article would
            # otherwise slip through it exactly as a stray heading used to.
            self._swallow_reason = "oznaczenie stoi w cytacie z innej ustawy"
            return None
        # The parent is named before the stack moves, so that a marker which the
        # guards below reject costs nothing - and so that text held back for the
        # unit about to receive a new child is still recoverable from the unit it
        # really belongs to, which is only open until the stack is popped.
        hang_to = self._find_parent_by_level(level) if unit_type in HANGING else None
        parent = hang_to or self._parent_after_close(UNIT_RANK[unit_type])
        if unit_type in HANGING:
            content_level = level + 1
        else:
            # Where this unit's own text - and so its children - will sit.
            # Under the modern convention the marker is indented and the text
            # returns flush left, so the content column is the outermost one.
            # Where markers are outdented the text is set one step *in* from
            # the marker, and children one step further; taking it as zero
            # there leaves every enumeration homeless, which is what collapsed
            # the older consolidated texts into their introducing provisions.
            content_level = level + 1 if self.outdented else 0

        if (unit_type in ("tiret", "double_tiret") and parent is self.root
                and all(c.unit_type in ("tiret", "double_tiret") for c in self.root.children)):
            # A dashed list ahead of the first provision belongs to the
            # preamble ("oraz mając na względzie: - ...; - ... uchwala się,
            # co następuje:").  Opened as units it left a tiret as the last
            # item of the root, so "Art. 1." was then refused as a different
            # kind of marker and the whole act collapsed into the list - the
            # 2009 act on compensation for the victims of the protests
            # (DU/2009/741) came out four units thick.
            self._swallow_reason = "myślnik w preambule przed pierwszym przepisem"
            return None

        if first and self._dash_inside_sentence(parent, unit_type, line):
            return None

        if not self._may_open(parent, unit_type, marker.raw, marker.prefix):
            if parent.unit_type in ALLOWED_CHILD and unit_type not in ALLOWED_CHILD[parent.unit_type]:
                self._swallow_reason = (f"{unit_type} nie może być dzieckiem przepisu rodzaju "
                                        f"{parent.unit_type} (zawieranie)")
            elif (_last_item(parent) is not None
                  and _last_item(parent).unit_type != unit_type):
                self._swallow_reason = "inny rodzaj oznaczenia niż pozostałe w tym wyliczeniu"
            if self._numbering_turned_it_down(parent, unit_type):
                self._swallowed = True
                last = _last_item(parent)
                before = (last.number_raw or last.number or "") if last else ""
                self._swallow_reason = (
                    f"numer {marker.raw} powtarza poprzedni" if marker.raw == before
                    else f"numer {marker.raw} nie następuje po {before}")
            return None

        # This marker settles anything held back: a new child of the unit holding
        # it means that unit's enumeration had not closed after all.
        self._resolve_pending(parent)

        if hang_to is not None:
            self._pop_to(hang_to)
        else:
            self._close_rank(UNIT_RANK[unit_type])

        unit = Unit(
            unit_type=unit_type,
            number=marker.number,
            number_raw=marker.raw,
            page_from=line.page,
            page_to=line.page,
            content_level=content_level,
        )
        if self._repeated_header:
            self._repeated_header = False
            line.parser_notes.append((
                "repeated_header",
                f"nagłówek art. {marker.raw} powtórzony bez nawiasu i noty: program otworzył drugi "
                "artykuł o tym numerze (adres z „~2”); sprawdź w PDF-ie, czy to nowe brzmienie"))
        if marker.prefix:
            self._open_span(marker.prefix, unit)
        else:
            self._inherit_span(unit)
        parent.children.append(unit)
        self.stack.append(unit)
        self._seen_unit = True
        return unit

    # --------------------------------------------------------------- headings

    def _open_heading(self, unit_type: str, number: str, line: PdfLine) -> Unit:
        self._resolve_pending(None)
        self._close_rank(UNIT_RANK[unit_type])
        unit = Unit(
            unit_type=unit_type,
            number=number,
            number_raw=number,
            page_from=line.page,
            page_to=line.page,
            content_level=0,
        )
        self._inherit_span(unit)
        self.current.children.append(unit)
        self.stack.append(unit)
        self._seen_unit = True
        return unit

    def _bracket_heading(self, unit: Unit, text: str) -> None:
        """Open the span a bracket in front of a heading opens.

        Kancelaria Sejmu brackets a whole chapter, not one provision: the VAT
        act's chapter 11 is printed "< Rozdział 11" / "Skład VAT i procedura
        składu VAT", with the ">" only at the end of art. 138za, its last
        provision.  The bracket was kept on the heading's title and nowhere
        else, so art. 138k-138za were filed as wording in force.  The heading
        opens the span now, exactly as a bracketed marker does.
        """
        if text and text[0] in _LOSING_OR_GAINING_FORCE:
            self._open_span(text[0], unit)

    # ------------------------------------------------------------------- feed

    def feed(self, line: PdfLine, index: int = -1,
             following: PdfLine | None = None) -> None:
        self._following = following
        self._feed(line, index)
        self._close_span_at(line.text)
        if line.text.strip() and line.kind == "body":
            self._last_text = line.text.strip()

    def _open_span(self, prefix: str, unit: Unit) -> None:
        """Start the bracket span `unit` opens, mending one left unclosed.

        Kancelaria Sejmu does not always print the closing bracket: the KPC of
        2026 opens the new wording of art. 477¹⁴ § 4 with "<" and ends it on
        "umarza postępowanie." with no ">" anywhere on the page.  The span then
        ran to the end of the act, and 4112 of its units - art. 758 among
        them - were filed as wording not yet in force.  A span never nests in
        another, so a bracket opening while one is still open means the earlier
        one was never closed.  Where it ended is not printed, so the guess is
        the narrowest one: the provision that printed the bracket keeps it,
        with everything inside it (the civil service act's `<Art. 28a.`, whose
        ">" is missing too, keeps its ust. 1-3), and what came after it goes
        back to the wording in force.
        """
        self._drop_unclosed_span()
        self._span = BRACKET_STATUS[prefix]
        self._span_opener = unit
        self._spanned = []
        unit.bracket = self._span

    def _inherit_span(self, unit: Unit) -> None:
        """Give `unit` the bracket of the span it opens in, if any."""
        if self._span and not any(open_unit is self._span_opener for open_unit in self.stack):
            self._spanned.append(unit)
        unit.bracket = self._span

    def _drop_unclosed_span(self) -> None:
        """Take back the bracket a span still open lent past its opener."""
        if self._span:
            for unit in self._spanned:
                unit.bracket = ""

    def _close_span_at(self, text: str) -> None:
        """End the bracket span the line just fed closes, if it does."""
        if not self._span:
            return
        closer = "]" if self._span == "traci_moc" else ">"
        found = re.search(rf"\{closer}\s*[.,;:]?$", text.strip())
        # `398[4]` is a raised index, not the end of a span.
        if found and not (closer == "]" and re.search(r"\d\[\d+[a-z]*\]$", text.strip())):
            self._span = ""

    def _feed(self, line: PdfLine, index: int = -1) -> None:
        """Read one line of the act, in the order the page prints them.

        Four readings, tried in turn and each its own method: the line is a
        heading (or its title); it opens one or more units by their markers;
        or it continues what is open - a wrapped line, or the common part
        closing an enumeration.  A blank line is nothing at all.
        """
        self._index = index
        self._swallowed = False
        self._swallow_reason = ""
        self._swallow_reason = ""
        fixes = self.fixes.at(index) if self.fixes is not None else ()
        if self._skipped(fixes):
            return
        text = self._line_text(fixes, line)
        if not text:
            self._record("blank")
            return
        carried_word, self._word_carries = (
            self._word_carries, bool(MID_WORD_BREAK.search(text))
        )
        self._advance_structural_quote(line, text)
        # A person who says the line is text (`line_role`) overrules the
        # reading - the one way to undo it from the correction editor.
        overruled = any(f.kind == "line_role" for f in fixes)
        if not self._in_structural_quote and not overruled and SIGNATURE_RE.match(text):
            self._record("signature")
            return
        if self._set_aside_lone_bracket(text):
            return
        held_bracket = self._dangling
        if held_bracket is not None:
            text = held_bracket[0] + text
            self._dangling = None
        if self._take_heading(line, text, fixes):
            return
        self._awaiting_heading = None

        level = self.ladder.level(line.x0)
        if self._open_markers(line, text, level, fixes, carried_word):
            if held_bracket is not None:
                # The bracket line is part of the provision it opens, so that is
                # where its words are accounted for.
                last = self.assignments[-1]
                held_bracket[1].unit = last.opened[0] if last.opened else last.unit
            return
        if held_bracket is not None:
            # Whatever followed was not a provision after all: the bracket goes
            # back where a lone bracket always went, onto the open unit's text.
            self._append_text(self.current, line, held_bracket[0])
            held_bracket[1].unit = self.current
        self._continue_line(line, text, level, index, fixes)

    def _set_aside_lone_bracket(self, text: str) -> bool:
        """Hold a "[" or "<" that stands alone on its line for the line after it.

        Word sometimes breaks the line right behind the bracket that fences a
        provision about to change, so the provision's own line starts with
        its marker and the bracket sits on the line above - the Ordynacja of
        2026-09-09, where art. 86a is printed `[` / `Art. 86a. § 1. …`, and
        again `< Art. 86a. § 1. …` for the wording that takes effect from
        1.10.2026.  Read as it stood, the bracket was text of whatever was
        open (the chapter), the old article got no bracket of its own, and
        so the new one - the same number, with a "<" - looked like a repeat of
        it, was turned down and was filed under the last point of the old one,
        with every paragraph after it (`_may_open`).  Joined to the line it
        fences, the pair of wordings is read as it always is.

        Only when the next line really does open a provision behind that
        bracket; any other lone bracket stays text, as before.
        """
        if (text not in ("[", "<") or self._dangling is not None
                or self._in_structural_quote or self._following is None
                or self._following.kind != "body"):
            return False
        opened = _match_bracketed_marker(text + self._following.text.strip(),
                                         allow_section=True, allow_letter=True)
        if opened is None or not opened.prefix:
            return False
        self._record("text", self.current)
        self._dangling = (text, self.assignments[-1])
        return True

    def _skipped(self, fixes: Any) -> bool:
        """Whether the operator said this line is not the act's text at all.

        Checked before anything else is read off the line - before its quote
        marks move the citation balance and before a hyphen at its end carries
        into the next - because a skipped line is one the file should not have
        had: a stamp, a page number, a footer the furniture pass missed.  Every
        other correction on the same line is then declined by name rather
        than left looking applied.
        """
        skip = next((f for f in fixes if f.kind == "line_skip"), None)
        if skip is None or skip.value != SKIP:
            return False
        for other in fixes:
            if other is not skip:
                self.unplaced.append((other, SKIPPED_LINE))
        self._record("skipped")
        return True

    def _line_text(self, fixes: Any, line: PdfLine) -> str:
        """The line as it is read - which is as the operator says, where one
        corrected it."""
        text = line.text.strip()
        retext = next((f for f in fixes if f.kind == "line_text"), None)
        if retext is not None:
            # The file is read as the operator says it reads.  `source_lines`
            # goes on storing the PDF's own words, because the file said what
            # it said; the unit and its lines therefore differ from here on,
            # and `unit_match` reports that as `hand_corrected` rather than as
            # text gone missing.
            text = (retext.value or "").strip()
        return text

    def _advance_structural_quote(self, line: PdfLine, text: str) -> None:
        """Whether this line sits inside a citation that opened on an earlier
        one - see `_in_structural_quote`'s own docstring.  Read before this
        line's own quote marks (if any) are folded in, then advanced
        unconditionally, ahead of every branch that might open a unit.

        The line itself is wanted, not only its text, because where it sits
        on the page is what tells an article header of this act from one it
        quotes - see `markers.OwnArticleColumn`.  Everything geometric stays
        in the rule; this only hands it over."""
        self._citation.step(text, page=line.page, x0=line.x0,
                            centered=line.centered)
        self._in_structural_quote = self._citation.opened_before

    def _take_heading(self, line: PdfLine, text: str, fixes: Any = ()) -> bool:
        """A systematisation heading, its title, or the act's own title block.

        A systematisation heading is a centred line consisting of the keyword
        and its number; its title follows on the next line.  Not inside a
        quotation still open from an earlier line: a "Rozdział 1c" a
        changing text quotes as wording for *another* act's structure is not a
        chapter of this one, and reading it as one would go on accepting
        every quoted marker after it as this act's own (see `_open`).

        Centring and bold are all this has to go on, and both fail: a title
        set flush left is read as the last words of the article before it, a
        centred sentence as a title.  A `line_role` correction settles which
        it is - see `_forced_heading`.
        """
        role = next((f for f in fixes if f.kind == "line_role"), None)
        if role is not None and role.value == AS_TEXT:
            return False
        if role is not None and role.value == AS_HEADING:
            return self._forced_heading(role, line, text)
        if self._in_structural_quote:
            return False
        if line.centered:
            head, prefix = _match_bracketed_heading(text)
            if head and not match_marker(text, allow_section=False, allow_letter=False):
                unit_type, number, rest = head
                if not (number == "" and self._awaiting_heading is not None):
                    unit = self._open_heading(unit_type, number, line)
                    # Read as the heading is stored: "Tytuł VI[1]" has a raised
                    # index after its number, not a bracket in front of its title.
                    self._bracket_heading(unit, prefix + superscript_indices(rest))
                    if rest:
                        unit.heading = prefix + superscript_indices(rest)
                        self._awaiting_heading = None
                        self._heading_prefix = ""
                    else:
                        self._awaiting_heading = unit
                        self._heading_prefix = prefix
                    self._record("heading", unit, [unit])
                    return True
                # A heading word with no number, straight under a heading still
                # waiting for its title, *is* that title: "DZIAŁ I" over
                # "Część ogólna" in the KKS, "Rozdział 9" over "Dział spadku"
                # in the KPC.  Opened as units of their own they made a
                # numberless część at the top of the tree, with every chapter
                # of the część ogólna under it, and a numberless dział inside
                # rozdział 9 - leaving both real headings without a title.

        # The title itself is set bold, which is what identifies it when it is
        # long enough to fill the measure and so is not visibly centred.
        if self._awaiting_heading is not None and (line.centered or line.bold):
            if not match_marker(text, allow_section=False, allow_letter=False):
                head_unit = self._awaiting_heading
                if not head_unit.heading and not self._heading_prefix:
                    self._bracket_heading(head_unit, text)
                head_unit.heading = (
                    f"{head_unit.heading} {text}".strip() if head_unit.heading
                    else self._heading_prefix + text
                )
                self._heading_prefix = ""
                head_unit.page_to = line.page
                self._record("heading_title", head_unit)
                return True

        # A wide title line can span nearly the whole column and so fail the
        # centred test on geometry alone; bold is the other half of the signal a
        # short trailing line of the same heading passes on its own.
        if (not self._seen_unit and (line.centered or line.bold)
                and not match_marker(text, allow_section=False, allow_letter=False)):
            self._title_lines.append(text)
            self._record("title_block")
            return True
        # The footnote mark of the title is raised, so the layout sometimes sets
        # it down as a line of its own - "1)" between "z dnia 6 grudnia 2008 r."
        # and "o podatku akcyzowym" - and a bare "1)" is also exactly what the
        # first point of a provision looks like.  Before any provision exists,
        # inside the title block, it is the title's mark, never a punkt: eight
        # texts carried a false "pkt 1" at the top of the tree because of it.
        if (not self._seen_unit and self._title_lines
                and _LONE_FOOTNOTE_MARK.match(text)):
            self._title_lines.append(text)
            self._title_footnote_refs.append(int(text.rstrip(")")))
            self._record("title_block")
            return True
        return False

    def _forced_heading(self, fix: Any, line: PdfLine, text: str) -> bool:
        """Read this line as a heading because the operator says it is one.

        Three things a heading line can be, tried in the order the page sets
        them: the keyword and number of a systematisation unit ("Oddział 2"),
        which opens it exactly as a centred one would; the title under a
        heading that is still waiting for one; or, failing both, more of the
        title of the innermost systematisation unit already open - a title
        long enough to run onto a second line.  With none of those open there
        is nothing for a title to belong to, and the correction says so.
        """
        head = match_heading(text)
        if head is not None:
            unit_type, number, rest = head
            unit = self._open_heading(unit_type, number, line)
            if rest:
                unit.heading = superscript_indices(rest)
                self._awaiting_heading = None
            else:
                self._awaiting_heading = unit
            self._record("heading", unit, [unit])
            return True
        target = self._awaiting_heading or next(
            (u for u in reversed(self.stack[1:])
             if not u.is_basic and u.unit_type != "interlude"), None)
        if target is None:
            self.unplaced.append((fix, NO_HEADING_HERE))
            return False
        target.heading = f"{target.heading} {text}".strip() if target.heading else text
        target.page_to = line.page
        self._record("heading_title", target)
        return True

    def _open_markers(self, line: PdfLine, text: str, level: int,
                      fixes: Any, carried_word: bool) -> bool:
        """Open whatever units the line's markers say it opens.

        True when at least one opened - the line's remaining words are then
        that unit's first words, and there is nowhere else for them to go.
        """
        opens = next((f for f in fixes if f.kind == "line_opens"), None)
        if opens is not None:
            markers = self._forced_markers(opens, text)
        else:
            markers = [] if carried_word else self._consume_markers(text, level)
        if not markers:
            return False
        rest = text
        # Collected apart from `rest`: mixing a bracket straight into `rest`
        # would shift it one character out of step with the lengths
        # `_consume_markers` measured for whatever marker chains after it.
        prefix = ""
        opened: list[Unit] = []
        for marker in markers:
            candidate = rest[marker.length:].lstrip()
            prefix += marker.prefix
            unit = self._open(marker, line, level, first=not opened)
            if unit is None:
                break
            rest = candidate
            opened.append(unit)
            if marker.numbers:
                # What follows a range is the note saying the provisions are
                # gone, and it is the text of every one of them - handed
                # over here, so the append below has nothing left to do.
                # Nothing nests inside that, so the chain ends here too.
                self._open_range(marker, line, level, prefix + rest, opened)
                rest = ""
                prefix = ""
                break
            # Only the first marker on a line sits at the line's own indent.
            # Each one chained after it nests inside the one before, so it is
            # resolved against that unit's content column, not the line's.
            level = unit.content_level
        if not opened:
            return False
        self._item_marker_column = round(line.x0)
        self._append_text(self.current, line, prefix + rest)
        self._record("marker", self.current, opened)
        # A line that opens a unit carries that unit's own first words, so
        # there is nowhere else for them to go.  Said out loud rather than
        # ignored: a correction that quietly does nothing is the one outcome
        # this must not produce.
        stranded = next((f for f in fixes if f.kind == "line_goes_to"), None)
        if stranded is not None:
            self.unplaced.append((stranded, OPENS_A_UNIT))
        return True

    def _continue_line(self, line: PdfLine, text: str, level: int,
                       index: int, fixes: Any) -> None:
        """No marker: a wrapped line, or the common part closing an enumeration."""
        if not self._seen_unit:
            self._preamble_lines.append(text)
            self._preamble_lines_at.append(index)
            self._preamble_pages.append(line.page)
            self._record("preamble")
            return
        if (self._held_run_goes_on()
                and not any(f.kind in ("line_interlude", "line_goes_to") for f in fixes)):
            self._hold(self._pending_target, line, text)
            return
        if self._goes_on_in_the_open_item(line, text):
            self._append_text(self.current, line, text)
            self._record("text", self.current)
            return
        if self._wraps_a_reference(text) and self.current.is_basic:
            # The end of the last word of the sentence above, so it belongs to
            # the unit that sentence is in - not to the part held back for
            # whatever opens next, which is where a short line would go.
            self._append_text(self.current, line, text)
            self._record("text", self.current)
            return
        target = self._find_parent_by_level(level) or self.current
        interlude = next((f for f in fixes if f.kind == "line_interlude"), None)
        if interlude is not None and self._start_interlude(interlude, line, text):
            return
        goes_to = next((f for f in fixes if f.kind == "line_goes_to"), None)
        if goes_to is not None and self._send_to(goes_to, target, line, text):
            return
        if self._pending and target is self._pending_target:
            # More of the same held run; it is settled all at once.
            self._hold(target, line, text)
            return
        self._resolve_pending(target)
        target = self._find_parent_by_level(level) or self.current
        if target is not self.current and target.children:
            # This would close `target`'s enumeration.  Whether it really does is
            # only knowable from what comes next, so hold it until then.
            self._hold(target, line, text)
            return
        self._pop_to(target)
        if target is self.current and GLOSSARY_CUE_RE.match(text):
            self._glossary_open = target
        self._append_text(target, line, text)
        self._record("swallowed" if self._swallowed else "text", target)

    def _goes_on_in_the_open_item(self, line: PdfLine, text: str) -> bool:
        """Whether this line finishes the sentence of the item that is open.

        A tiret whose words wrap back to the column the dash itself stands in
        (art. 86a § 1 pkt 13 lit. f of the Ordynacja, tiret 3) returns to its
        parent's column, which is where a część wspólna would sit; the parent
        then got the rest of the sentence as a common part of its own, set apart
        from the tiret it belongs to.  Geometry cannot tell the two, but the
        sentence can: a część wspólna comes after an item that ended, and this
        item broke off on "oraz".  Once one line is taken back on those grounds,
        the lines that follow in the same column belong to the item as well, until
        one of them ends a sentence.  Anything else is left to the rules below,
        which hold a line like this one for what comes next.
        """
        item = self.current
        if item.unit_type not in ("tiret", "double_tiret") or not text[:1].islower():
            self._rescued = None
            return False
        if self._rescued is not None and self._rescued[0] is item:
            if abs(line.x0 - self._rescued[1]) > 2:
                self._rescued = None
                return False
        elif not (self._last_text and _STOPS_MID_SENTENCE.search(self._last_text)
                  and self._item_marker_column == round(line.x0)):
            return False
        else:
            self._rescued = (item, line.x0)
        if re.search(r"[.;:]\s*$", text):
            self._rescued = None
        return True

    # ------------------------------------------------------- what a person said

    def _forced_markers(self, fix: Any, text: str) -> list[Marker]:
        """What the operator says this line opens, if anything.

        Two readings, and both are corrections people actually need.  A value
        names the unit the line opens, which is how a provision the parser
        never saw comes into being.  An empty value says it opens nothing,
        which is how one the parser invented goes away: the marker it read is
        left in the line as ordinary text, and the words fall into the unit
        that was already current.

        How much of the line the marker occupies is still read from the file.
        The operator is saying *what* the line opens, not where its text
        begins, and a printed "2)" must be consumed whether the unit it opens
        is the punkt the parser guessed or the one they name instead.
        """
        wanted = marker_named(fix.value or "")
        if wanted is None:
            if (fix.value or "").strip():
                self.unplaced.append((fix, UNREADABLE_MARKER.format(value=fix.value)))
            return []
        printed = _match_bracketed_marker(text, allow_section=True, allow_letter=True)
        return [Marker(wanted.unit_type, wanted.number, wanted.raw,
                       printed.length if printed else 0,
                       prefix=printed.prefix if printed else "")]

    def _unit_named(self, value: str, anywhere: bool = False) -> Unit | None:
        """The open unit a citation names, or nothing when it is not open here.

        Matched against the chain of provisions currently on the stack, from
        the article down - a citation restarts at the article, so the
        systematisation units above it are not part of it.  A suffix match, so
        both `art. 15 ust. 1k pkt 2` and a bare `pkt 2` name the same unit when
        that is the punkt now open.
        """
        steps = steps_named(value)
        if not steps:
            return None
        chain = [u for u in self.stack[1:] if u.is_basic]
        # Normally the citation has to end at the innermost open unit.  An
        # enclosing one is named only by `anywhere`, for a correction that
        # concerns the provision *around* the item now open.
        ends = range(len(chain), 0, -1) if anywhere else (len(chain),)
        for end in ends:
            if len(steps) > end:
                continue
            run = chain[end - len(steps):end]
            if all(step.unit_type == unit.unit_type
                   and (not step.number or step.number == unit.number)
                   for step, unit in zip(steps, run)):
                return run[-1]
        return None

    def _send_to(self, fix: Any, would_be: Unit, line: PdfLine, text: str) -> bool:
        """Put this line's words where the operator says they belong.

        Returns whether it did.  A provision that is not open at this point in
        the file is refused rather than reached for: the text would then be
        stored out of the order the PDF prints it, and a correction that trips
        `reading_order` has replaced one finding with another.

        The unit the parser would have chosen is kept on the assignment as
        `reattached_from`, so `source_lines.intended_unit_id` goes on recording
        both readings - which is what lets the editor show the operator what
        they overrode, on every later parse and not only on the one where they
        said it.
        """
        wanted = self._unit_named(fix.value or "")
        if wanted is None:
            self.unplaced.append((fix, NOT_OPEN_HERE.format(value=fix.value)))
            return False
        self._resolve_pending(wanted)
        self._pop_to(wanted)
        self._append_text(wanted, line, text)
        self._record("text", wanted)
        if would_be is not wanted:
            self.assignments[-1].reattached_from = would_be
        return True

    def _start_interlude(self, fix: Any, line: PdfLine, text: str) -> bool:
        """Set this line down as text of a provision, between two of its items.

        Returns whether it did.  Drafting sometimes breaks an enumeration with
        words that belong to the provision holding it rather than to the item
        above: a definition ("– zwane także środkami trwałymi;") after pkt 3 of
        art. 16a ust. 2, with pkt 4 still to come.  A unit has only its
        introduction, its own text and its common part, and the last is
        printed after *every* item, so there is nowhere in those three to keep
        words that stand between two of them.  They become a child instead -
        the one thing in the tree that has a position among its siblings.

        Nothing reads this off a line.  A line returning to the provision's
        column is most often a punkt set flush left - `test_builder` pins the
        PCC's "zakładowego;" - and geometry cannot say otherwise, so only a
        person who has looked says a line is one.  A provision with no item
        yet is refused: there would be nothing for the words to interrupt.
        """
        wanted = self._unit_named(fix.value or "", anywhere=True)
        if wanted is None:
            self.unplaced.append((fix, NOT_OPEN_HERE.format(value=fix.value)))
            return False
        if not wanted.children:
            self.unplaced.append((fix, NO_ENUMERATION.format(value=fix.value)))
            return False
        # Anything held back was waiting to learn whether this provision's
        # enumeration had closed; a line that sits inside it says that it had not.
        self._resolve_pending(wanted)
        self._pop_to(wanted)
        position = str(len(wanted.children))
        unit = Unit(
            unit_type="interlude",
            number=position,
            number_raw=position,
            page_from=line.page,
            page_to=line.page,
            content_level=wanted.content_level,
        )
        wanted.children.append(unit)
        self.stack.append(unit)
        self._append_text(unit, line, text)
        self._record("text", unit)
        return True

    def _wraps_a_reference(self, text: str) -> bool:
        """Whether this line is the tail of a reference the line before began.

        "…o którym mowa w art. 24" / "§ 5." is one reference to art. 24 § 5
        that the typesetting broke before its last word.  A line that is *only*
        a marker, following one that ends on a citation with no punctuation to
        close it, is that tail - not a provision, whose marker is followed by
        its text.  The Ordynacja's art. 14p § 1 was left empty by exactly this,
        and the KKS's art. 125 § 4 lost its last words and § 5 gained a second
        marker.
        """
        before = self._last_text
        if not before:
            return False
        # A reference that stops on the word and still wants its number - "...
        # art. 2 ust. 1 pkt" - takes whatever number opens the next line, with
        # or without text after it (the akcyza's "pkt" / "20. Wyrób uważa się").
        # Checked before the sentence-closing guard because the abbreviation's
        # own full stop ("w lit.", "poz.") would otherwise read as the end of
        # a sentence and let the continuation open a phantom unit.
        if _ENDS_ON_A_BARE_REFERENCE.search(before) and _OPENS_WITH_A_NUMBER.match(text):
            return True
        if _CLOSES_A_SENTENCE.search(before):
            return False
        return bool(_LONE_MARKER.match(text) and (_ENDS_ON_A_CITATION.search(before)
                                                   or _ENDS_ON_A_REFERENCE_PHRASE.search(before)))

    def _consume_markers(self, text: str, level: int) -> list[Marker]:
        """Read the chain of markers a line opens with, e.g. ``Art. 12. 1.``."""
        if self._wraps_a_reference(text):
            return []
        markers: list[Marker] = []
        rest = text
        allowed: tuple[str, ...] | None = None
        while len(markers) < 3:
            allow_section = level <= 1 or bool(markers) or (
                not markers and self._is_next_section(rest))
            allow_letter = level >= 1 or bool(markers)
            # The bracket wraps a provision from its own marker onward.  It
            # usually stands in front of the line's first marker, but the
            # Ordynacja prints "Art. 86b. [§ 1." - the article plain and the
            # paragraph inside the bracket - so any marker of the chain may
            # carry one.
            marker = _match_bracketed_marker(rest, allow_section=allow_section,
                                             allow_letter=allow_letter)
            if marker is None:
                break
            if allowed is not None and marker.unit_type not in allowed:
                break
            if not markers and marker.unit_type in HANGING and not self._marker_fits(marker, level):
                break
            if (not markers and marker.unit_type == "section"
                    and not OPENS_A_PROVISION.match(rest[marker.length:].lstrip())):
                # An ordinal that wrapped onto a line start, not an ustęp - see
                # `OPENS_A_PROVISION`.  Only for a bare number opening the line:
                # chained after "Art. 134." there is no running text for an
                # ordinal to have come from, so that reading is unambiguous.
                break
            markers.append(marker)
            rest = rest[marker.length:].lstrip()
            allowed = INLINE_CHAIN.get(marker.unit_type)
            if not allowed or not rest:
                break
        return markers

    def _is_next_section(self, text: str) -> bool:
        """Whether the line opens the very ustęp that follows the last one read.

        The scans of the nineties are set with a first-line indent deeper than
        the wrapped lines, so the ladder puts `Art. 1. 1.` and the `2.` under
        it at the same step, and a number that sits deeper than the first step
        is refused as an ustęp (`allow_section` above) - the next ustęp then
        stays inside the last one's text, and every later edit aimed at
        it finds nothing.  A number that is exactly the next one of the open
        article is not a stray ordinal, whatever column it stands in.
        """
        # An ustęp that comes in with the next change opens with its bracket ("<3. W
        # sprawach ..."); the bracket is no part of the number, and with it in the way
        # the ustęp stayed inside the text of the one before (DU/2006/1635, art. 1).
        match = re.match(r"[<\[]?\s?(\d{1,3})\.\s+\S", text)
        if match is None:
            return False
        article = next((u for u in reversed(self.stack) if u.unit_type == "article"), None)
        if article is None:
            return False
        sections = [u for u in article.children if u.unit_type == "section"]
        if not sections or not sections[-1].number.isdigit():
            return False
        return int(match.group(1)) == int(sections[-1].number) + 1

    def _marker_fits(self, marker: Marker, level: int) -> bool:
        """Reject a hanging marker that sits at the wrong indentation.

        A dash opening the *common part* of a punkt sits one step to the left of
        where a tiret belonging to the current litera would sit, and that is the
        only thing telling the two apart.
        """
        if self._find_parent_by_level(level) is not None:
            return True
        # No open unit owns this column: accept only if we are not currently
        # deeper than the marker claims to be.
        innermost = next(
            (u for u in reversed(self.stack[1:]) if u.unit_type in CONTENT_LEVEL), None
        )
        if (marker.unit_type == "point" and marker.number == "1" and innermost is not None
                and innermost.unit_type in ("article", "section", "paragraph")
                and not any(c.unit_type == "point" for c in innermost.children)
                and (not innermost.own_text().strip()
                     or innermost.own_text().rstrip().endswith(":"))):
            # The first point of a list the article's (or ustęp's) own sentence
            # opens with a colon (a sentence still held back reads as empty) - `Art. 2. Użyte w ustawie określenia
            # oznaczają:` - stands one step in from it, which is a child's
            # place, not a dash that overshot.  Refused as such, the whole list
            # stayed inside the sentence that introduces it.
            return True
        return innermost is None or level <= innermost.content_level

    # ------------------------------------------------------------------ close

    def finish(self) -> Unit:
        self._resolve_pending(None)
        # A span still open at the end of the act was never closed either - see
        # `_open_span`.
        self._drop_unclosed_span()
        while len(self.stack) > 1:
            self._finish(self.stack.pop())
        self._finish(self.root)
        # A preamble is prose.  Stray fragments of the title block are not, and
        # must not be dressed up as one.
        preamble_text = join_wrapped(self._preamble_lines, self.vocabulary)
        by_index = {a.line_index: a for a in self.assignments}
        if len(preamble_text) >= 40 and len(preamble_text.split()) >= 6:
            preamble = Unit(
                unit_type="preamble",
                text=superscript_indices(preamble_text),
                content_level=0,
                page_from=min(self._preamble_pages, default=0),
                page_to=max(self._preamble_pages, default=0),
            )
            self.root.children.insert(0, preamble)
            for index in self._preamble_lines_at:
                by_index[index].unit = preamble
        else:
            # The buffer is discarded, so those lines went nowhere.  Saying so is
            # the whole point: text dropped in silence is what we are hunting.
            for index in self._preamble_lines_at:
                by_index[index].role = "orphan"
        self.root.text = None
        self.root.intro_text = None
        return self.root


# --------------------------------------------------------------------------- #
# annexes
# --------------------------------------------------------------------------- #


def _plain_text(lines: list[PdfLine]) -> list[str]:
    """Lines that stand in no ruled table, as text: their tables read from the gaps between their words."""
    out: list[str] = []
    at = 0
    for start, end in table_runs(lines):
        rows = read_table(lines[start:end])
        if rows is None:
            continue
        out.extend(ln.text for ln in lines[at:start])
        out.extend(rows)
        at = end
    out.extend(ln.text for ln in lines[at:])
    return out


def _annex_text(lines: list[PdfLine]) -> str | None:
    """An annex's lines as its text: the ruled tables as their grids (`read_grid`), the rest as before.

    A ruled table is read from its rules, so its cells come out as the cells the PDF
    draws; the text beside it, as printed, goes on after its rows.  Lines outside any
    ruled table keep the reading they always had (`_plain_text`).
    """
    out: list[str] = []
    at = 0
    for table in ruled_tables(lines):
        out.extend(_plain_text(lines[at:table.start]))
        rows, beside = read_grid(table.parts)
        out.extend(rows)
        out.extend(beside)
        out.extend(_plain_text(table.between))
        at = table.end
    out.extend(_plain_text(lines[at:]))
    return "\n".join(out).strip() or None


def _build_annexes(
    lines: list[PdfLine], offsets: list[int]
) -> tuple[list[Unit], list[LineAssignment]]:
    """Annexes are tables far more often than prose, so they are kept verbatim.

    Splitting them into editorial units would invent a structure that is not
    there; instead each ``Załącznik nr N`` becomes one unit whose text preserves
    the original line breaks.
    """
    annexes: list[Unit] = []
    assignments: list[LineAssignment] = []
    current: Unit | None = None
    buf: list[PdfLine] = []

    def flush() -> None:
        nonlocal buf
        if current is not None:
            current.text = _annex_text(buf)
        buf = []

    for line, index in zip(lines, offsets):
        m = ANNEX_RE.match(line.text)
        opens = bool(m) and (line.bold or line.centered or line.x0 > ANNEX_HEADING_X0)
        if (opens and not line.text.lower().startswith("załączniki do")
                and current is not None and not current.number
                and len(buf) <= 2 and all(len(held.text) < 40 for held in buf)
                and not (m.group("num") or "").strip()):
            # The heading of an unnumbered annex, again, with at most a short line
            # between - the issuer's name set in the margin column: a
            # regulation's annex is headed `Załącznik do rozporządzenia` and the
            # typesetting sets the issuer and the date beside it as lines of the
            # same stamp, so the heading is read twice, the second time longer.
            # It is the same annex, not a second one - two units where there is
            # one are two units to replace when a later text replaces it.
            longer = (m.group("bracket") or "") + line.text[m.end():].strip(" .:–-")
            if longer.startswith(current.heading or "") or not current.heading:
                current.heading = longer or current.heading
            current.page_to = line.page
            assignments.append(LineAssignment(index, "annex", current))
            continue
        if opens and not line.text.lower().startswith("załączniki do"):
            flush()
            number = (m.group("num") or "").strip()
            # `label` (derived from `number`) already reconstructs the "Załącznik
            # nr N" marker - keep only what follows it here, or a duplicate of the
            # marker would be rendered wherever label and heading are both shown.
            suffix = (m.group("bracket") or "") + line.text[m.end():].strip(" .:–-")
            current = Unit(
                unit_type="annex",
                number=number,
                number_raw=number,
                heading=suffix or None,
                page_from=line.page,
                page_to=line.page,
            )
            annexes.append(current)
            assignments.append(LineAssignment(index, "heading", current, [current]))
            continue
        if current is None:
            # Before the first "Załącznik nr N" comes the caption over the whole
            # annex block ("Załączniki do ustawy z dnia ..."). It heads the
            # section rather than belonging to any one annex, so it is recorded
            # as such - visible in the provenance, but not a lost provision.
            assignments.append(LineAssignment(index, "annex_header"))
            continue
        buf.append(line)
        current.page_to = line.page
        assignments.append(LineAssignment(index, "annex", current))
    flush()
    return annexes, assignments


def annexes_of(lines: list) -> list[tuple[Unit, list]]:
    """Each annex found in `lines`, with the lines it was made of.

    For a regulation that orders one of its own annexes to replace an annex
    of another - `załącznik do rozporządzenia otrzymuje brzmienie
    określone w załączniku do niniejszego rozporządzenia` - the new annex is
    built here by the code that builds every annex, from the lines it is printed
    in, so the replacement is the annex a consolidated text would print and not
    an approximation of it.
    """
    annexes, assignments = _build_annexes(lines, list(range(len(lines))))
    made: dict[int, list] = {id(annex): [] for annex in annexes}
    for assignment in assignments:
        if assignment.unit is not None and id(assignment.unit) in made:
            made[id(assignment.unit)].append(lines[assignment.line_index])
    return [(annex, made[id(annex)]) for annex in annexes]


# --------------------------------------------------------------------------- #
# entry point
# --------------------------------------------------------------------------- #


#: Below this share of flush-left continuations, the document is taken to
#: outdent its markers.  The separation is stark rather than marginal: the
#: older consolidated texts run under 1%, the modern ones around 40%.
FLUSH_LEFT_SHARE = 0.05

#: Too few marker lines to judge a convention from.
CONVENTION_EVIDENCE = 50

#: The levels a ladder describes, outermost first.
RANKED_LEVELS = ("section", "point", "letter", "tiret", "double_tiret")


def markers_are_outdented(lines: list[PdfLine]) -> bool:
    """Whether a unit's own text is set *deeper* than the marker opening it.

    The Sejm's modern consolidated texts indent the line a unit starts on and
    return its continuation flush left, so a line starting further left than the
    unit currently open closes it - which is exactly how a *część wspólna* is
    recognised.  Their older typesetting does the reverse: the marker hangs out
    to the left and the text is indented beneath it.

    Read with the wrong assumption an enumeration disappears.  Its punkty sit a
    step deeper than the ustęp's content column is believed to be, no open unit
    owns that column, and every one of them is taken for running text - so the
    list collapses into the provision that introduced it.

    The two conventions are told apart by what follows a marker: under the
    modern one roughly two lines in five return flush left, under the older one
    almost none ever do.
    """
    deeper = flush = 0
    for opener, following in zip(lines, lines[1:]):
        if opener.centered or following.centered:
            continue
        if not match_marker(opener.text.strip(), allow_section=True, allow_letter=True):
            continue
        if match_marker(following.text.strip(), allow_section=True, allow_letter=True):
            continue
        if following.x0 > opener.x0 + 2:
            deeper += 1
        elif following.x0 < opener.x0 - 2:
            flush += 1
    total = deeper + flush
    return total >= CONVENTION_EVIDENCE and flush < total * FLUSH_LEFT_SHARE


def marker_columns(lines: list[PdfLine]) -> list[float]:
    """One column per level, taken from the markers that open each kind of unit.

    Where markers are outdented, clustering every left edge counts the
    continuation columns as levels of their own, doubling the apparent depth -
    and the columns are not tidy either: in the 2011 consolidated text punkty
    begin at both x=79 and x=85 while a *część wspólna* dash sits at x=72
    between them, so no purely geometric clustering separates them.

    What does separate them is knowing which *kind* of unit each marker opens.
    Taking the commonest column per kind, in nesting order, gives one column per
    level by construction.
    """
    per_type: dict[str, Counter[int]] = {}
    for line in lines:
        if line.centered:
            continue
        marker = match_marker(line.text.strip(), allow_section=True, allow_letter=True)
        if marker and marker.unit_type in RANKED_LEVELS:
            per_type.setdefault(marker.unit_type, Counter())[round(line.x0)] += 1

    columns: list[float] = []
    for unit_type in RANKED_LEVELS:
        counts = per_type.get(unit_type)
        if not counts or sum(counts.values()) < 10:
            continue
        column = float(counts.most_common(1)[0][0])
        # Levels only ever move right; one that does not is the same column
        # reached by a rarer unit type, not a level of its own.
        if not columns or column > columns[-1] + 4:
            columns.append(column)
    return columns


def build_tree(doc: PdfDocument, fixes: Any = None) -> ParseResult:
    """Read the document into a tree, replaying whatever a person corrected.

    `fixes` is a `corrections.Placement` - the corrections on this file already
    matched to the lines they concern.  Passing none is the ordinary case and
    parses exactly as this always did, which is what keeps a first import, and
    every act nobody has corrected, on the untouched path.

    Five passes, each its own function below: the body lines are fed to the
    builder, the annexes are appended verbatim, every line the builder never
    saw is accounted for, the formula blocks are remembered for the web view,
    and the finished tree gets its paths and citations.
    """
    builder = _feed_body(doc, fixes)
    root = builder.finish()

    annex_at = [i for i, ln in enumerate(doc.lines) if ln.kind == "annex"]
    annexes, annex_assignments = _build_annexes(doc.annex_lines, annex_at)
    root.children.extend(annexes)
    assignments = sorted(
        builder.assignments + annex_assignments, key=lambda a: a.line_index
    )
    assignments = _account_unfed_lines(doc, assignments)
    _attach_blocks(doc, assignments)
    _finalise_paths(root)

    # The one correction that works on the finished tree rather than on a
    # decision inside the builder: a wording the lines cannot express.  After
    # `finalise`, so a lapse can name the provision it failed to find.
    lapsed = list(builder.unplaced)
    if fixes is not None:
        lapsed.extend(apply_wording(root, fixes.wording))

    result = ParseResult(
        root=root,
        assignments=assignments,
        warnings=[],
        lapsed=lapsed,
        stats=_parse_stats(doc, builder, root),
    )
    result.warnings.extend(validate(root))
    # A citation the typesetting never closed is not a detail of the parse.
    # It used to be invisible twice over: the builder suppressed every article
    # header after it and said nothing, and `_open` returns before the line
    # can even be recorded as `swallowed`, so the lines it swallowed were
    # indistinguishable from ordinary continuation text.  Both ends are said
    # here - what had to be broken, and what was still open at the end of the
    # file - and `verify.content._check_unclosed_citation` asks the same
    # question of the stored text so there is something to settle.
    for page, text in builder._citation.healed:
        result.warnings.append(
            f"cytat otwarty wcześniej zamknięto na nagłówku artykułu "
            f"(s. {page}): {text[:60]}")
    if builder._citation.left_open:
        result.warnings.append(
            "plik kończy się otwartym cytatem - część nagłówków mogła zostać "
            "pominięta")
    return result


def _feed_body(doc: PdfDocument, fixes: Any) -> TreeBuilder:
    """A builder that has read every body line, in the convention the
    document is set in - see `markers_are_outdented`."""
    outdented = markers_are_outdented(doc.body_lines)
    ladder = doc.indent_ladder
    if outdented:
        columns = marker_columns(doc.body_lines)
        if len(columns) >= 2:
            ladder = columns
    builder = TreeBuilder(ladder, doc.vocabulary, outdented=outdented, fixes=fixes)
    # Indices are into `doc.lines`, so every assignment points at a real line of
    # the PDF and the passes that follow can be merged into one ordered record.
    #
    # A line the page-furniture pass set aside is fed all the same where the
    # operator said it is the act's text (`line_skip` = `czytaj`): the pass
    # recognises a running head by where it sits and how often it repeats, and
    # a short sentence at the foot of a page can pass both tests.  It is fed in
    # file order, among the body lines, so it lands where the page prints it.
    # The indentation ladder above is still measured on the body alone - one
    # line cannot move it, and measuring it after the corrections would make
    # it depend on them.
    fed = [i for i, ln in enumerate(doc.lines)
           if ln.kind == "body" or _read_anyway(fixes, i, ln)]
    following = {a: doc.lines[b] for a, b in zip(fed, fed[1:])}
    for index, line in enumerate(doc.lines):
        if line.kind == "body" or _read_anyway(fixes, index, line):
            builder.feed(line, index, following.get(index))
        elif line.kind == "annex" and fixes is not None:
            # Annexes are kept verbatim by `_build_annexes`, which reads no
            # corrections; one placed on an annex line would otherwise look
            # accepted and do nothing.
            builder.unplaced.extend((fix, ANNEX_LINE) for fix in fixes.at(index))
    return builder


def _read_anyway(fixes: Any, index: int, line: PdfLine) -> bool:
    if fixes is None or line.kind == "annex":
        return False
    return any(f.kind == "line_skip" and f.value == READ for f in fixes.at(index))


#: Which role a line the tree builder never sees is recorded under.
_ROLE_BY_KIND = {
    "footnote": "footnote",
    "margin": "margin",
    "header": "running_head",
    "footer": "running_head",
    "front_matter": "front_matter",
}


def _account_unfed_lines(
    doc: PdfDocument, assignments: list[LineAssignment],
) -> list[LineAssignment]:
    """Every line the tree builder never saw, given a role of its own.

    A footnote, a margin note, running-page furniture, or the notice
    that precedes the act - so that a line dropped by a future change in
    classification shows up as an orphan instead of just disappearing.
    """
    fed = {a.line_index for a in assignments}
    extra: list[LineAssignment] = []
    for i, line in enumerate(doc.lines):
        if i in fed:
            continue
        role = _ROLE_BY_KIND.get(line.kind)
        if role is None:
            continue
        note_number = None
        if role == "footnote":
            note_number = doc.footnote_line_numbers.get(i)
        elif role == "margin":
            note_number = doc.margin_line_numbers.get(i)
        extra.append(LineAssignment(line_index=i, role=role, note_number=note_number))
    return sorted(assignments + extra, key=lambda a: a.line_index)


def _attach_blocks(doc: PdfDocument, assignments: list[LineAssignment]) -> None:
    """Remember how a formula block is laid out, for the web view alone.

    A formula collapsed to one synthetic line (`polish_law_toolkit.pdf.blocks`) still
    feeds its unit's `text`/`intro_text` like any continuation line - that is
    what keeps FTS, diffing and exports working unmodified.  This is the one
    place that also remembers *how* to lay it out.
    """
    for a in assignments:
        if a.unit is None:
            continue
        line = doc.lines[a.line_index]
        if line.block:
            a.unit.blocks.append(
                {"kind": line.block, "parts": list(line.block_parts), "text": line.text}
            )


def _finalise_paths(root: Unit) -> None:
    """Depth, citation and path for every unit - see `Unit.finalise`.

    One set shared across the top level, so that two annexes printed under
    the same number - the ones in force and the ones taking effect later -
    end up separately addressable instead of colliding; and one for every
    basic unit in the act, for the same reason one level down.
    """
    top_level: set[str] = set()
    basic: set[str] = set()
    for i, child in enumerate(root.children, start=1):
        child.ordinal = i
        child.finalise(taken=top_level, basic_taken=basic)


def _parse_stats(doc: PdfDocument, builder: TreeBuilder, root: Unit) -> dict[str, Any]:
    counts: dict[str, int] = {}
    for unit in root.walk():
        if unit is root:
            continue
        counts[unit.unit_type] = counts.get(unit.unit_type, 0) + 1
    return {
        "unit_counts": counts,
        "total_units": sum(counts.values()),
        "title_lines": builder._title_lines,
        "title_footnote_refs": builder._title_footnote_refs,
        "indent_ladder": doc.indent_ladder,
        "pages": doc.page_count,
        "body_lines": len(doc.body_lines),
        "annex_lines": len(doc.annex_lines),
        "footnotes": len(doc.footnotes),
    }


def _last_item(parent: Unit) -> Unit | None:
    """The last item of a provision's enumeration, ignoring interludes.

    An interlude is text standing between two items, not an item: the point
    that follows it is numbered and typed against the one before it.
    """
    return next((c for c in reversed(parent.children) if c.unit_type != "interlude"), None)


def validate(root: Unit) -> list[str]:
    """Cheap sanity checks that surface a mis-parse instead of hiding it."""
    warnings: list[str] = []
    articles = [u for u in root.walk() if u.unit_type == "article"]
    for prev, nxt in zip(articles, articles[1:]):
        if not follows("article", prev.number_raw or "", nxt.number_raw or ""):
            warnings.append(f"Article numbering not increasing: {prev.label} -> {nxt.label}")
    empty = [
        u.citation
        for u in root.walk()
        if u.unit_type in CONTENT_LEVEL and not u.children and not u.own_text()
    ]
    if empty:
        warnings.append(f"{len(empty)} unit(s) have no text, e.g. {', '.join(empty[:5])}")
    return warnings
