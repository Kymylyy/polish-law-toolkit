"""`pobieranie`: the bulk fetching from a terminal.

`start` takes the same claim the schedule takes (`jobs.claim`), so a terminal
batch and the server's cannot run over one another; when somebody holds it, the
command says whose run it is and exits 2.
"""

from __future__ import annotations

import argparse
import json

from polish_law_toolkit.cli.output import _print
from polish_law_toolkit.config import settings_from_args
from polish_law_toolkit.db import Database
from polish_law_toolkit.eli_client import EliClient
from polish_law_toolkit.modules.harvest import budget, catalog, control, jobs, schedule, seed

BUSY = 2


def cmd_status(args: argparse.Namespace) -> int:
    settings = settings_from_args(args.data_dir)
    now = control.utcnow()
    with Database(settings.database_url) as db:
        counts = db.queue_counts(control.iso(now))
        allowance = budget.allowance(db, settings, now)
        _print(f"stan: {schedule.why_not(db, settings, now) or 'gotowe do przebiegu'}")
        _print(f"budżet: godzina {allowance.left_hour}/{settings.harvest_budget_hour}, "
               f"doba {allowance.left_day}/{settings.harvest_budget_day}")
        _print(f"katalog: {db.catalog_size()} aktów; fale: {db.catalog_wave_counts() or '—'}")
        _print(f"kolejka: {counts['total']} (teraz do zrobienia {counts['due']}, "
               f"do pobrania {counts['due_fetch']}, odłożonych {counts['held']})")
        decided = seed.decided_at(db)
        _print("ulubione z pierwszego uruchomienia: "
               + (f"rozstrzygnięte {decided}" if decided else "czekają na decyzję"))
    return 0


def cmd_start(args: argparse.Namespace) -> int:
    settings = settings_from_args(args.data_dir)
    client = EliClient(settings)
    with Database(settings.database_url) as db:
        claim = jobs.claim(db)
        if not claim.started:
            _print(f"Przebieg już trwa: /importy/{claim.run_id}. Nie uruchamiam drugiego.")
            return BUSY
        db.mark_run_working_in_this_process(claim.run_id)
        try:
            stats = jobs.run(db, client, settings, claim.run_id,
                             force_window=args.poza_oknem, limit=args.porcja)
            failed = stats.pop("_failed", 0)
            db.finish_run(claim.run_id, "ok", stats=stats,
                          error=f"{failed} aktów nie udało się pobrać" if failed else None)
        except Exception as exc:                       # noqa: BLE001 - must not leave the run "running"
            db.conn.rollback()
            db.finish_run(claim.run_id, "error", error=f"{type(exc).__name__}: {exc}")
            _print(f"!! {type(exc).__name__}: {exc}")
            return 1
        for key, value in stats.items():
            if isinstance(value, list):
                for item in value:
                    _print(f"   {key}: {item}")
            elif value not in (0, "", None):
                _print(f"   {key}: {value}")
    return 0


def cmd_pauza(args: argparse.Namespace) -> int:
    return _pause(args, True)


def cmd_wznow(args: argparse.Namespace) -> int:
    return _pause(args, False)


def _pause(args: argparse.Namespace, paused: bool) -> int:
    settings = settings_from_args(args.data_dir)
    with Database(settings.database_url) as db:
        control.set_paused(db, paused)
        resumed = db.resume_queue() if not paused and getattr(args, "odlozone", False) else 0
        db.conn.commit()
    _print("Wstrzymano." if paused else f"Wznowiono. Odłożone wznowione: {resumed}.")
    return 0


def cmd_wykaz(args: argparse.Namespace) -> int:
    """Read the source's yearly lists into the catalog now, without fetching any act."""
    settings = settings_from_args(args.data_dir)
    client = EliClient(settings)
    client.background = True
    with Database(settings.database_url) as db:
        report = catalog.discover(db, client, settings, "ostatnie" if args.ostatnie else "pelny",
                                  on_progress=_print)
        _print(json.dumps(report.stats(), ensure_ascii=False, indent=2))
    return 0


def cmd_ulubione(args: argparse.Namespace) -> int:
    """Decide the one-time question: mark the acts held now as favorites, or not."""
    settings = settings_from_args(args.data_dir)
    with Database(settings.database_url) as db:
        available = catalog.providers()
        if seed.decided_at(db):
            _print(f"Rozstrzygnięte {seed.decided_at(db)}; nic do zrobienia.")
            return 0
        preview = seed.preview(db, available)
        _print("Posiadane akty: " + ", ".join(f"{k}: {v}" for k, v in preview.items()))
        if not args.tak and not args.nie:
            _print("Dodaj --tak, żeby je oznaczyć, albo --nie, żeby nie pytać więcej.")
            return 0
        if args.nie:
            seed.skip(db)
            _print("Nie oznaczono niczego.")
        else:
            marked = seed.apply(db, available)
            _print(f"Oznaczono: {marked}. Cofnięcie: ujednolicone ulubione usun --zrodlo seed")
    return 0


def register(sub) -> None:
    """Add this module's commands to the CLI (`Module.cli`)."""
    p = sub.add_parser(
        "pobieranie",
        help="Pobieranie masowe: katalog aktów, kolejka, budżet żądań, wstrzymywanie",
        description=("Kolejka pobiera teksty i sprawdza je u źródła przebiegami, w granicach "
                     "budżetu żądań (Ustawienia → Pobieranie masowe)."))
    commands = p.add_subparsers(dest="pobieranie_command", required=True)

    q = commands.add_parser("status", help="Stan kolejki, budżetu i katalogu")
    q.set_defaults(func=cmd_status)

    q = commands.add_parser("start", help="Wykonaj jeden przebieg (kod 2: kolejka już pracuje)")
    q.add_argument("--porcja", type=int, help="Ile aktów najwyżej (domyślnie z ustawień)")
    q.add_argument("--poza-oknem", action="store_true", help="Ignoruj okno godzin")
    q.set_defaults(func=cmd_start)

    q = commands.add_parser("pauza", help="Wstrzymaj pobieranie masowe (na każdym serwerze na tej bazie)")
    q.set_defaults(func=cmd_pauza)
    q = commands.add_parser("wznow", help="Wznów pobieranie masowe")
    q.add_argument("--odlozone", action="store_true", help="Wznów też akty odłożone po błędach")
    q.set_defaults(func=cmd_wznow)

    q = commands.add_parser("wykaz", help="Przeczytaj wykazy roczników źródła do katalogu")
    q.add_argument("--ostatnie", action="store_true", help="Tylko najnowsze lata")
    q.set_defaults(func=cmd_wykaz)

    q = commands.add_parser(
        "ulubione-start", help="Pierwsze uruchomienie: oznacz posiadane akty jako ulubione albo nie")
    q.add_argument("--tak", action="store_true")
    q.add_argument("--nie", action="store_true")
    q.set_defaults(func=cmd_ulubione)
