"""Classes of finding about footnotes and margin notes (K7.2, K7.4).

The footnote checks used to say one thing each - a number with no addressee, a note
whose words differ from its lines - and one defect lit two of them with two numbers.
Here the defects themselves are named, one finding per defect, each with the page it
stands on, so the review page can group them (D-1) and a person judges a *defect*
and not a count.

The classes, measured on the stored library before they were written (105 texts with
footnotes): a number missing between the first and last note - 1; a note whose lines
are spread over pages that do not follow each other - 38 (two notes filed under one
number, or one note torn in two); a note printed more than a page away from its first
reference - 2; a note with no reference anywhere - 169, of which a note to the act's
own title is the explained case.
"""

from __future__ import annotations

import json
import re
from typing import Any, Mapping, Sequence

from ..diffing.model import Difference, SourceLine


def _finding(kind: str, page: int, source: str, said: str, line: SourceLine | None = None,
             unit_id: Any = None) -> Difference:
    return Difference(
        unit_id=unit_id, page=page, kind=kind, source_text=source, stored_text=said,
        line_x0=line.x0 if line else None, line_y0=line.y0 if line else None,
        line_x1=line.x1 if line else None, line_y1=line.y1 if line else None)


def footnote_findings(footnotes: Sequence[Mapping[str, Any]],
                      rows: Sequence[Mapping[str, Any]],
                      lines: Sequence[SourceLine],
                      title_refs: Sequence[int] = ()) -> list[Difference]:
    """One finding per defect of the act's footnotes."""
    if not footnotes:
        return []
    numbers = sorted(int(f["number"]) for f in footnotes)
    out: list[Difference] = []

    held = set(numbers)
    missing = [n for n in range(numbers[0], numbers[-1] + 1) if n not in held]
    for n in missing[:20]:
        out.append(_finding("footnote_gap", 0, f"{n})", f"brak przypisu nr {n} między {numbers[0]} a {numbers[-1]}"))

    pages_of: dict[int, list[SourceLine]] = {}
    for line in lines:
        if line.role == "footnote" and line.note_number is not None:
            pages_of.setdefault(line.note_number, []).append(line)
    for n, own in sorted(pages_of.items()):
        pages = sorted({ln.page for ln in own})
        if pages and pages[-1] - pages[0] > 1:
            out.append(_finding(
                "footnote_split", pages[0], own[0].text or "",
                f"wiersze przypisu {n}) stoją na stronach {pages[0]}–{pages[-1]}, które nie następują po sobie: "
                "to dwa przypisy pod jednym numerem albo jeden rozdarty", own[0]))

    first_ref: dict[int, int] = {}
    ref_unit: dict[int, Any] = {}
    for row in rows:
        raw = row["footnote_refs"] if "footnote_refs" in row.keys() else None
        if not raw:
            continue
        for n in json.loads(raw):
            page = row["page_from"] or 0
            if n not in first_ref or page < first_ref[n]:
                first_ref[n] = page
                # The provision the note is referred from (K7.6): the card then shows
                # it, its neighbours and the file, beside the note's own lines.
                ref_unit[n] = row["id"] if "id" in row.keys() else None
    title = {int(n) for n in title_refs}
    for n in numbers:
        if n in first_ref:
            printed = pages_of.get(n)
            if printed:
                page = min(ln.page for ln in printed)
                if not (first_ref[n] <= page <= first_ref[n] + 1):
                    out.append(_finding(
                        "footnote_far", page, printed[0].text or "",
                        f"odsyłacz do przypisu {n}) stoi na s. {first_ref[n]}, a przypis wydrukowano na s. {page}",
                        printed[0], ref_unit.get(n)))
        elif n in title:
            out.append(_finding("footnote_title", 0, f"{n})",
                                f"przypis {n}) dotyczy tytułu ustawy, który nie jest przepisem, więc nie ma odsyłacza w treści"))
        else:
            own = pages_of.get(n, [None])[0]
            out.append(_finding("footnote_no_ref", own.page if own else 0, (own.text if own else f"{n})") or "",
                                f"przypis {n}) nie ma odsyłacza w żadnym przepisie", own))
    return out


_FLAT = re.compile(r"[\W_]+")


