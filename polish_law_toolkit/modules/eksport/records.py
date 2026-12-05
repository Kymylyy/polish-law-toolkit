"""One act's tekst ujednolicony as flat records, a provision to a record.

The tree the database keeps (`units`, rows joined by `parent_id`) is what the
reading pages walk; a program that wants the text - an embedding job, a model
asked about a single article - wants the opposite: every provision on its own,
with enough around it to be understood alone.  So a record carries its own
words, its full citation ("art. 4¹ ust. 2 pkt 3") and the identifier of its
parent, and nothing is nested.

The change of wording is carried the way `plain.html` of the single-act export
carries it, because that file has to survive an editor that keeps only a few
marks: the words stay in the brackets the act prints them in (`[stare]`,
`<nowe>`), so the text reads the same with every other signal stripped, and a
provision with a pending change gets one line saying what changes and from when,
taken from the margin note.  On top of that, a record states the bracket it
belongs to as a field of its own, which a program would otherwise have to guess
from the text.

Keys are Polish and ASCII: they are what a Polish reader of the file meets, and
they survive any tool that stumbles on diacritics.  `SCHEMA_VERSION` changes
whenever a key is renamed or changes meaning; adding a key does not change it.
"""

from __future__ import annotations

from typing import Any, Iterator

from polish_law_toolkit.margin import change_line, inline_spans, notes_by_citation
from polish_law_toolkit.web.rendering import nest, unit_marker

SCHEMA_VERSION = 1

#: What the `brzmienie` field says, from the bracket column of `units`.
WORDING = {"": "obowiazujace", "traci_moc": "traci_moc", "wejdzie_w_zycie": "wejdzie_w_zycie"}


def _walk(roots) -> Iterator[Any]:
    """The tree in reading order, which is the order of `seq`."""
    stack = list(reversed(roots))
    while stack:
        node = stack.pop()
        yield node
        stack.extend(reversed(node.children))


def record_id(eli: str, path: str | None, bracket: str, seq: int) -> str:
    """The identifier of one provision: `DU/1992/86#art_4-1/ust_2`.

    A provision printed twice - once in the wording that stops applying and once
    in the one that starts to - is two sibling rows with one path, so the wording
    is part of the identifier for all but the plain one.  A unit with no path
    (the parser could not name it) is addressed by its position.
    """
    base = f"{eli}#{path}" if path else f"{eli}#u{seq}"
    return f"{base}@{bracket}" if bracket else base


def unit_records(eli: str, units, notes=()) -> list[dict]:
    """Every provision of a stored text as a record, in reading order."""
    roots = nest(units)
    flat = list(_walk(roots))
    by_citation = notes_by_citation(flat, notes)
    ids: dict[int, str] = {}
    used: set[str] = set()
    shown: set[str] = set()
    covered: set[int] = set()
    out = []
    for node in flat:
        bracket = node["bracket"] or ""
        ident = record_id(eli, node["path"], bracket, node["seq"])
        if ident in used:
            ident = f"{ident}~{node['seq']}"
        used.add(ident)
        ids[node["id"]] = ident
        fields = [node["intro_text"], node["text"], node["outro_text"]]
        citation = node["citation"]
        # Words in brackets inside a provision are a change only where a note says
        # so: "< 5% & >" in a sum is not one (the same rule as `plain.html`).
        words = citation in by_citation and any(inline_spans(value) for value in fields)
        changes = bool(bracket) or words
        line = None
        under_bracket = bool(bracket) and node["parent_id"] in covered
        if changes and not under_bracket and citation not in shown:
            shown.add(citation)
            said = by_citation.get(citation)
            line = change_line(said) if said else "Zmiana: nota nieodczytana"
        if bracket:
            covered.add(node["id"])
        refs = node["footnote_refs"]
        out.append({
            "id": ident,
            "rodzic": ids.get(node["parent_id"]),
            "typ": node["unit_type"],
            "numer": node["number"],
            "etykieta": unit_marker(node) or None,
            "cytat": citation,
            "naglowek": node["heading"],
            "wprowadzenie": node["intro_text"],
            "tresc": node["text"],
            "czesc_wspolna": node["outro_text"],
            "tekst": " ".join(value for value in fields if value),
            "status": node["status"],
            "brzmienie": WORDING.get(bracket, bracket),
            "zmiana": line,
            "zmienione_slowa": words,
            "poziom": node["depth"],
            "kolejnosc": node["seq"],
            "strony": ([node["page_from"], node["page_to"]]
                       if node["page_from"] is not None else None),
            "przypisy": _numbers(refs),
        })
    return out


def _numbers(raw: str | None) -> list[int]:
    import json

    try:
        return [int(n) for n in json.loads(raw)] if raw else []
    except (ValueError, TypeError):
        return []
