"""Text in a provision that is not the act's, and act text that is not in one.

Two findings an audit against an independent reading of the PDFs turned up,
and that none of the other checks could see because both happen *before*
anything they compare:

* `foreign_insertions` - words of a margin note, or a heading, spliced into
  the wording of a provision.  The words are on the page, so the provision
  still matches its own source lines word for word; what gives them away is
  their shape.
* `edge_text` - a line the classifier set aside as a page head or foot that
  has none of the shapes such a line has.  Everything downstream reads only
  the lines that were let through, so a sentence deleted this way leaves no
  trace in any comparison.

Both are reported as findings to look at, not as verdicts: each shape below
has a legitimate twin somewhere, and the reviewer's approval is what settles
it.  The aim is that a lost or foreign sentence cannot pass unseen.
"""

from __future__ import annotations

import re
from typing import Any, Mapping, Sequence

from ..pdf.model import PRINT_DATE_SHAPES
from .model import Difference, SourceLine, field
from .reading import _finding, _lines_by_unit

# --------------------------------------------------------------------------- #
# foreign words inside a provision
# --------------------------------------------------------------------------- #

#: Shapes of a Kancelaria Sejmu margin note, which says when a change takes
#: effect ("Nowe brzmienie ust. 6a oraz dodany ust. 6b w art. 82 wejdą w życie
#: z dn. 1.10.2026 r. (Dz. U. z 2026 r. poz. 846)").  The abbreviation "dn."
#: and a date in figures are the note's own style; an act spells the day out
#: ("z dniem 1 stycznia 2026 r.").
_MARGIN_NOTE_SHAPES = (
    re.compile(r"\bwejd(?:zie|ą)\s+w\s+życie\s+z\s+dn\."),
    re.compile(r"\bdn\.\s*\d{1,2}\.\d{1,2}\.\d{4}"),
    # The note's date and the opening of its citation, without the "dn."
    # that a split note leaves on the line before.
    re.compile(r"\b\d{1,2}\.\d{2}\.\d{4}\s*r\.\s*\(Dz\."),
    re.compile(r"(?<![„\"])\bNowe brzmienie\b"),
    re.compile(r"(?<![„\"])\b(?:Dodany|Dodane|Dodana|Zmiana w|Zmiany w|Uchylony w)\s+"
               r"(?:pkt|ust|art|lit|§|zdanie|tiret)\b"),
)

#: A word run straight into the abbreviation of a unit, with no space -
#: `określonychust. 6a`.  That is a note's first word glued to the end of a
#: body line.  Four letters before it at least: an old issue drops the space
#: after a one-letter preposition (`wart. 5`, `zust. 2`), which is its own
#: typesetting and not this.
_GLUED_UNIT = re.compile(r"[a-ząćęłńóśźż]{4,}(?:ust|pkt|art|lit)\.\s*\d")

#: A heading printed inside the wording of a provision - one behind a bracket
#: (`<Rozdział 1ca`), or a heading word, its number and a capitalised title
#: (`Rozdział 3a Struktury hybrydowe`).  A text that quotes another act's wording quotes headings like
#: this, which is why anything inside an open „…” is left alone.
_HEADING_IN_TEXT = re.compile(
    r"(?:[<\[](?:DZIAŁ|Dział|ROZDZIAŁ|Rozdział|ODDZIAŁ|Oddział|TYTUŁ|Tytuł|KSIĘGA|Księga|CZĘŚĆ|Część)"
    r"\s+[\dIVXLCDM]"
    r"|(?:DZIAŁ|ROZDZIAŁ|Rozdział|ODDZIAŁ|Oddział)\s+(?:\d+[a-z]{0,3}|[IVXLCDM]+[A-Za-z]{0,2})"
    r"\s+[A-ZĄĆĘŁŃÓŚŹŻ][a-ząćęłńóśźż])")


def _inside_quotation(text: str, at: int) -> bool:
    """Whether position `at` falls inside a „…” opened earlier in `text`."""
    before = text[:at]
    return before.count("„") > before.count("”")


#: What Word prints into a text for a field it could not fill (K17.2), wherever
#: it stands - `pdf.artefakty` cuts it off the head of a line, this finds one
#: that got through in the middle of a wording, or from a text read before the
#: cut existed.
_WORD_ERRORS = (
    "Nie znaleziono żadnych pozycji spisu treści",
    "Błąd! Nie można odnaleźć źródła odwołania",
    "Błąd! Nie można odnaleźć źródła odsyłacza",
    "Błąd! Nie zdefiniowano zakładki",
)

#: A run of this many words of a stored margin note, found in a provision, is
#: that note spliced in (K17.1) - whatever shape it has.
_NOTE_RUN = 7


