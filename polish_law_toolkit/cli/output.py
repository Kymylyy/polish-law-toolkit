"""Putting an answer on a terminal, at the width a terminal has.

Every command ends by printing something, and most of them print one of the
same few shapes: a report of what an import did, how far a reading agrees with
another, or a branch of an act as a tree.
"""

from __future__ import annotations

import textwrap

from .. import modules


def _print(*args: object) -> None:
    print(*args, flush=True)


def _wrap(text: str, indent: str = "    ", width: int = 96) -> str:
    return textwrap.fill(text, width=width, initial_indent=indent, subsequent_indent=indent)


def _print_report(report) -> None:
    """Print the verification report - passing checks included.

    Silence on success is what made the existing checks invisible; a report that
    only ever appears when something breaks cannot tell you an act was checked.
    """
    _print(f"  kontrola   : {'zaliczona' if report.passed else 'UWAGI'}")
    for check in report.checks:
        _print(f"    {'ok' if check.passed else '!!'} {check.label:24s} {check.detail}")


def _print_regresja_report(report) -> None:
    """A regression comparison, grouped by kind of change - not one line per text.

    The same discipline as `_print_audit_report`: a text present only on one
    side, one republished under our feet, and a unit whose wording changed
    are three different facts, told apart rather than summed into "N
    differences".
    """
    figures = report.figures()
    _print("")
    for label, key in (
        ("tylko w starej migawce ", "tylko_w_starej"),
        ("tylko w nowej migawce  ", "tylko_w_nowej"),
        ("plik opublikowany ponownie", "opublikowane_ponownie"),
        ("jednostki zmienione    ", "jednostki_zmienione"),
        ("jednostki dodane       ", "jednostki_dodane"),
        ("jednostki usunięte     ", "jednostki_usuniete"),
        ("  bliżej PDFium        ", "bliżej_pdfium"),
        ("  dalej od PDFium      ", "dalej_od_pdfium"),
        ("  poza fragmentem      ", "poza_fragmentem"),
        ("wiersze dodane         ", "wiersze_dodane"),
        ("wiersze usunięte       ", "wiersze_usuniete"),
    ):
        _print(f"  {label}: {figures[key]}")
    by_type = report.by_unit_type()
    if by_type:
        _print("  wg typu jednostki:")
        for (unit_type, kind), count in sorted(by_type.items(), key=lambda kv: -kv[1]):
            _print(f"    {unit_type:12s} {kind:8s} {count}")
    worse = [c for c in report.unit_changes if c.verdict == "dalej"]
    if worse:
        _print("  do przejrzenia w pierwszej kolejności (dalej od PDFium):")
        for change in worse[:10]:
            _print(f"    {change.key} {change.citation}")
    if report.republished:
        _print(_wrap(
            "Uwaga: część plików w migawkach różni się sumą sha256 - Kancelaria "
            "opublikowała je ponownie między jednym przebiegiem a drugim, więc "
            "różnice dla tych tekstów mogą pochodzić ze źródła, nie z kodu.",
            "  "))


def _source_act(text, fallback):
    """Which act's cache a version's PDF lives under (`modules.source_act`)."""
    return modules.source_act(text, fallback)


def _print_tree(rows: list) -> None:
    """Print units in reading order.

    Depth-first rather than straight down the flat row list, because a unit's
    *część wspólna* closes its enumeration and so has to follow the children,
    not precede them.
    """
    present = {row["id"] for row in rows}
    by_parent: dict[int | None, list] = {}
    for row in rows:
        parent = row["parent_id"] if row["parent_id"] in present else None
        by_parent.setdefault(parent, []).append(row)

    def show(row) -> None:
        indent = "  " * row["depth"]
        head = row["label"] or row["unit_type"]
        if row["heading"]:
            head += f" — {row['heading']}"
        _print(f"{indent}{head}")
        for field in ("intro_text", "text"):
            if row[field]:
                _print(_wrap(row[field], indent + "    "))
        for child in by_parent.get(row["id"], []):
            show(child)
        if row["outro_text"]:
            _print(_wrap(row["outro_text"], indent + "    "))

    for root in by_parent.get(None, []):
        show(root)
