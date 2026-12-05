"""What a person corrected in the parser's reading, and how it is replayed.

Everything else a person decides in this application is a verdict *about* a
reading: a difference is acceptable, a check has been looked into, two
provisions are the same one.  A correction is the one thing that is a reading
of its own, and it has to survive the same event every verdict survives - a
re-import, which deletes every unit and every source line of the text and
writes them again from the PDF.

So a correction is not stored in `units`.  It is stored beside them, keyed on
the *content* of the line it concerns, and replayed at every parse: the
`correct` node of the import graph resolves each one against the document's
lines and hands the survivors to `TreeBuilder`, which consults them at the
points where it decides anything about a line - whether it is text at all,
whether it is a title, what it opens, where its words go.  Two things follow,
and both matter:

* the parser's own reading is rebuilt from the file every time, so it is never
  lost - a correction sits beside it rather than over it, and both can always
  be shown;
* everything downstream sees one consistent tree.  `source_lines` records the
  corrected line-to-unit mapping, so the evidence pane's "trafil do" column
  tells the truth; `verify` computes its differences against the corrected
  units, so a correction that fixed a finding makes the finding *go away*
  rather than needing a separate approval on top of it.

One kind, `unit_wording`, is the escape hatch for what the lines cannot
express - a hyphen that resolved the wrong way, a superscript the file itself
garbles - and it is the only one applied to the finished tree rather than to a
decision inside the builder.  It is also the only one that leaves a difference
behind, because after it the unit genuinely does not say what its lines say;
that difference is labelled `hand_corrected` and carries the operator's note,
so it is explained rather than hidden.

Nothing here touches the database or the network, so it can be tested on a
handful of lines.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

#: The things a person can say, and what each is called on the page and in
#: the queue.  `line_opens` with an empty value is how a unit the parser
#: invented is removed: the line opens nothing, and its words fall into the
#: unit that was already current.
#:
#: `line_skip` and `line_role` came later, for the two readings the first four
#: could not reach.  A stamp or page number the furniture pass missed was text
#: of whatever unit it fell into, and a footer-looking sentence it caught was
#: text of none; and whether a line is a title was decided by centring and
#: bold alone, with nothing to say when either lied.
KIND_LABELS = {
    "line_text": "brzmienie wiersza",
    "line_opens": "oznaczenie przepisu",
    "line_goes_to": "przypisanie wiersza",
    "line_interlude": "wrzutka w wyliczeniu",
    "line_skip": "pominięcie wiersza",
    "line_role": "tytuł czy treść",
    "unit_wording": "brzmienie przepisu",
}

#: The values `line_skip` takes: the line is not the act's text, or it is -
#: whatever the page-furniture pass made of it.
SKIP = "pomin"
READ = "czytaj"
#: The values `line_role` takes: the line is a title, or it is ordinary text.
AS_HEADING = "heading"
AS_TEXT = "text"

#: The roles of a line the parser read as outside the act's text.  What a
#: `line_skip` is checked against to see whether the parser caught up.
OUTSIDE_THE_TEXT = frozenset({"running_head", "footnote", "margin", "front_matter",
                              "title_block", "blank", "skipped", "signature"})
#: The roles of a line read as a title.
TITLE_ROLES = frozenset({"heading", "heading_title", "title_block"})

#: Which finding sent the operator to the editor.  Recorded so that a
#: correction can be read back as an answer to something, and not as an
#: unexplained edit.
BECAUSE_LABELS = {
    "roznica": "różnica wobec PDF",
    "kontrola": "kontrola",
    "wiersz-nieprzypisany": "wiersz nieprzypisany",
    "czytanie": "widok czytania",
}


def because_labels() -> dict[str, str]:
    """`BECAUSE_LABELS` and what the modules add (`BECAUSE_LABELS` of their
    vocabulary): a finding of their own can send an operator to the editor."""
    from . import modules

    return {**BECAUSE_LABELS, **modules.vocabulary_dict("BECAUSE_LABELS")}

_SPACE = re.compile(r"\s+")


def normalise(text: str | None) -> str:
    """A line's text with its spacing forgotten.

    The PDF reader joins characters into lines, and two parsers a version apart
    can put a different number of spaces in the same place without anybody
    having changed anything.  Spacing is therefore not part of a line's
    identity, and everything else is.
    """
    return _SPACE.sub(" ", (text or "").strip())


def anchor_of(text: str | None) -> str:
    """What a correction is keyed on.

    Not the line's ordinal: that is its index into `PdfDocument.lines` for one
    particular parse, and one line inserted anywhere earlier moves every
    ordinal after it.  The text is what stays, so the text is the key - 32 hex
    characters of it, the same shape as every other fingerprint in the schema.
    """
    return hashlib.sha256(normalise(text).encode("utf-8")).hexdigest()[:32]


def guard_of(before: str | None, after: str | None) -> str:
    """The neighbourhood a line sits in, for a line whose text is not unique.

    An act repeats short lines - a bare `2)`, a date, a page footer - and a
    correction to one of them must not land on another.  The lines on either
    side settle it in practice, and where they do not the correction lapses and
    says so rather than guessing.
    """
    payload = f"{normalise(before)}\x1f{normalise(after)}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


@dataclass(slots=True)
class Correction:
    """One thing a person said about one line, or about one unit.

    `parser_read` is what the parser made of it at the moment the correction
    was made, frozen - a correction shown without the reading it overrode is
    half a decision.  It is *not* refreshed on later parses; what the parser
    says now is recorded separately, one row per parse, in
    `correction_readings`.
    """

    kind: str
    anchor: str
    value: str | None = None
    guard: str | None = None
    ordinal_hint: int | None = None
    slot: str | None = None
    id: Any = None
    parser_read: dict = field(default_factory=dict)
    note: str | None = None
    citation: str | None = None

    @property
    def label(self) -> str:
        return KIND_LABELS.get(self.kind, self.kind)

    @property
    def removes_a_unit(self) -> bool:
        return self.kind == "line_opens" and not (self.value or "").strip()


def read_row(row: Mapping[str, Any]) -> Correction:
    """A `text_corrections` row as the value class the builder consults."""
    return Correction(
        kind=row["kind"],
        anchor=row["anchor"],
        value=row["value"],
        guard=row["guard"],
        ordinal_hint=row["ordinal_hint"],
        slot=row["slot"],
        id=row["id"],
        parser_read=json.loads(row["parser_read"] or "{}"),
        note=row["note"],
        citation=row["citation"],
    )


def parser_read_of(line: Any, assignment: Any, names: Mapping[int, str]) -> dict:
    """What the parser decided about one line, as it will be frozen.

    The three fields mirror the three kinds of line correction, so a correction
    and the reading it answers can be printed against each other field by
    field.  `names` maps `id(unit)` onto the printed citation, because a unit
    object means nothing to somebody reading the queue in six months.
    """
    unit = getattr(assignment, "unit", None) if assignment is not None else None
    opened = (getattr(assignment, "opened", ()) or ()) if assignment is not None else ()
    return {
        "text": normalise(getattr(line, "text", None)),
        "opens": " ".join(
            names.get(id(u)) or getattr(u, "label", "") for u in opened
        ).strip(),
        "goes_to": (names.get(id(unit)) or getattr(unit, "label", "")) if unit is not None else "",
        "role": getattr(assignment, "role", None) if assignment is not None else None,
    }


# --------------------------------------------------------------------------- #
# placing a correction in a document
# --------------------------------------------------------------------------- #

#: Why a correction could not be placed.  Written into `text_corrections.lapsed`
#: and into `correction_readings.why`, and printed as it stands - a correction
#: that stopped applying is somebody's work that stopped working, so it is a
#: finding, never a silence.
GONE = "nie ma już wiersza o tej treści — program czyta to miejsce inaczej"
AMBIGUOUS = "wiersz o tej treści występuje {count} razy i nie da się go wskazać"
NO_UNIT = "nie ma już przepisu o tym brzmieniu — program czyta go inaczej"
MANY_UNITS = "to brzmienie występuje w {count} przepisach i nie wiadomo, o który chodzi"
#: The two the builder itself declines, once the line has been found.  Kept
#: here with the rest of the vocabulary rather than beside the code that
#: raises them, so that one page can list every way a correction can fail.
NOT_OPEN_HERE = ("„{value}” nie jest w tym miejscu otwarte — wiersz zostałby "
                 "zapisany poza kolejnością czytania")
NO_ENUMERATION = ("„{value}” nie ma jeszcze żadnego punktu ani litery, więc nie ma "
                  "czego tym wierszem przerwać")
UNREADABLE_MARKER = "„{value}” to nie oznaczenie przepisu"
OPENS_A_UNIT = ("ten wiersz rozpoczyna przepis, więc jego treść należy do niego — "
                "żeby przenieść ją gdzie indziej, zaznacz najpierw, że wiersz "
                "nie zaczyna przepisu")
SKIPPED_LINE = ("ten wiersz jest pominięty, więc nic więcej o nim nie obowiązuje — "
                "żeby to zmienić, cofnij najpierw pominięcie")
ANNEX_LINE = ("wiersz należy do załącznika, a załączniki są przepisywane "
              "dosłownie — tu poprawka nie działa")
NO_HEADING_HERE = ("w tym miejscu nie jest otwarty żaden rozdział ani oddział, "
                   "do którego ten tytuł mógłby należeć")


@dataclass(slots=True)
class Placement:
    """The outcome of resolving every correction against one document."""

    by_index: dict[int, list[Correction]] = field(default_factory=dict)
    wording: list[Correction] = field(default_factory=list)
    lapsed: list[tuple[Correction, str]] = field(default_factory=list)

    def at(self, index: int) -> list[Correction]:
        return self.by_index.get(index, [])

    @property
    def placed(self) -> list[Correction]:
        return [c for group in self.by_index.values() for c in group] + list(self.wording)


def locate(corrections: Iterable[Correction], lines: Sequence[Any]) -> Placement:
    """Resolve each line correction onto the line it concerns.

    One line of that text: apply it.  Several: narrow by the neighbourhood the
    correction recorded, then by whichever candidate sits nearest to where it
    was when it was made.  None, or still several: it lapses, with the reason
    said out loud.

    `unit_wording` corrections are not about a line and are handed back
    untouched, to be applied to the finished tree by `apply_wording`.
    """
    placed = Placement()
    index_by_anchor: dict[str, list[int]] = {}
    for position, line in enumerate(lines):
        key = anchor_of(getattr(line, "text", ""))
        index_by_anchor.setdefault(key, []).append(position)

    for correction in corrections:
        if correction.kind == "unit_wording":
            placed.wording.append(correction)
            continue
        candidates = index_by_anchor.get(correction.anchor, [])
        if not candidates:
            placed.lapsed.append((correction, GONE))
            continue
        if len(candidates) > 1 and correction.guard:
            narrowed = [
                i for i in candidates
                if guard_of(_text_at(lines, i - 1), _text_at(lines, i + 1)) == correction.guard
            ]
            if narrowed:
                candidates = narrowed
        if len(candidates) > 1 and correction.ordinal_hint is not None:
            # Only when one candidate is unambiguously nearest.  Two equally far
            # from where the correction was made are exactly the case this must
            # not settle by which one happened to be seen first.
            best = min(abs(i - correction.ordinal_hint) for i in candidates)
            nearest = [i for i in candidates if abs(i - correction.ordinal_hint) == best]
            if len(nearest) == 1:
                candidates = nearest
        if len(candidates) > 1:
            placed.lapsed.append((correction, AMBIGUOUS.format(count=len(candidates))))
            continue
        placed.by_index.setdefault(candidates[0], []).append(correction)
    return placed


#: How alike a line of the new file must be to the frozen text of the old anchor
#: to be offered as its new place (K21.1).  High on purpose: a correction moved
#: to the wrong line is worse than one that lapses and says so.
SUGGESTION_FLOOR = 0.9


def suggest_new_place(correction: Correction, lines: Sequence[Any]) -> tuple[int, float] | None:
    """Where a correction that stopped matching probably belongs now.

    A republished file moves and re-sets lines, so the hash anchor is gone while
    the sentence it stood on is usually still there, a few characters different.
    The frozen `parser_read["text"]` is compared with every line of the new
    document; the best match at or above `SUGGESTION_FLOOR` - and only if no
    other line is as good - is returned as `(index, ratio)`.  It is a proposal
    for a person to approve, never applied by itself.
    """
    from difflib import SequenceMatcher

    old = normalise(correction.parser_read.get("text"))
    if len(old) < 8:
        return None
    scored: list[tuple[float, int]] = []
    for index, line in enumerate(lines):
        new = normalise(getattr(line, "text", ""))
        if not new or abs(len(new) - len(old)) > max(10, len(old) // 2):
            continue
        ratio = SequenceMatcher(None, old, new).ratio()
        if ratio >= SUGGESTION_FLOOR:
            scored.append((ratio, index))
    scored.sort(reverse=True)
    if not scored:
        return None
    if len(scored) > 1 and scored[1][0] >= scored[0][0] - 0.02:
        return None
    return scored[0][1], scored[0][0]


def _text_at(lines: Sequence[Any], index: int) -> str:
    if 0 <= index < len(lines):
        return getattr(lines[index], "text", "") or ""
    return ""


def rewrite_lines(placement: Placement, lines: Sequence[Any]) -> list[Correction]:
    """Apply every `line_text` correction to the lines themselves.

    For an artefact with no unit tree to correct - one a module reads from the
    lines into something other than provisions.  There the only thing a person
    can say about a line is what it says, and saying it has to happen before
    anything reads the text: whatever the module reads is read off these
    characters.

    Mutates the lines in place, which is the point: `PdfDocument.body_lines`
    and `annex_lines` are views over the same objects, so one substitution
    reaches every reader of the document.  Returns the corrections it applied.
    """
    done: list[Correction] = []
    for index, group in placement.by_index.items():
        for correction in group:
            if correction.kind != "line_text" or not (0 <= index < len(lines)):
                continue
            lines[index].text = correction.value or ""
            done.append(correction)
    return done


# --------------------------------------------------------------------------- #
# the escape hatch
# --------------------------------------------------------------------------- #

#: Which column of a unit each slot names.
_FIELD = {"intro": "intro_text", "text": "text", "outro": "outro_text"}


def apply_wording(root: Any,
                  corrections: Sequence[Correction]) -> list[tuple[Correction, str]]:
    """Set the wording of whichever unit a `unit_wording` correction names.

    Anchored on the text the parser produced, so a parser that has since come
    to read the passage differently makes the override lapse instead of
    silently replacing a wording nobody has looked at.  Marks the unit
    `corrected`, which is what the reading view's mark is drawn from.
    """
    lapsed: list[tuple[Correction, str]] = []
    if not corrections:
        return lapsed
    by_anchor: dict[str, list[Any]] = {}
    for unit in root.walk():
        for slot, column in _FIELD.items():
            key = f"{slot}\x1f{anchor_of(getattr(unit, column, None))}"
            by_anchor.setdefault(key, []).append(unit)
    for correction in corrections:
        slot = correction.slot or "text"
        found = by_anchor.get(f"{slot}\x1f{correction.anchor}", [])
        if not found:
            lapsed.append((correction, NO_UNIT))
            continue
        if len(found) > 1:
            lapsed.append((correction, MANY_UNITS.format(count=len(found))))
            continue
        unit = found[0]
        setattr(unit, _FIELD[slot], correction.value or None)
        unit.corrected = True
    return lapsed


# --------------------------------------------------------------------------- #
# saying what a correction does, in Polish
# --------------------------------------------------------------------------- #

def describe(correction: Correction,
             parser_read: Mapping[str, Any] | None = None) -> str:
    """One sentence: what this correction changes, and what it changes it from.

    Used both on the editor, before anything is saved, and in the queue
    afterwards - the same sentence, so that what the operator agreed to and
    what the record says they agreed to are the same words.
    """
    was = dict(correction.parser_read or {})
    was.update(parser_read or {})
    if correction.kind == "line_goes_to":
        source = was.get("goes_to")
        if not source:
            return (f"Wiersz trafi do „{correction.value}” (dotąd nie należał "
                    "do żadnego przepisu).")
        return f"Wiersz trafi do „{correction.value}” zamiast do „{source}”."
    if correction.kind == "line_interlude":
        return (f"Wiersz będzie wrzutką w wyliczeniu „{correction.value}” — tekstem tego "
                "przepisu między dwoma jego punktami, a nie dalszym ciągiem punktu nad nim.")
    if correction.kind == "line_opens":
        if correction.removes_a_unit:
            opened = was.get("opens")
            return ((f"Wiersz nie otworzy już „{opened}”" if opened
                     else "Wiersz nie rozpocznie już przepisu")
                    + " — ten przepis zniknie, a jego treść wejdzie do poprzedniego.")
        opened = was.get("opens")
        if opened:
            return f"Wiersz otworzy „{correction.value}” zamiast „{opened}”."
        return f"Wiersz rozpocznie nowy przepis „{correction.value}”."
    if correction.kind == "line_text":
        return f"Wiersz będzie czytany jako „{correction.value}”."
    if correction.kind == "line_skip":
        if correction.value == READ:
            return "Wiersz wejdzie do tekstu aktu, choć program wziął go za stopkę lub nagłówek."
        return "Wiersz zostanie pominięty — nie wejdzie do tekstu żadnego przepisu."
    if correction.kind == "line_role":
        if correction.value == AS_HEADING:
            return "Wiersz zostanie odczytany jako tytuł (np. rozdziału), a nie tekst przepisu."
        return "Wiersz zostanie odczytany jako zwykły tekst, a nie tytuł."
    if correction.kind == "unit_wording":
        # With the participle agreeing: "Wprowadzenie … zostanie zastąpiona"
        # was the feminine of the other two slots, applied to a neuter noun.
        where, replaced = {"intro": ("wprowadzenie do wyliczenia", "zastąpione"),
                           "outro": ("część wspólna", "zastąpiona")}.get(
                               correction.slot or "text", ("treść", "zastąpiona"))
        return (f"{where.capitalize()} w tym przepisie zostanie {replaced} "
                "wpisanym brzmieniem.")
    return correction.label


def caught_up(correction: Correction, parser_read: Mapping[str, Any]) -> bool:
    """Whether the parser now reads this fragment the way the correction does.

    When it does, the correction has stopped changing anything, and keeping it
    is keeping an override nobody needs - the queue says so and offers to
    withdraw it.  This is the reason `correction_readings` records what the
    parser said at every parse rather than only what it said once.
    """
    if correction.kind == "line_goes_to":
        return normalise(parser_read.get("goes_to")) == normalise(correction.value)
    if correction.kind == "line_opens":
        return normalise(parser_read.get("opens")) == normalise(correction.value)
    if correction.kind == "line_text":
        return normalise(parser_read.get("text")) == normalise(correction.value)
    role = parser_read.get("role")
    if correction.kind == "line_skip" and role:
        return (role in OUTSIDE_THE_TEXT) == (correction.value == SKIP)
    if correction.kind == "line_role" and role:
        return (role in TITLE_ROLES) == (correction.value == AS_HEADING)
    return False