def _note_runs(notes: Sequence[str]) -> set[tuple[str, ...]]:
    runs: set[tuple[str, ...]] = set()
    for note in notes:
        words = re.findall(r"\w+", note.lower())
        for i in range(len(words) - _NOTE_RUN + 1):
            runs.add(tuple(words[i:i + _NOTE_RUN]))
    return runs


def _note_hit(wording: str, runs: set[tuple[str, ...]]) -> int | None:
    """Where in `wording` a run of a stored note starts, outside a quotation."""
    if not runs:
        return None
    found = list(re.finditer(r"\w+", wording.lower()))
    words = [m.group() for m in found]
    for i in range(len(words) - _NOTE_RUN + 1):
        if tuple(words[i:i + _NOTE_RUN]) in runs and not _inside_quotation(wording, found[i].start()):
            return found[i].start()
    return None


#: How many words of a running head or other set-aside line make a splice.  Shorter
#: than for a note, because a running head is short and the digits in it are
#: replaced (page numbers differ on every page), so what is left is distinctive.
_ASIDE_RUN = 4
_ASIDE_ROLES = frozenset({"running_head", "front_matter", "signature"})


def _aside_words(text: str) -> list[str]:
    return [re.sub(r"\d+", "#", w) for w in re.findall(r"\w+", text.lower())]


def _aside_runs(lines: Sequence[SourceLine]) -> set[tuple[str, ...]]:
    """Runs of words of the lines the importer set aside as page furniture (K17.1)."""
    runs: set[tuple[str, ...]] = set()
    for line in lines:
        if line.role not in _ASIDE_ROLES:
            continue
        # Only what is recognisably page furniture: in a scanned issue the roles
        # "running_head" and "front_matter" also hold sentences of the act, and
        # measured on the stored library that made 945 findings where there were 50.
        if not any(shape.match((line.text or "").strip()) for shape in FURNITURE_SHAPES):
            continue
        words = _aside_words(line.text or "")
        if len([w for w in words if w != "#"]) < 3:
            continue
        for i in range(len(words) - _ASIDE_RUN + 1):
            runs.add(tuple(words[i:i + _ASIDE_RUN]))
    return runs


def _aside_hit(wording: str, runs: set[tuple[str, ...]]) -> int | None:
    if not runs:
        return None
    found = list(re.finditer(r"\w+", wording.lower()))
    words = [re.sub(r"\d+", "#", m.group()) for m in found]
    for i in range(len(words) - _ASIDE_RUN + 1):
        window = tuple(words[i:i + _ASIDE_RUN])
        if window in runs and sum(w != "#" for w in window) >= 3 and not _inside_quotation(wording, found[i].start()):
            return found[i].start()
    return None


def foreign_insertions(rows: Sequence[Mapping[str, Any]],
                       lines: Sequence[SourceLine] = (),
                       notes: Sequence[str] = ()) -> list[Difference]:
    """Provisions whose wording carries a margin note's words or a heading.

    `notes` are the margin notes the program stored.  A run of their words in a
    provision is a splice however it is shaped (K17.1), which the list of shapes
    below cannot say for a note it has never met.

    The 2009 excise act stored art. 82 ust. 6a as "w terminach
    określonychust. 6a oraz w przepisach … nadpłatę art. 82 wejdą w podatku
    … ustawy z dnia 1.10.2026 r. (Dz. 29 sierpnia 1997 r." - a line of the
    margin note clustered into each body line beside it.  The provision still
    matched its own source lines, because the source lines carried the very
    same splice, so nothing reported it.
    """
    by_unit = _lines_by_unit(lines)
    runs = _note_runs(notes)
    aside = _aside_runs(lines)
    out: list[Difference] = []
    for row in rows:
        group = by_unit.get(row["id"])
        found = 0
        for name in ("intro_text", "text", "outro_text", "heading"):
            wording = field(row, name) or ""
            if not wording:
                continue
            hits = _all_hits(wording)
            note = _note_hit(wording, runs)
            if note is not None:
                hits.append(note)
            furniture = _aside_hit(wording, aside)
            if furniture is not None:
                hits.append(furniture)
            hits.extend(wording.find(m) for m in _WORD_ERRORS if m in wording)
            # Every splice in the provision is its own finding (K17.3), so a provision
            # with two of them shows two highlights and a person is not told about one
            # while the other goes on unseen.  Hits a few characters apart are one.
            kept: list[int] = []
            for hit in sorted(set(hits)):
                if not kept or hit - kept[-1] > 60:
                    kept.append(hit)
            for hit in kept[:6 - found]:
                start = max(0, hit - 40)
                out.append(_finding(
                    "foreign_text", row, group[0] if group else None,
                    f"obcy fragment w treści: „…{wording[start:hit + 60]}…”"))
                found += 1
            if not kept:
                # A match the quotation hid is not a splice - but it is shown (K17.5),
                # in the explained tab, so the rule that skips it can be looked at.
                quoted = _quoted_hit(wording)
                if quoted is not None and not found:
                    out.append(_finding(
                        "foreign_quoted", row, group[0] if group else None,
                        f"w cytacie z ustawy zmienianej: „…{wording[max(0, quoted - 40):quoted + 60]}…”"))
                    break
    return out


