"""Findings about the order and the boundaries of what was read.

These do not compare two strings.  They ask whether the *shape* of what was
stored can be right at all, which is the question a per-unit text diff cannot
ask: a line filed under the wrong unit is compared against the field it was
filed into, so both sides agree by construction and nothing is reported.

They are reported as `Difference`s all the same.  For these kinds
`source_text` is the PDF's own line - what to look at, and what the viewer's
find box will match - and `stored_text` says what became of it.
"""

from __future__ import annotations

import re
from typing import Any, Mapping, Sequence

from ..parsing.markers import OwnArticleColumn
from ..text import QuoteSpan
from ..tree import group_children
from .model import Difference, SourceLine, field


def _lines_by_unit(lines: Sequence[SourceLine]) -> dict[Any, list[SourceLine]]:
    by_unit: dict[Any, list[SourceLine]] = {}
    for line in lines:
        if line.unit_id is not None:
            by_unit.setdefault(line.unit_id, []).append(line)
    for group in by_unit.values():
        group.sort(key=lambda ln: ln.ordinal)
    return by_unit


def _finding(kind: str, unit: Mapping[str, Any], line: SourceLine | None,
             stored_text: str, related_unit_id: Any = None) -> Difference:
    return Difference(
        unit_id=unit["id"],
        page=line.page if line is not None else (unit["page_from"] or 0),
        kind=kind,
        source_text=line.text if line is not None else "",
        stored_text=stored_text,
        line_x0=line.x0 if line is not None else None,
        line_y0=line.y0 if line is not None else None,
        line_x1=line.x1 if line is not None else None,
        line_y1=line.y1 if line is not None else None,
        related_unit_id=related_unit_id,
    )


def interventions(rows: Sequence[Mapping[str, Any]],
                  lines: Sequence[SourceLine]) -> list[Difference]:
    """Every repair the parser made, as something a human still has to confirm.

    The parser takes a continuation line back off the unit its indentation named
    when the drafting structure proves it cannot belong there.  That is a reading
    of somebody's typesetting slip, so it is put in front of the reviewer rather
    than applied in silence.
    """
    units_by_id = {row["id"]: row for row in rows}

    def _describe(line: SourceLine) -> str:
        destination = f"przeniesione do {units_by_id[line.unit_id]['citation']}"
        intended = units_by_id.get(line.intended_unit_id)
        if intended is None:
            return destination
        return f"{destination} (wcięcie wskazywało na {intended['citation']})"

    ordered = sorted(lines, key=lambda ln: ln.ordinal)
    last_text: dict[Any, str] = {}
    out: list[Difference] = []
    for line in ordered:
        if line.role == "reattached" and line.unit_id in units_by_id:
            # A line that starts in lower case after one that ends on no mark
            # closing a clause is the rest of the same sentence, whatever its
            # indentation says (K20.1) - the one reading nobody disputes.
            before = last_text.get(line.unit_id, "").rstrip()
            continues = bool(before) and not _CLOSED_END.search(before)                 and (line.text or "")[:1].islower()
            # The second half of a compound word broken on its hyphen is set
            # again at the margin: "badawczo-" then "-rozwojowej;".  It is the
            # same word and the parser put it with the first half.
            hyphen = before.endswith("-") and bool(_HYPHEN_REPEATED.match(line.text or ""))
            out.append(_finding(
                "reattached_sentence" if continues
                else "reattached_hyphen" if hyphen else "reattached",
                units_by_id[line.unit_id], line, _describe(line),
                related_unit_id=line.intended_unit_id
                if line.intended_unit_id in units_by_id else None))
        if line.unit_id is not None and (line.text or "").strip():
            last_text[line.unit_id] = line.text
    return out


def reading_order_problems(rows: Sequence[Mapping[str, Any]],
                           lines: Sequence[SourceLine]) -> list[Difference]:
    """Text that does not render in the order the PDF prints it.

    A stored act renders `heading, intro, text, children, outro`, so a unit's own
    line comes either before all of its children or after all of them - never
    between.  One that does is a *część wspólna* the enumeration carries on past,
    which cannot be: it belongs to the item it sits inside.
    """
    by_unit = _lines_by_unit(lines)
    by_parent = group_children(rows)
    span: dict[Any, tuple[int | None, int | None]] = {}

    def measure(unit_id: Any) -> tuple[int | None, int | None]:
        ordinals = [ln.ordinal for ln in by_unit.get(unit_id, [])]
        for child in by_parent.get(unit_id, []):
            low, high = measure(child["id"])
            if low is not None:
                ordinals += [low, high]
        span[unit_id] = (min(ordinals), max(ordinals)) if ordinals else (None, None)
        return span[unit_id]

    for root in by_parent.get(None, []):
        measure(root["id"])

    out: list[Difference] = []
    for row in rows:
        reach = [span[c["id"]] for c in by_parent.get(row["id"], [])
                 if span.get(c["id"], (None, None))[0] is not None]
        if not reach:
            continue
        first, last = min(s[0] for s in reach), max(s[1] for s in reach)
        for line in by_unit.get(row["id"], []):
            if first < line.ordinal < last:
                out.append(_finding(
                    "reading_order", row, line,
                    f"zapisane jako część wspólna {row['citation']}, "
                    f"a stoi wewnątrz jej wyliczenia"))
    out.extend(_lines_stored_far_away(rows, by_unit))
    return out


