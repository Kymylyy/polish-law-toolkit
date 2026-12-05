"""`polish_law_toolkit regresja` - snapshot the parser's own output, or diff two snapshots.

Deliberately outside the import pipeline: it reads PDFs straight from
`data/cache`, never touches `acts.sqlite3`, and writes nothing but a JSON file
under `data/regresja/` (gitignored, like the cache itself - see CLAUDE.md).
`polish_law_toolkit.regression` carries the mechanism; this module is only argument
handling and the two shapes of "which acts".
"""

from __future__ import annotations

import argparse

from ...ids import ActIdError, parse_act_id
from ...regression import compare_snapshots, discover_texts, load_snapshot, save_snapshot, take_snapshot
from ...regression.facts import CACHE_ROOT
from ..output import _print, _print_regresja_report, _wrap


def cmd_regresja(args: argparse.Namespace) -> int:
    if not args.zapisz and not args.porownaj:
        _print("Podaj --zapisz ETYKIETA albo --porownaj STARA NOWA.")
        return 1

    if args.zapisz:
        if args.act:
            texts = []
            for reference in args.act:
                try:
                    eli = parse_act_id(reference).eli
                except ActIdError as exc:
                    _print(str(exc))
                    continue
                act_dir = CACHE_ROOT / eli
                if not act_dir.is_dir():
                    _print(f"{eli}: brak w {CACHE_ROOT}")
                    continue
                for eli_found, text_type, path in discover_texts(CACHE_ROOT, full=args.pelny):
                    if eli_found == eli:
                        texts.append((eli_found, text_type, path))
        else:
            texts = discover_texts(CACHE_ROOT, full=args.pelny)
        if not texts:
            _print("Nic do odczytania - sprawdź data/cache.")
            return 1
        _print(f"Odczyt {len(texts)} plików...")
        snapshot = take_snapshot(args.zapisz, texts)
        path = save_snapshot(snapshot)
        _print(f"Zapisano {len(snapshot.texts)} tekstów do {path}")

    if args.porownaj:
        stara, nowa = args.porownaj
        try:
            old = load_snapshot(stara)
            new = load_snapshot(nowa)
        except FileNotFoundError as exc:
            _print(_wrap(f"Nie znaleziono migawki: {exc}", "  "))
            return 1
        report = compare_snapshots(old, new)
        _print_regresja_report(report)
        return 0 if not report.only_in_old and not any(
            c.verdict == "dalej" for c in report.unit_changes) else 1

    return 0
