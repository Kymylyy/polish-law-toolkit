"""Findings about the numbering itself, read from the tree rather than the file.

The one family of findings a version nobody printed can still be asked, which
is why a module can run them over a version it built: a change applied wrongly
leaves exactly the same hole in the numbering as a misread PDF.
"""

from __future__ import annotations

import re
from typing import Any, Mapping, Sequence

from ..parsing.markers import follows, letter_index
from ..tree import group_children
from .model import Difference, SourceLine, begins_the_new_wording, field
from .reading import _finding, _lines_by_unit


def _sequence_number(raw: str | None) -> int | None:
    """The leading count of a marker, ignoring any letter added to it later.

    Which is what an ustęp is judged on: 1, 1a, 2 runs consecutively, because a
    suffixed ustęp continues its base rather than advancing it.
    """
    match = re.match(r"^(\d+)", raw or "")
    return int(match.group(1)) if match else None


#: A marker whose sequence can be reasoned about at all.  A number carrying a
#: superscript index - `pkt 4¹`, stored as "4¹" - matches neither, and is left
#: alone: it is an insertion between 4 and 5, and says nothing about what else
#: should be there.
_ARABIC_MARKER = re.compile(r"^(?P<base>\d+)(?P<suffix>[a-z]{0,3})$")
_LETTER_MARKER = re.compile(r"^(?P<suffix>[a-z]{1,3})$")


def _dense_gap(unit_type: str, previous: str | None, following: str | None) -> bool:
    """Did a dense enumeration certainly skip an item between these two markers?

    Dense means nothing is ever dropped - a repealed punkt keeps its number and
    prints "(uchylony)" - so an absence is a loss.  But only an absence that can
    be *named*, which is what rules out every place drafting inserts into
    without renumbering: `1aa` sits between `1a` and `1b` and `lit. ca` after
    `lit. c`, so suffixes of different lengths say nothing about what lies
    between the two.

    Reading the suffix at all is what separates this from `_sequence_number`.
    The base alone accepts `1, 1a, 1c` and `1, 2a` without a word, and never
    sees a litera, whose number has no base to read.
    """
    if unit_type == "letter":
        before = _LETTER_MARKER.match(previous or "")
        after = _LETTER_MARKER.match(following or "")
        if not before or not after:
            return False
        # Two conventions share one spelling here and cannot be told apart:
        # "aa" is the 27th litera where the alphabet ran out, and it is also
        # the litera inserted after "a" - both occur, `lit. ca` after `lit. c`
        # being the commonest.  So a change of length is left alone, exactly
        # like the insertion suffix of a numbered unit below.
        if len(before["suffix"]) != len(after["suffix"]):
            return False
        return _steps_apart(before["suffix"], after["suffix"])

    before = _ARABIC_MARKER.match(previous or "")
    after = _ARABIC_MARKER.match(following or "")
    if not before or not after:
        return False
    base, base_after = int(before["base"]), int(after["base"])
    suffix, suffix_after = before["suffix"], after["suffix"]
    if base_after > base + 1:
        return True
    if base_after == base + 1:
        # "1, 2a" - the punkt 2 that suffix was hung on is not there.
        return bool(suffix_after)
    if base_after < base:
        return False  # backwards, which is `sibling_order`'s to report
    if len(suffix) > 1 or len(suffix_after) > 1:
        return False  # an insertion; its neighbours are not predictable
    return _steps_apart(suffix, suffix_after)


def _steps_apart(suffix: str, suffix_after: str) -> bool:
    """Do these two suffixes have room for one the act did not print?"""
    before, after = letter_index(suffix), letter_index(suffix_after)
    if before is None or after is None:
        return False
    return after > before + 1


#: Numberings where a gap means something went missing.  A repealed punkt or
#: litera keeps its number and prints "(uchylony)", so these stay dense.
#:
#: Ustępy are not in here, because they are not: a repealed one is usually
#: dropped from the consolidated text altogether, and art. 116 of the VAT act
#: alone runs 2, 2b, ... 4a, 5b, ... 6, 6b, ... 10, 12 with nothing missing.
_DENSE = ("point", "letter")