_BODY = frozenset({"marker", "heading", "heading_title", "text", "reattached"})


def _lines_stored_far_away(rows, by_unit) -> list[Difference]:
    """A provision whose first line stands in the file before the previous one's (K6.1).

    Read in the order the database renders it, the first lines of successive
    provisions only ever grow; one that goes backwards was filed from somewhere
    earlier in the PDF than the provision before it, which is what a line
    carried to the wrong unit looks like from the outside.  Measured on the
    stored library: one case in 128 texts, so it is reported and not softened.
    Annexes keep their own order and are left out.
    """
    out: list[Difference] = []
    running = -1
    previous = ""
    for row in rows:
        if row["unit_type"] == "annex":
            continue
        own = [ln for ln in by_unit.get(row["id"], ()) if ln.role in _BODY]
        if not own:
            continue
        first = own[0]
        if first.ordinal < running:
            out.append(_finding(
                "reading_order", row, first,
                f"pierwszy wiersz {row['citation']} stoi w pliku przed wierszami "
                f"{previous}, choć w tekście następuje po nim"))
        else:
            running, previous = first.ordinal, row["citation"]
    return out


#: How a provision ends.  `)` closes "(uchylony)"; the brackets close the
#: alternative readings a *tekst ujednolicony* prints against each other.
_TERMINAL = re.compile(r"[;.,:)\]>]$")

#: An item may legitimately run on into the one after it, and Polish drafting
#: hangs it on a conjunction when it does.  Without this the check reports every
#: such item and says nothing useful.
#: The units that are items of an enumeration, and so may run on into their
#: parent's część wspólna without ending a sentence of their own.
_ENUMERATION_ITEMS = frozenset({"point", "letter", "tiret", "double_tiret"})

_CARRIES_ON = frozenset({
    "lub", "albo", "oraz", "i", "a", "ani", "bądź", "czy", "niż",
})


def _runs_on_into_common_part(row: Mapping[str, Any], by_id: Mapping[Any, Mapping[str, Any]],
                              by_parent: Mapping[Any, Sequence[Mapping[str, Any]]]) -> bool:
    """Whether this unit is the last item of an enumeration that a część
    wspólna closes - its parent's, or, for the last litera of the last punkt,
    its grandparent's."""
    unit = row
    while unit["unit_type"] in _ENUMERATION_ITEMS:
        siblings = by_parent.get(unit["parent_id"]) or []
        if not siblings or siblings[-1]["id"] != unit["id"]:
            return False
        parent = by_id.get(unit["parent_id"])
        if parent is None:
            return False
        if (field(parent, "outro_text") or "").strip():
            return True
        unit = parent
    return False


def unterminated_units(rows: Sequence[Mapping[str, Any]],
                       lines: Sequence[SourceLine]) -> list[Difference]:
    """Provisions whose text stops mid-sentence.

    Two endings are not truncations and are excluded: the last item of an
    enumeration runs on into its parent's część wspólna, and any item may hang on
    a conjunction to the one after it.

    The first of those is an enumeration's alone - a punkt, a litera or a
    tiret, under a parent that actually has a część wspólna to run on into.
    It used to be granted to the last child of *any* parent, so the last
    paragraph of an article was never asked how it ended: in the KKS every
    sanction lost from the head of a page ("…sprawca czynu zabronionego
    określonego w § 1" and nothing after) sat in the last paragraph of its
    article, and not one was reported.
    """
    by_unit = _lines_by_unit(lines)
    by_parent = group_children(rows)
    by_id = {row["id"]: row for row in rows}
    out: list[Difference] = []
    for row in rows:
        if by_parent.get(row["id"]):
            continue
        text = (row["text"] or "").strip()
        if not text or _TERMINAL.search(text):
            continue
        if text.split()[-1].lower().strip("„”\"'") in _CARRIES_ON:
            continue
        if _runs_on_into_common_part(row, by_id, by_parent):
            continue
        group = by_unit.get(row["id"])
        kind, why = "unit_ending", ""
        if _inside_an_annex(row, by_id):
            kind, why = "ending_in_annex", "; załącznik — tabele i wzory nie kończą się zdaniem"
        elif _only_repealed_follow(row, by_id, by_parent):
            kind, why = ("ending_before_repealed",
                         "; po tym przepisie są już tylko przepisy uchylone, więc kropkę zabrała późniejsza zmiana")
        out.append(_finding(kind, row, group[-1] if group else None,
                            f"treść urywa się na „…{text[-40:]}”{why}"))
    return out