def margin_note_findings(notes: Sequence[str], lines: Sequence[SourceLine]) -> list[Difference]:
    """Margin notes whose lines and stored text disagree, and lines no note took (K7.4)."""
    out: list[Difference] = []
    own: dict[int, list[SourceLine]] = {}
    for line in lines:
        if line.role != "margin":
            continue
        if line.note_number is None:
            if (line.text or "").strip():
                out.append(_finding("margin_unplaced", line.page, line.text or "",
                                    "wiersz kolumny not na marginesie, który nie trafił do żadnej noty", line))
            continue
        own.setdefault(line.note_number, []).append(line)
    for number, group in sorted(own.items()):
        if not 1 <= number <= len(notes):
            continue
        rebuilt = _FLAT.sub("", " ".join(ln.text or "" for ln in sorted(group, key=lambda l: l.ordinal))).lower()
        stored = _FLAT.sub("", notes[number - 1]).lower()
        if rebuilt != stored:
            out.append(_finding("margin_mismatch", group[0].page, " ".join(ln.text or "" for ln in group)[:120],
                                f"zapisana nota {number} nie jest taka sama jak jej wiersze: „{notes[number - 1][:80]}”", group[0]))
    return out


_REPEAT = re.compile(r"~(\d+)$")


def repeated_designations(rows: Sequence[Mapping[str, Any]],
                          lines: Sequence[SourceLine] = ()) -> list[Difference]:
    """Provisions that carry a designation another one already had (K14.3).

    The parser records every renaming it had to make to keep addresses unique
    (`art_1~2`).  Two sets of annexes - the ones in force and the ones taking
    effect later - are the known, harmless case and are explained; any other
    repeat is a finding, because it is either a header read twice or a provision
    filed under the wrong number.  The program's own `unique_paths` check stays as
    the guard that no two stored addresses are alike (Z5).
    """
    first_line: dict[Any, SourceLine] = {}
    for line in lines:
        if line.unit_id is not None and line.unit_id not in first_line:
            first_line[line.unit_id] = line
    out: list[Difference] = []
    for row in rows:
        path = row["path"] or ""
        if not _REPEAT.search(path):
            continue
        line = first_line.get(row["id"])
        kind = "repeated_annex" if row["unit_type"] == "annex" else "repeated_designation"
        said = (f"{row['citation']} powtarza oznaczenie wcześniejszego przepisu i dostało adres {path}"
                + ("; dwa komplety załączników (obowiązujące i przyszłe)" if kind == "repeated_annex" else ""))
        out.append(Difference(
            unit_id=row["id"], page=(row["page_from"] or 0), kind=kind,
            source_text=(line.text if line else row["citation"]) or "", stored_text=said,
            line_x0=line.x0 if line else None, line_y0=line.y0 if line else None,
            line_x1=line.x1 if line else None, line_y1=line.y1 if line else None))
    return out


#: A provision with at least this many swallowed markers is one defect, not that many.
ABSORBED_MIN = 3


def consolidate_swallowed(swallowed: Sequence[Difference], rows: Sequence[Mapping[str, Any]],
                          lines: Sequence[SourceLine]) -> list[Difference]:
    """One finding per provision that absorbed a run of foreign markers (K6.2, K13.3).

    A provision that swallowed 109 lines - the PIT's art. 25a, whose second wording
    was filed under the first - used to be 109 cards that all ask the same question:
    *are these markers separate provisions?*  They are now one finding with the
    sentence a person can act on and the two lists side by side: the markers as the
    file prints them, in order, and the provisions stored under this one.  Provisions
    with fewer swallowed lines keep their individual findings.
    """
    by_unit: dict[Any, list[Difference]] = {}
    for d in swallowed:
        if d.kind == "swallowed_marker":
            by_unit.setdefault(d.unit_id, []).append(d)
    by_id = {row["id"]: row for row in rows}
    children: dict[Any, int] = {}
    for row in rows:
        children[row["parent_id"]] = children.get(row["parent_id"], 0) + 1
    out: list[Difference] = []
    folded: set[int] = set()
    for unit_id, group in by_unit.items():
        if len(group) < ABSORBED_MIN or unit_id not in by_id:
            continue
        row = by_id[unit_id]
        markers = [(d.source_text or "").strip().split(" ")[0][:12] for d in group]
        pages = sorted({d.page for d in group if d.page})
        first = group[0]
        said = (f"W bazie {row['citation']} kończy się częścią wspólną z {len(group)} wierszy"
                + (f" (s. {pages[0]}–{pages[-1]})" if pages else "")
                + f". Stoją w nich oznaczenia {', '.join(markers[:8])}"
                + (" …" if len(markers) > 8 else "")
                + f"; takich przepisów pod {row['citation']} w bazie nie ma "
                  f"({children.get(unit_id, 0)} zapisanych przepisów podrzędnych).")
        out.append(Difference(
            unit_id=unit_id, page=first.page, kind="absorbed_markers",
            source_text=" | ".join(markers[:40]), stored_text=said,
            line_x0=first.line_x0, line_y0=first.line_y0, line_x1=first.line_x1, line_y1=first.line_y1))
        folded.update(id(d) for d in group)
    return out + [d for d in swallowed if id(d) not in folded]