#: Systematisation units numbered in Arabic, and those numbered in Roman.  A
#: repealed chapter keeps its heading and prints "(uchylony)" under it, so
#: these are dense too - and a heading lost from the page is exactly what
#: leaves a hole: `Rozdział 1` followed by `Rozdział 3` in dział X of the
#: GloBE act passed as "bez przerw" while only punkty and litery were asked.
_DENSE_HEADINGS_ARABIC = ("chapter", "subdivision")
_DENSE_HEADINGS_ROMAN = ("division", "title")
_HEADINGS = ("part", "book", "title", "division", "chapter", "subdivision")

_ROMAN_VALUES = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
_CANONICAL_ROMAN = re.compile(r"^M{0,3}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})$")


def _arabic(number: str | None) -> str | None:
    """A Roman heading number as the Arabic one the gap test reads: `IIA` -> `2a`.

    The numeral is the longest well-formed Roman number the token starts
    with, and what follows it - at most two letters - is the suffix of a
    heading inserted later.  Read greedily, `DZIAŁ IIC` of the Ordynacja was
    the numeral "IIC", ninety-eight, rather than dział II c.
    """
    token = (number or "").strip()
    for cut in range(len(token), 0, -1):
        roman, suffix = token[:cut].upper(), token[cut:]
        if len(suffix) > 2 or not suffix.isalpha() and suffix:
            break
        if not _CANONICAL_ROMAN.match(roman):
            continue
        total = 0
        for i, ch in enumerate(roman):
            value = _ROMAN_VALUES[ch]
            following = _ROMAN_VALUES[roman[i + 1]] if i + 1 < len(roman) else 0
            total += -value if value < following else value
        return f"{total}{suffix.lower()}" if total > 0 else None
    return None


def numbering_gaps(rows: Sequence[Mapping[str, Any]],
                   lines: Sequence[SourceLine] = ()) -> list[Difference]:
    """Enumerations that skip a number, which means an item was lost - and
    headings with no number at all, which means one was misread.

    Punkty and litery, and since an audit against the PDFs also chapters,
    oddziały, działy and tytuły: a chapter heading deleted from the page used
    to leave a clean-looking run.  A heading with no number is reported as
    well - `Część` over "ogólna", `Dział` over "spadku", `Rozdział` over "1aa"
    were each a title or a number the parser failed to read as one.
    """
    by_unit = _lines_by_unit(lines)
    by_parent = group_children(rows)
    out: list[Difference] = []
    for siblings in by_parent.values():
        items = [s for s in siblings
                 if s["unit_type"] in _DENSE + _DENSE_HEADINGS_ARABIC + _DENSE_HEADINGS_ROMAN]
        for previous, following in zip(items, items[1:]):
            if previous["unit_type"] != following["unit_type"]:
                continue
            kind = following["unit_type"]
            before, after = previous["number"], following["number"]
            if kind in _DENSE_HEADINGS_ROMAN:
                before, after, kind = _arabic(before), _arabic(after), "chapter"
            if not _dense_gap(kind, before, after):
                continue
            group = by_unit.get(following["id"])
            out.append(_finding(
                "numbering_gap", following, group[0] if group else None,
                f"po {_named(previous)} następuje {_named(following)}",
                related_unit_id=previous["id"]))
    for row in rows:
        if row["unit_type"] in _HEADINGS and not (row["number"] or "").strip():
            group = by_unit.get(row["id"])
            out.append(_finding(
                "numbering_gap", row, group[0] if group else None,
                f"nagłówek bez numeru: {field(row, 'label') or row['unit_type']}"
                + (f" „{field(row, 'heading')}”" if field(row, "heading") else "")))
    out.extend(_opening_lost(rows, by_unit))
    out.extend(_first_article_set_aside(rows, lines))
    return out


#: Units that only ever stand inside an article - an ustęp, a punkt, a litera,
#: a tiret.  One at the top of the tree has lost the article it belongs to.
_INSIDE_AN_ARTICLE = ("section", "point", "letter", "tiret", "double_tiret")