def _inside_an_annex(row: Mapping[str, Any], by_id: Mapping[Any, Mapping[str, Any]]) -> bool:
    """A table, a formula, a form: an annex's text does not end like a sentence."""
    seen = 0
    while row is not None and seen < 32:
        if row["unit_type"] == "annex":
            return True
        row = by_id.get(field(row, "parent_id"))
        seen += 1
    return False


_REPEALED = re.compile(r"^\(?\s*(?:uchylon|skreślon)\w*\s*\)?\.?$", re.I)


def _only_repealed_follow(row: Mapping[str, Any], by_id: Mapping[Any, Mapping[str, Any]],
                          by_parent: Mapping[Any, Sequence[Mapping[str, Any]]]) -> bool:
    """Nothing after this provision in its parent but provisions printed as repealed.

    A later change took the full stop with the item that used to follow it,
    so the text ends open and is no truncation (KAS art. 97 ust. 1 pkt 2,
    "opinię", then "3) (uchylony)": 86 findings of this one shape).
    """
    siblings = by_parent.get(field(row, "parent_id")) or []
    later = []
    seen = False
    for sibling in siblings:
        if sibling["id"] == row["id"]:
            seen = True
        elif seen:
            later.append(sibling)
    return bool(later) and all(
        _REPEALED.match(((s["text"] or "") + " " + (field(s, "intro_text") or "")).strip())
        for s in later)


#: How an item may end without hanging in the air: the closing marks of an
#: item, plus a closing quote or an ellipsis, which `_TERMINAL` leaves out
#: because there they end a *provision*, not a clause.  A conjunction or a
#: preposition carries no mark, so "…osób prawnych oraz" is open by this alone.
_HYPHEN_REPEATED = re.compile(r"^-[^\W\d_]")

_CLOSED_END = re.compile(r"[;.,:)\]>”\"…]$")

#: A część wspólna that opens with a dash is the drafter's own (or an
#: interlude), not a wrapped line that lost its indent.
_DASHES = "–‒—―-"


def _last_stretch(parent: Mapping[str, Any],
                  by_parent: Mapping[Any, Sequence[Mapping[str, Any]]]
                  ) -> tuple[Mapping[str, Any], str] | None:
    """The unit ending the last branch under `parent`, and the words it ends on.

    Walks down the last child of each level until a unit with nothing under it
    - or one with a część wspólna of its own, which is where the words of that
    branch really stop.
    """
    unit = parent
    while True:
        children = by_parent.get(unit["id"]) or []
        if not children:
            return None
        unit = children[-1]
        below = by_parent.get(unit["id"])
        if not below:
            return unit, (unit["text"] or "").strip()
        if (field(unit, "outro_text") or "").strip():
            return unit, field(unit, "outro_text").strip()


def detached_tails(rows: Sequence[Mapping[str, Any]],
                   lines: Sequence[SourceLine]) -> list[Difference]:
    """A sentence cut between an enumeration's last item and its część wspólna.

    A wrapped line that falls back to the column of the unit holding the
    enumeration is indistinguishable, by position alone, from the część wspólna
    that closes it, and when what follows is a sibling of that unit the builder
    has no later item to prove otherwise (`TreeBuilder._resolve_pending`).  So
    the tail of the last item - "…osób prawnych oraz" / "jednostek
    organizacyjnych …" - is filed as the parent's część wspólna and the sentence
    reads as two provisions.

    `unterminated_units` cannot see it: it excuses the last item of an
    enumeration whose parent *has* a część wspólna, and an item ending on a
    conjunction, and this is both at once.  A część wspólna follows items the
    drafter finished, so one that follows an item left in mid-clause, and does
    not open with a dash, is the second half of that item.  A closed item
    followed by lower-case words ("…, podlega karze grzywny") is how a real
    część wspólna reads and is left alone.
    """
    by_parent = group_children(rows)
    by_unit = _lines_by_unit(lines)
    out: list[Difference] = []
    for parent in rows:
        outro = (field(parent, "outro_text") or "").strip()
        if not outro or outro[0] in _DASHES or not by_parent.get(parent["id"]):
            continue
        stretch = _last_stretch(parent, by_parent)
        if stretch is None:
            continue
        last, ending = stretch
        if not ending:
            continue
        if _CLOSED_END.search(ending):
            continue
        # The first line of the parent's own text printed after its last
        # branch is where the tail starts.
        reach = [last["id"]]
        for unit_id in reach:
            reach.extend(c["id"] for c in by_parent.get(unit_id) or [])
        after = max((ln.ordinal for unit_id in reach for ln in by_unit.get(unit_id, [])),
                    default=-1)
        tail = next((ln for ln in by_unit.get(parent["id"], []) if ln.ordinal > after), None)
        out.append(_finding(
            "split_tail", last, tail,
            f"treść urywa się na „…{ending[-40:]}”, a ciąg dalszy „{outro[:40]}…” "
            f"trafił do części wspólnej {parent['citation']}",
            related_unit_id=parent["id"]))
    return out


