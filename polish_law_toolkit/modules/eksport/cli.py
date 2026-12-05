"""`eksport`: the tekst ujednolicony written out for a program or a language model.

Reads the database and writes files; nothing is sent anywhere and no job is
claimed, so it can run beside an import (it only reads, and an act mid-rewrite
is exported as the last committed read of it).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from polish_law_toolkit.cli.output import _print
from polish_law_toolkit.config import settings_from_args
from polish_law_toolkit.db import Database
from polish_law_toolkit.ids import parse_act_id
from polish_law_toolkit.modules.eksport import jobs, writer


def cmd_eksport_ai(args: argparse.Namespace) -> int:
    settings = settings_from_args(args.data_dir)
    formats = tuple(f.strip() for f in args.format.split(",") if f.strip())
    unknown = [f for f in formats if f not in writer.FORMATS]
    if unknown or not formats:
        _print(f"!! nieznany format: {', '.join(unknown) or '(pusty)'}; dostępne: {', '.join(writer.FORMATS)}")
        return 1
    out_dir = Path(args.do) if args.do else settings.exports_dir / "ai"
    with Database(settings.database_url) as db:
        if args.act:
            wanted = {parse_act_id(ref) for ref in args.act}
            rows = writer.exportable_acts(
                db, refs={(w.publisher, w.year, w.position) for w in wanted})
        else:
            rows = writer.exportable_acts(db, favorites_only=args.ulubione)
        if not rows:
            _print("Nie ma aktu z tekstem do wyeksportowania.")
            return 1
        manifest = writer.export_all(
            db, rows, out_dir, formats,
            progress=lambda i, n, name: _print(f"{i} z {n}: {name}"))
    _print(f"gotowe: {len(manifest['akty'])} aktów w {out_dir}")
    for line in manifest.get("nieudane", []):
        _print(f"   nieudane: {line}")
    return 1 if manifest.get("nieudane") and not manifest["akty"] else 0


def cmd_eksport_zamow(args: argparse.Namespace) -> int:
    """Compose the zipped archive here, as the page's order would (the same claim, the same file)."""
    from polish_law_toolkit.eli_client import EliClient

    settings = settings_from_args(args.data_dir)
    formats = "jsonl" if args.format == "jsonl" else "jsonl,md"
    with Database(settings.database_url) as db:
        claim = db.claim_run(
            "wszystkie teksty ujednolicone" if not args.ulubione else "ulubione teksty ujednolicone",
            None, None, kind="update", job=jobs.JOB, target=jobs.target_for(args.ulubione, formats))
        if not claim.started:
            _print(f"Przebieg już trwa: /importy/{claim.run_id}. Nie uruchamiam drugiego.")
            return 2
        db.mark_run_working_in_this_process(claim.run_id)
        try:
            jobs.ai_body(settings, claim.run_id, favorites_only=args.ulubione, formats=formats)(
                db, EliClient(settings))
        except Exception as exc:                       # noqa: BLE001 - must not leave the run "running"
            db.conn.rollback()
            db.finish_run(claim.run_id, "error", error=f"{type(exc).__name__}: {exc}")
            _print(f"!! {type(exc).__name__}: {exc}")
            return 1
        run = db.get_run(claim.run_id)
        stats = json.loads(run["stats_json"]) if run["stats_json"] else {}
    _print(f"przebieg {claim.run_id}: {run['status']}; plik {settings.exports_dir / str(stats.get('plik', '-'))}")
    return 0 if run["status"] == "ok" else 1


def cmd_eksport_stan(args: argparse.Namespace) -> int:
    settings = settings_from_args(args.data_dir)
    with Database(settings.database_url) as db:
        runs = db.runs_for_job(jobs.JOB)
    if not runs:
        _print("Nie zamówiono jeszcze żadnego archiwum.")
    for run in runs:
        stats = json.loads(run["stats_json"]) if run["stats_json"] else {}
        _print(f"{run['id']:>5}  {run['status']:<10} {(run['started_at'] or '')[:16]}  "
               f"{stats.get('aktów gotowych', '-')} aktów  {stats.get('plik', '')}")
    return 0


def register(sub) -> None:
    """Add this module's commands to the CLI (`Module.cli`)."""
    p = sub.add_parser(
        "eksport",
        help="Eksport tekstów ujednoliconych dla programów i sztucznej inteligencji",
        description=("Zapisuje teksty ujednolicone jako JSONL (jedna jednostka redakcyjna w linii), "
                     "Markdown i manifest. Katalog na akt, plus manifest.json i akty.jsonl."))
    kinds = p.add_subparsers(dest="eksport_command", required=True)
    q = kinds.add_parser("ai", help="Zapisz akty do katalogu (domyślnie eksporty/ai)")
    q.add_argument("act", nargs="*", help="Akty; wszystkie z tekstem ujednoliconym, gdy brak")
    q.add_argument("--ulubione", action="store_true", help="Tylko ulubione akty (gdy nie podano aktów)")
    q.add_argument("--do", metavar="KATALOG", help="Katalog docelowy")
    q.add_argument("--format", default=",".join(writer.FORMATS),
                   help="Lista po przecinku: jsonl, md (domyślnie oba)")
    q.set_defaults(func=cmd_eksport_ai)

    q = kinds.add_parser(
        "zamow", help="Złóż archiwum ZIP tak jak strona „Eksport dla AI” (kod 2: przebieg już trwa)")
    q.add_argument("--ulubione", action="store_true", help="Tylko ulubione akty")
    q.add_argument("--format", default="jsonl,md", choices=("jsonl,md", "jsonl"))
    q.set_defaults(func=cmd_eksport_zamow)

    q = kinds.add_parser("stan", help="Zamówione archiwa i ich stan")
    q.set_defaults(func=cmd_eksport_stan)