def _opening_lost(rows: Sequence[Mapping[str, Any]],
                  by_unit: Mapping[Any, list[SourceLine]]) -> list[Difference]:
    """A provision standing outside any article.

    The O and I renditions of the GloBE act opened at "pkt 2" of art. 2: the
    whole first page - art. 1, the start of art. 2, the first chapter
    headings - had been set aside as another act's, and what was left began
    with punkty hanging from nothing.  Every other check compared what was
    left, and what was left was consistent.  A punkt, a litera or an ustęp
    with no article above it cannot be anything but the remains of a lost
    one.  (Whether the first article is art. 1 is not asked: an excerpt, and
    every test fixture cut from a long act, legitimately opens later.)
    """
    out: list[Difference] = []
    # An ustęp at the top is also what a fragment looks like - a text cut
    # from inside one article, as the tests cut them - so it is asked only of
    # a text that has articles at all.  A punkt at the top never is right.
    has_articles = any(r["unit_type"] == "article" for r in rows)
    for row in rows:
        if row["parent_id"] is not None or row["unit_type"] not in _INSIDE_AN_ARTICLE:
            continue
        if row["unit_type"] == "section" and not has_articles:
            continue
        group = by_unit.get(row["id"])
        out.append(_finding(
            "numbering_gap", row, group[0] if group else None,
            f"{_named(row)} stoi poza jakimkolwiek artykułem"))
    return out


#: The opening of an act: "Art. 1." at the head of a line, however a scan's
#: OCR layer spaced it or strewed it with specks - "( , Art. 1.-Kodeks
#: postępowania cywilnego" in the KPC of 1964, "Art. l." elsewhere.
_ART_ONE = re.compile(r"^\W{0,5}Art\.\s*[1lI]\s*\.")


def _first_article_set_aside(rows: Sequence[Mapping[str, Any]],
                             lines: Sequence[SourceLine]) -> list[Difference]:
    """A text that does not open at art. 1, while its own file prints art. 1
    in a line the program set aside before the act.

    The old Dziennik Ustaw printings of the KKS, the Ordynacja, both income
    tax acts, the ryczałt and the KPC all lost their first page this way - the
    page carries the act's position only as a bare number over "USTAWA", so
    it was read as the tail of the position before, and art. 1 with it.
    Whether a text opens at art. 1 is not asked of its own (a test fixture
    cut from a long act legitimately opens later); what is asked is whether
    the art. 1 it lacks is lying in the same file, set aside.
    """
    articles = [r for r in rows if r["unit_type"] == "article"]
    if not articles or (articles[0]["number"] or "").strip() == "1":
        return []
    for line in lines:
        if line.role == "front_matter" and _ART_ONE.match(line.text or ""):
            return [_finding(
                "numbering_gap", articles[0], line,
                f"tekst zaczyna się od {_named(articles[0])}, a art. 1 stoi w pliku "
                f"(s. {line.page}) wśród wierszy odłożonych przed ustawą")]
    return []


def _named(row: Mapping[str, Any]) -> str:
    """How a finding names a unit: its citation, or for a heading - whose
    citation may be empty - its label."""
    return field(row, "citation") or field(row, "label") or row["unit_type"]