#: What a line looks like when it opens a provision of its own.  `ł` is in the
#: letter class because a number may be suffixed with it - `4ł)` - and a marker
#: this cannot see is exactly the one that goes on being swallowed unreported.
_MARKERISH = re.compile(r"^(?:\d+[a-zł]{0,3}\)|[a-zł]{1,3}\)|§\s*\d+[a-zł]*\.|Art\.\s*\d)")

#: A provision only starts where the one before it finished.  Without this every
#: citation wrapped onto a new line - "...przepisy art. 123" / "§ 1 i 2 stosuje
#: się" - reads as a marker that went missing.
_CLOSED = re.compile(r"[:;.]$")


#: The tail of a reference to the journal, wrapped onto a line of its own:
#: `1646);` or `206),`.  A marker has a space between its bracket and its text;
#: here punctuation follows the bracket at once.
_REFERENCE_END = re.compile(r"^\d+[a-zł]{0,3}\)\s*[;,.]")

#: A line of nothing but footnote marks, `6) 7)`.
_FOOTNOTE_MARKS = re.compile(r"^(?:\d+\)\s*)+$")


def swallowed_markers(rows: Sequence[Mapping[str, Any]],
                      lines: Sequence[SourceLine]) -> list[Difference]:
    """Lines that open like a provision but were stored as running text.

    This is what the builder's homogeneity and monotonic-numbering guards do when
    they turn a marker down: the line is appended to whatever was open, and the
    provision it announced is never created at all.

    Not, though, inside a "„…”" span: a text quoting a whole new chapter of
    another act prints markers by the dozen that only describe *that* act's
    provisions, not this one - a "1)" there is faithfully transcribed
    text, not a loss.  `text.QuoteSpan` is the same fold the builder
    itself uses to decide whether to keep those lines verbatim.

    A line the builder itself recorded as `swallowed` needs none of that
    reasoning: the parser is saying outright that it read a marker there and
    the numbering guard turned it down, so the heuristics below - which exist
    only to recognise from the outside what the parser knew from the inside -
    are skipped.  They stay for every other line, because the guards are not
    the only way a marker goes missing.
    """
    units_by_id = {row["id"]: row for row in rows}
    out: list[Difference] = []
    previous = ""
    # The builder's own fold, so this agrees with the tree it is reading -
    # including the rule that breaks a citation the typesetting never closed.
    # It is handed less than the builder had: a `SourceLine` carries `x0` but
    # nothing about centring, so in the older settings that centre their
    # article headers the rule cannot fire here and this fold stays open where
    # the builder's closed.  That costs findings, never invents them, and the
    # alternative - a second fold drifting from the first on its own schedule -
    # is what this replaces.
    span = QuoteSpan(OwnArticleColumn())
    for line in sorted(lines, key=lambda ln: ln.ordinal):
        text = (line.text or "").strip()
        in_quote = span.step(text, page=line.page, x0=line.x0)
        told_by_the_parser = line.role == "swallowed"
        looks_like_one = (line.role == "text" and _MARKERISH.match(text)
                          and _CLOSED.search(previous) and not in_quote)
        if (told_by_the_parser or looks_like_one) and line.unit_id in units_by_id:
            unit = units_by_id[line.unit_id]
            if _REFERENCE_END.match(text):
                out.append(_finding(
                    "reference_end", unit, line,
                    "koniec odesłania do Dziennika Ustaw przeniesiony do nowego wiersza; "
                    f"zostaje w treści {unit['citation']}"))
            elif _FOOTNOTE_MARKS.match(text):
                out.append(_finding(
                    "footnote_marks", unit, line,
                    "same odsyłacze do przypisów w osobnym wierszu; "
                    f"zostają w treści {unit['citation']}"))
            else:
                why = f" ({line.refused_because})" if line.refused_because else ""
                out.append(_finding("swallowed_marker", unit, line,
                                    f"dopisane do {unit['citation']}{why}"))
        if text:
            previous = text
    return out
