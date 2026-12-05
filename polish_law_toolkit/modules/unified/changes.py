"""One act's text read as tracked changes: what the printed text says will change from a given day.

Kancelaria Sejmu prints a provision that is about to change twice - the wording in
force in "[ ]" and the wording that follows in "< >" - and sets a margin note
beside it that says from when and by which act.  The reading view shows one of the
two for a day; a person who wants to go through *everything* that changes, say from
the first of January, needs both at once, the way a word processor shows tracked
changes: what goes struck through, what comes underlined, and for each the act
that does it.  Nothing here reaches the database or a template, so the rule can be
tested on a handful of rows (`tests/test_changes_view.py`).

The day is a boundary, not a point in time: a change dated before it is already in
force and is read as plain text (the old wording is dropped, the new one stands); a
change dated on it or later is a change *from that day* and is shown as one; a
change whose note does not give a date cannot be placed on either side, so it is
shown as a change too, and said to be undated, rather than silently left out.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from polish_law_toolkit.margin import inline_spans, note_targets, target_resolver

#: The columns of a unit that hold its own words, in reading order.
FIELDS = ("intro_text", "text", "outro_text")

PLAIN, DELETED, INSERTED = "plain", "del", "ins"


@dataclass(frozen=True, slots=True)
class Source:
    """The margin note that dates a change, read into what a reader wants to see."""
    date: str            # ISO day, or "" when the note does not give one
    note: str            # the note as printed
    act_eli: str    # "DU/2016/1948", or ""

    @property
    def act_label(self) -> str:
        """`DU/2016/1948` -> `Dz. U. 2016 poz. 1948`; what is not that is returned as it is."""
        parts = self.act_eli.split("/")
        if len(parts) == 3 and parts[0] in ("DU", "MP"):
            return f"{'Dz. U.' if parts[0] == 'DU' else 'M. P.'} {parts[1]} poz. {parts[2]}"
        return self.act_eli

    @property
    def act_url(self) -> str:
        parts = self.act_eli.split("/")
        return f"https://eli.gov.pl/eli/{self.act_eli}/ogl" if len(parts) == 3 else ""


@dataclass(slots=True)
class Segment:
    kind: str            # PLAIN, DELETED or INSERTED
    text: str


@dataclass(slots=True)
class Item:
    """One unit of the text, with how it is to be drawn."""
    row: object
    kind: str                                  # PLAIN, DELETED or INSERTED (the unit as a whole)
    source: Source | None = None
    fields: dict[str, list[Segment]] = field(default_factory=dict)  # only fields with changed words
    changed: bool = False                      # this unit itself changes (as a whole or in its words)
    children: list["Item"] = field(default_factory=list)
    has_change: bool = False                   # this unit or something under it changes


def _sources(rows, notes) -> dict[int, Source]:
    """The note that dates each unit, directly or through the nearest bracketed ancestor."""
    resolve = target_resolver(rows)
    named: dict[str, Source] = {}
    for note in notes:
        if not note["effective_date"]:
            continue
        for target in note_targets(note):
            named.setdefault(resolve(target), Source(
                note["effective_date"], note["text"], note["amending_eli"] or ""))
    by_id = {row["id"]: row for row in rows}
    out: dict[int, Source] = {}
    for row in rows:
        cursor, hops = row, 0
        while cursor is not None and hops < 16:
            found = named.get(cursor["citation"])
            if found is not None:
                out[row["id"]] = found
                break
            cursor = by_id.get(cursor["parent_id"])
            hops += 1
    return out




def _field_segments(value: str, source: Source | None, since: str) -> list[Segment] | None:
    """The words of one field with bracketed stretches resolved against the day, or `None` if it has none."""
    spans = inline_spans(value)
    if not spans:
        return None
    before = bool(source and source.date and source.date < since)
    out: list[Segment] = []
    at = 0
    for start, end, status, inner in spans:
        if start > at:
            out.append(Segment(PLAIN, value[at:start]))
        if before:
            if status == "wejdzie_w_zycie":
                out.append(Segment(PLAIN, inner))
        else:
            out.append(Segment(DELETED if status == "traci_moc" else INSERTED, inner))
        at = end
    if at < len(value):
        out.append(Segment(PLAIN, value[at:]))
    return out


def compute(rows: Iterable, notes: Iterable, since: str) -> list[Item]:
    """The unit tree of a text as tracked changes from `since` (ISO day), roots first.

    Units whose old wording is already gone by `since` are left out; units that are
    not part of the body (annexes) are the caller's to place.
    """
    rows = list(rows)
    sources = _sources(rows, list(notes))
    items: dict[int, Item] = {}
    roots: list[Item] = []
    for row in rows:
        source = sources.get(row["id"])
        kind = PLAIN
        changed = False
        if row["bracket"]:
            already = bool(source and source.date and source.date < since)
            if already:
                if row["bracket"] == "traci_moc":
                    continue            # replaced before the day: not part of the text any more
            else:
                kind = DELETED if row["bracket"] == "traci_moc" else INSERTED
                changed = True
        item = Item(row=row, kind=kind, source=source, changed=changed)
        for name in FIELDS:
            segments = _field_segments(row[name] or "", source, since)
            if segments is not None:
                item.fields[name] = segments
                if any(s.kind != PLAIN for s in segments):
                    item.changed = True
        items[row["id"]] = item
    for row in rows:
        item = items.get(row["id"])
        if item is None:
            continue
        parent = items.get(row["parent_id"]) if row["parent_id"] is not None else None
        (parent.children if parent else roots).append(item)

    def mark(item: Item) -> bool:
        item.has_change = item.changed
        for child in item.children:
            if mark(child):
                item.has_change = True
        return item.has_change

    for root in roots:
        mark(root)
    return roots


def only_changed(items: list[Item]) -> list[Item]:
    """The same tree cut down to what changes and the path to it (chapters and articles above a change stay)."""
    out = []
    for item in items:
        if not item.has_change:
            continue
        copy = Item(row=item.row, kind=item.kind, source=item.source, fields=item.fields,
                    changed=item.changed, children=only_changed(item.children), has_change=True)
        out.append(copy)
    return out


def count(items: list[Item]) -> int:
    """How many units change (not counting those that only lie on the way to a change)."""
    return sum((1 if item.changed else 0) + count(item.children) for item in items)


def sources_of(items: list[Item]) -> list[Source]:
    """Every distinct announcing act that appears, in order of first date, for the summary at the top."""
    seen: dict[str, Source] = {}

    def walk(level: list[Item]) -> None:
        for item in level:
            if item.changed and item.source is not None:
                seen.setdefault(item.source.act_eli + "|" + item.source.date, item.source)
            walk(item.children)

    walk(items)
    return sorted(seen.values(), key=lambda s: (s.date, s.act_eli))


def undated_count(items: list[Item]) -> int:
    """How many changing units have no date to place them by."""
    return sum((1 if item.changed and item.source is None else 0) + undated_count(item.children)
               for item in items)