def section_sequence(rows: Sequence[Mapping[str, Any]],
                     lines: Sequence[SourceLine] = ()) -> list[Difference]:
    """Ustępy that do not run 1, 2, 3 - each one a question, not a verdict.

    Kept apart from `numbering_gaps` on purpose.  A punkt or a litera is dense,
    so a gap there *is* a loss and the check says so; ustęp numbering is not,
    because a repealed ustęp is often dropped from the consolidated text
    altogether rather than left printing "(uchylony)".  Folding the two together
    would make one badge mean both "an item went missing" and "somebody should
    look at this", which are not the same claim.

    So this reports the shape and leaves the reading to a person: an article
    whose ustępy do not open at 1, and every step that skips a number.  A
    suffixed ustęp continues its base rather than advancing it, so 1, 1a, 2 runs
    consecutively.  What it is for is the reading it caught: an ordinal in
    running text - "w terminie do końca 18. miesiąca" - read as an ustęp marker
    swallows every ustęp after it, and a jump from ust. 1 to ust. 18 is the only
    trace that leaves in the tree.
    """
    by_unit = _lines_by_unit(lines)
    by_parent = group_children(rows)
    by_id = {row["id"]: row for row in rows}
    out: list[Difference] = []

    def evidence(row: Mapping[str, Any]) -> SourceLine | None:
        group = by_unit.get(row["id"])
        return group[0] if group else None

    for parent_id, siblings in by_parent.items():
        items = [s for s in siblings if s["unit_type"] == "section"]
        if not items:
            continue
        first = _sequence_number(items[0]["number"])
        if first is not None and first != 1:
            parent = by_id.get(parent_id)
            opens = (f"{parent['citation']} nie ma ust. 1" if parent is not None
                     else "numeracja ustępów nie zaczyna się od 1")
            out.append(_finding(
                "section_sequence", items[0], evidence(items[0]),
                f"{opens} - zaczyna się od {items[0]['citation']}"))
        for previous, following in zip(items, items[1:]):
            before = _sequence_number(previous["number"])
            after = _sequence_number(following["number"])
            if before is None or after is None or after <= before + 1:
                continue
            out.append(_finding(
                "section_sequence", following, evidence(following),
                f"po {previous['citation']} następuje {following['citation']}",
                related_unit_id=previous["id"]))
    return out


def _number_raw(row: Mapping[str, Any]) -> str:
    """The number as printed in the act, preferred over its display form.

    `number_sort_key` reads a superscript index off the raw spelling - "4[1]" -
    and cannot see it in "4¹", where the two would sort alike.  A row that
    carries only the display form (a hand-built one) still works; it just
    cannot tell those two apart, which is why equality is not read as a
    repeat below.
    """
    try:
        raw = row["number_raw"]
    except (KeyError, IndexError):
        raw = None
    return raw or row["number"] or ""


#: Kinds whose siblings this says nothing about.  A tiret carries no number and
#: is ordered by position.  An annex is numbered but not sequenced: a text may
#: print two sets of them at once, the ones in force and the ones taking effect
#: later, so that `Załącznik nr 1` legitimately appears twice and means two
#: different things - which is why `Unit.finalise` has to make their paths
#: unique in the first place.
#: An interlude's number is only the position of the item it follows.
_UNORDERED = ("tiret", "double_tiret", "annex", "interlude")

#: Units that group articles, and what may never be their direct child: a
#: rozdział holds articles (or smaller groups of them), not punkty.  A punkt
#: there means an article's header was not read as one and its list fell to the
#: chapter instead.
_GROUPS = ("part", "book", "title", "division", "chapter", "subdivision")
_BELOW_ARTICLE = ("point", "letter", "tiret", "double_tiret")


def chapter_opening(rows: Sequence[Mapping[str, Any]],
                    lines: Sequence[SourceLine] = ()) -> list[Difference]:
    """A chapter, division or the like that holds a punkt where an article belongs.

    Nothing else reports the *cause* when an article header is lost.  The
    numbering checks see the articles that are missing, one at a time, and
    `swallowed_marker` only the headers the numbering guard turned down; but
    the first lost header is what breaks the rest.  Its list opens as the
    chapter's own points, the chapter's last child is then a punkt, and every
    article after it is refused by `TreeBuilder._may_open` for mixing kinds -
    thirteen articles of the Ordynacja podatkowa's rozdział 11a went that way
    behind one line the typesetter had glued something onto.  So this asks the
    one question that finds the first of them: does a group hold anything
    below an article directly?  One finding per group, naming where its text
    begins, which is what shows a person the line that went wrong.
    """
    by_unit = _lines_by_unit(lines)
    by_parent = group_children(rows)
    out: list[Difference] = []
    for row in rows:
        if row["unit_type"] not in _GROUPS:
            continue
        misplaced = [child for child in by_parent.get(row["id"], ())
                     if child["unit_type"] in _BELOW_ARTICLE]
        if not misplaced:
            continue
        group = by_unit.get(row["id"])
        out.append(_finding(
            "chapter_opening", row, group[0] if group else None,
            f"{row['citation']} ma bezpośrednio pod sobą {misplaced[0]['citation']}"
            + (f" i jeszcze {len(misplaced) - 1} takich" if len(misplaced) > 1 else "")
            + ", a powinny tam być artykuły - nagłówek artykułu został przeczytany "
              "jako tekst"))
    return out


