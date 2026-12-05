"""`moduly`: the modules panel from a terminal.

The same function the panel's buttons call (`modules.actions`), so the
terminal and the page cannot disagree about when an action is allowed.
Where the panel is read only - a server not on loopback - this is how a
module is installed or switched off.  An action that changes the schema
takes a copy of the database first, as `kopia` would, unless told
`--bez-kopii` by somebody who has just made one.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from ...config import settings_from_args
from ...db import Database
from ... import modules
from ...modules import actions, state
from ..output import _print


def cmd_moduly(args: argparse.Namespace) -> int:
    settings = settings_from_args(args.data_dir)
    if not settings.database_url:
        _print("Brak adresu bazy: ustaw POLISH_LAW_TOOLKIT_DATABASE_URL (zob. .env.example).")
        return 2
    with Database(settings.database_url) as db:
        found = state.read(db)
        if args.dzialanie == "lista":
            for st in found.values():
                label = st.module.label if st.module else "(kodu modułu tu nie ma)"
                offered = ", ".join(actions.OFFERED.get(st.state, ())) or "—"
                _print(f"{st.name:10} {st.label:20} baza: {st.installed or '—':8} "
                       f"kod: {st.expected or '—':8} {label}  [działania: {offered}]")
            for name, why in modules.broken().items():
                _print(f"{name:10} {'uszkodzony':20} {why}")
            return 0
        if not args.nazwa:
            _print("Podaj nazwę modułu, np. python -m polish_law_toolkit moduly wlacz unified")
            return 2
        reason = actions.refusal(db, args.nazwa, args.dzialanie, confirm=args.potwierdz or "")
    if reason:
        _print(reason)
        return 1
    def take_backup() -> None:
        from .database import backups_dir, make_backup

        out = make_backup(settings.database_url, backups_dir(settings))
        _print(f"Kopia: {out}")

    wants_copy = args.dzialanie in actions.SCHEMA_ACTIONS and not args.bez_kopii
    try:
        outcome = actions.perform(settings.database_url, args.nazwa, args.dzialanie,
                                  backup=take_backup if wants_copy else None)
    except Exception as exc:          # noqa: BLE001 - said, and the exit code says it too
        _print(f"Nie udało się: {type(exc).__name__}: {exc}")
        return 1
    _print(outcome.note)
    return 0


def cmd_publikacja(args: argparse.Namespace) -> int:
    """The source tree without the named modules, for the public repository.

    Only the tree: committing it to the public repository is a separate step
    a person takes on purpose (docs/publikacja.md).
    """
    from ... import publication

    revision = None if args.drzewo_robocze else args.rewizja
    without = [name for chunk in args.bez for name in chunk.split(",") if name]
    try:
        # Before anything is written: a refusal here leaves nothing behind.
        if args.repo_publiczne and not args.mimo_obcych_zmian:
            publication.check_public_checkout(Path(args.repo_publiczne))
        written = publication.build(Path(args.katalog), without, revision=revision)
    except publication.PublicationError as exc:
        _print(str(exc))
        return 1
    source = "drzewa roboczego" if revision is None else f"rewizji {revision}"
    _print(f"{len(written)} plików z {source} w {args.katalog}, bez modułów: "
           f"{', '.join(sorted(without)) or 'żadnych'}.")
    # The line the publication commit must carry, so the next publication can
    # tell what was published from what was added in the public repository.
    _print("Dopisz do commitu publikacji: " + publication.trailer_line(revision))
    if not args.repo_publiczne:
        _print("Uwaga: bez --repo-publiczne nie sprawdzono, czy publiczne repozytorium "
               "nie ma zmian, których ta publikacja by nie zawierała.")
    return 0


def register(sub) -> None:
    p = sub.add_parser(
        "moduly",
        help="Stan modułów tej instalacji i działania na nich (jak panel /ustawienia/moduly)",
    )
    p.add_argument("dzialanie", choices=("lista", *actions.ACTIONS))
    p.add_argument("nazwa", nargs="?", help="Nazwa modułu, np. unified")
    p.add_argument("--potwierdz", metavar="NAZWA",
                   help="Dla usun-dane: nazwa modułu jeszcze raz, na potwierdzenie")
    p.add_argument("--bez-kopii", action="store_true",
                   help="Nie rób kopii bazy przed zmianą schematu (tylko gdy właśnie ją zrobiono)")
    p.set_defaults(func=cmd_moduly)

    p = sub.add_parser(
        "publikacja",
        help="Drzewo źródeł bez wybranych modułów, do repozytorium publicznego (docs/publikacja.md)",
    )
    p.add_argument("katalog", help="Pusty katalog, do którego trafi drzewo")
    p.add_argument("--bez", action="extend", nargs="+", default=[], metavar="MODUŁ",
                   help="Moduły do pominięcia: kilka nazw po jednej fladze (--bez a b), "
                        "po przecinku (--bez a,b) albo flaga powtórzona; katalog podaj przed nią")
    p.add_argument("--rewizja", default="HEAD",
                   help="Commit, z którego brać pliki (domyślnie HEAD)")
    p.add_argument("--drzewo-robocze", action="store_true",
                   help="Bierz pliki z drzewa roboczego zamiast z commitu (do próby przed commitem)")
    p.add_argument("--repo-publiczne", metavar="KATALOG",
                   help="Checkout repozytorium publicznego: odmawia, gdy ma commity po ostatniej "
                        "publikacji (znacznik Publikacja-z), bo publikacja zastępuje całe drzewo")
    p.add_argument("--mimo-obcych-zmian", action="store_true",
                   help="Publikuj mimo commitów w repozytorium publicznym, których tu nie ma "
                        "(po ich przejrzeniu)")
    p.set_defaults(func=cmd_publikacja)