def _quoted_hit(wording: str) -> int | None:
    """The first foreign-looking shape that stands inside a quotation, if any."""
    for pattern in (*_MARGIN_NOTE_SHAPES, _GLUED_UNIT, _HEADING_IN_TEXT):
        for m in pattern.finditer(wording):
            if _inside_quotation(wording, m.start()):
                return m.start()
    return None


def _all_hits(wording: str) -> list[int]:
    """Every foreign-looking shape that does not stand inside a quotation."""
    return [m.start()
            for pattern in (*_MARGIN_NOTE_SHAPES, _GLUED_UNIT, _HEADING_IN_TEXT)
            for m in pattern.finditer(wording)
            if not _inside_quotation(wording, m.start())]


def _first_hit(wording: str) -> int | None:
    for pattern in (*_MARGIN_NOTE_SHAPES, _GLUED_UNIT, _HEADING_IN_TEXT):
        for m in pattern.finditer(wording):
            if not _inside_quotation(wording, m.start()):
                return m.start()
    return None


# --------------------------------------------------------------------------- #
# act text dropped at the edge of the page
# --------------------------------------------------------------------------- #

#: What a page head or foot actually says, in every house style met so far:
#: the page stamp (`©Kancelaria Sejmu s. 3/50`), the journal's own head
#: (`Dziennik Ustaw – 3 – Poz. 191`, or its right half `—Poz. 535` a gutter cut
#: off), a print-run date in any of its spellings, a bare page number.
FURNITURE_SHAPES = (
    re.compile(r"^©?\s*Kancelaria\s+Sejmu\b", re.I),
    re.compile(r"^(?:Dziennik\s+Ustaw|Monitor\s+Polski)\b", re.I),
    re.compile(r"^[—–-]?\s*Poz\.\s*\d+(?:\s*(?:i|,)\s*\d+)*\s*$", re.I),
    # The print date and the stamp's second half - the classifier's own shapes.
    *PRINT_DATE_SHAPES,
    re.compile(r"^[—–-]?\s*\d{1,4}\s*[—–-]?$"),
    # The column numbers a ruled table repeats at the top of every page it
    # runs onto ("1 2 3"), and a lone rule glyph.
    re.compile(r"^[\d\s/|]+$"),
)

#: The kinds a line the classifier set aside at the page's edge is stored as.
_EDGE_KINDS = ("header", "footer")

#: Below this share of the document's pages, a repeated edge line is not the
#: page's furniture - the same threshold `pdf.lines.FURNITURE_PAGE_SHARE`
#: holds the classifier to, repeated here so the check does not share the
#: very rule it is checking.
_EDGE_SHARE = 0.4


def edge_text(lines: Sequence[SourceLine], page_count: int) -> list[Difference]:
    """Lines dropped as a page head or foot that look like the act's text.

    A line with none of the furniture shapes above, and on fewer than
    `_EDGE_SHARE` of the pages, is reported with the provision it would have
    continued - the one before it in reading order.  That is how the KKS
    sanctions, `§ 3. Minister właściwy …` of the Ordynacja and three chapter
    headings of the GloBE act disappeared: 155 lines across 32 texts, and no
    check said a word, because every check compares only what was kept.
    """
    pages_of: dict[str, set[int]] = {}
    for line in lines:
        if line.kind in _EDGE_KINDS:
            pages_of.setdefault(line.text.strip(), set()).add(line.page)
    total = max(page_count, 1)
    out: list[Difference] = []
    previous_unit: Any = None
    for line in sorted(lines, key=lambda ln: ln.ordinal):
        if line.unit_id is not None:
            previous_unit = line.unit_id
        if line.kind not in _EDGE_KINDS:
            continue
        text = line.text.strip()
        if not text or any(shape.match(text) for shape in FURNITURE_SHAPES):
            continue
        if len(pages_of.get(text, ())) >= _EDGE_SHARE * total:
            continue
        out.append(Difference(
            unit_id=previous_unit,
            page=line.page,
            kind="edge_text",
            source_text=text,
            stored_text="wiersz pominięty jako nagłówek lub stopka strony",
            line_x0=line.x0, line_y0=line.y0, line_x1=line.x1, line_y1=line.y1,
        ))
    return out