def sibling_order(rows: Sequence[Mapping[str, Any]],
                  lines: Sequence[SourceLine] = ()) -> list[Difference]:
    """Sibling units that do not run forwards - a repeat, or a step backwards.

    Every other numbering check here asks what is *missing*; this one asks
    whether what is present is in order at all.  The parser cannot produce this
    on its own, because a marker numbered no higher than the one before it is
    turned down outright (`TreeBuilder._may_open`).  A derived version can: it
    is assembled rather than read, and "po ust. 3 dodaje się ust. 3a" is
    honoured where the builder is told it, however wrong it is about where
    ust. 3 was.

    So this is the only order check a § or a systematisation unit has at all,
    and the one place `follows` is asked about a rozdział outside the parser.
    Units of different kinds are never compared with each other, a tiret and an
    annex are skipped for the reasons above `_UNORDERED`, and so is
    an unnumbered head - "DZIAŁ PRZEPISY OGÓLNE" carries a title where its
    number would be.
    """
    by_unit = _lines_by_unit(lines)
    by_parent = group_children(rows)
    out: list[Difference] = []
    for siblings in by_parent.values():
        by_kind: dict[str, list] = {}
        for row in siblings:
            if row["unit_type"] in _UNORDERED:
                continue
            if not (row["number"] or "").strip():
                continue
            by_kind.setdefault(row["unit_type"], []).append(row)
        for unit_type, items in by_kind.items():
            for previous, following in zip(items, items[1:]):
                if begins_the_new_wording(previous, following):
                    continue
                if previous["number"] == following["number"]:
                    trouble = f"{following['citation']} powtarza się"
                elif not follows(unit_type, _number_raw(previous) or "",
                                 _number_raw(following) or ""):
                    trouble = (f"po {previous['citation']} następuje "
                               f"{following['citation']}")
                else:
                    continue
                group = by_unit.get(following["id"])
                out.append(_finding("sibling_order", following,
                                    group[0] if group else None, trouble))
    out.extend(_interleaved_siblings(rows, lines, by_parent, by_unit))
    return out


#: Roles whose lines stand outside the unit tree and so say nothing about where
#: a provision begins or ends in the file.
_OFF_TREE = frozenset({"footnote", "margin", "running_head", "front_matter"})


def _interleaved_siblings(rows, lines, by_parent, by_unit) -> list[Difference]:
    """Siblings whose lines run into each other in the file (K6.1, second class).

    A provision and everything under it occupy one stretch of the PDF, and the
    stretch of the next sibling begins after it ends.  When the first stretch
    reaches past where the second begins, lines of one were filed under the other
    - the signature of a marker the parser turned down in the middle of a list,
    which the numbering checks cannot see because every number that *was*
    accepted is in order.  Only the first pair of an interleaving is reported:
    one cause, one finding.
    """
    if not lines:
        return []
    parent_of = {row["id"]: row["parent_id"] for row in rows}
    span: dict[Any, list[int]] = {}
    for unit_id, own in by_unit.items():
        ordinals = [ln.ordinal for ln in own if ln.role not in _OFF_TREE]
        cursor, hops = unit_id, 0
        while cursor is not None and ordinals and hops < 32:
            low_high = span.setdefault(cursor, [min(ordinals), max(ordinals)])
            low_high[0] = min(low_high[0], min(ordinals))
            low_high[1] = max(low_high[1], max(ordinals))
            cursor = parent_of.get(cursor)
            hops += 1
    out: list[Difference] = []
    for siblings in by_parent.values():
        kept = [r for r in siblings if r["id"] in span and r["unit_type"] not in _UNORDERED]
        for previous, following in zip(kept, kept[1:]):
            if previous["unit_type"] != following["unit_type"]:
                continue
            if begins_the_new_wording(previous, following):
                continue
            if span[previous["id"]][1] > span[following["id"]][0]:
                group = by_unit.get(following["id"])
                out.append(_finding(
                    "sibling_order", following, group[0] if group else None,
                    f"wiersze {previous['citation']} i {following['citation']} przeplatają się w pliku"))
    return out
