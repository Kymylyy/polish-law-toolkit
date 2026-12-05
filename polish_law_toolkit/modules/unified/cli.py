"""`ujednolicone`: what the source serves as each act's tekst ujednolicony.

`sprawdz` and `odczytaj` take the same claim the schedule takes
(`unified.jobs.claim`), so a terminal sweep and the server's cannot run over
one another; when somebody already holds it, the command says whose run it is
and exits 2 instead of starting a second.
"""

from __future__ import annotations

import argparse
import json
from datetime import date

from polish_law_toolkit.config import settings_from_args
from polish_law_toolkit.db import Database
from polish_law_toolkit.eli_client import EliClient
from polish_law_toolkit import modules
from polish_law_toolkit.graph import import_act
from polish_law_toolkit.ids import parse_act_id
from polish_law_toolkit.modules.unified import jobs
from polish_law_toolkit.modules.unified.schedule import schedule_state
from polish_law_toolkit.cli.output import _print

BUSY = 2


def _run(args: argparse.Namespace, *, reading: bool) -> int:
    settings = settings_from_args(args.data_dir)
    client = EliClient(settings)
    with Database(settings.database_url) as db:
        try:
            claim = jobs.claim(db, args.act, reading=reading)
        except Exception as exc:                       # noqa: BLE001 - an address nobody can read
            _print(f"!! {exc}")
            return 1
        if not claim.started:
            _print(f"Przebieg już trwa: /importy/{claim.run_id}. Nie uruchamiam drugiego.")
            return BUSY
        db.mark_run_working_in_this_process(claim.run_id)
        body = (jobs.read_body(settings, claim.run_id, args.act) if reading else
                jobs.check_body(settings, claim.run_id, args.act,
                                read_new=not getattr(args, "bez_odczytu", False)))
        try:
            body(db, client)
        except Exception as exc:                       # noqa: BLE001 - must not leave the run "running"
            db.conn.rollback()
            db.finish_run(claim.run_id, "error", error=f"{type(exc).__name__}: {exc}")
            _print(f"!! {type(exc).__name__}: {exc}")
            return 1
        run = db.conn.execute("SELECT status, error, stats_json FROM import_runs WHERE id = %s",
                              (claim.run_id,)).fetchone()
        _print(f"przebieg {claim.run_id}: {run['status']}")
        if run["stats_json"]:
            for key, value in json.loads(run["stats_json"]).items():
                if isinstance(value, list):
                    for item in value:
                        _print(f"   {key}: {item}")
                elif value:
                    _print(f"   {key}: {value}")
        return 1 if run["status"] == "error" else 0


def cmd_ujednolicone_sprawdz(args: argparse.Namespace) -> int:
    """Check at the source, archive what is new, and read it."""
    return _run(args, reading=False)


def cmd_ujednolicone_odczytaj(args: argparse.Namespace) -> int:
    """Read the publications that were archived and are still waiting."""
    return _run(args, reading=True)


def cmd_ujednolicone_stan(args: argparse.Namespace) -> int:
    """The last look at each act, and whether the schedule is keeping up."""
    settings = settings_from_args(args.data_dir)
    with Database(settings.database_url) as db:
        state = schedule_state(db, settings)
        if state.hours:
            _print(f"harmonogram: co {state.hours:g} h; ostatni przebieg: "
                   f"{state.last_finished_at or 'jeszcze nie było'}"
                   + (f"; ZALEGA o {state.overdue_hours:.1f} h" if state.overdue else ""))
        else:
            _print("harmonogram: wyłączony")
        acts = ([db.get_act(parse_act_id(r).eli) for r in args.act]
                if args.act else [db.get_act(r["eli"]) for r in db.list_acts()])
        waiting = {r["act_id"] for r in db.pending_unified_reads()}
        for act in acts:
            if act is None:
                continue
            last = db.last_unified_check(act["id"])
            versions = len(db.unified_publications(act["id"]))
            _print(f"{act['eli']:<14} wersji {versions:<3}"
                   f"{(last['checked_at'] + ' ' + last['outcome']) if last else 'nie sprawdzano':<34}"
                   + ("  CZEKA NA ODCZYT" if act["id"] in waiting else "")
                   + (f"  {last['error']}" if last and last["error"] else ""))
    return 0


def cmd_ujednolicone_ulubione(args: argparse.Namespace) -> int:
    """Mark, unmark and list the favorite acts."""
    settings = settings_from_args(args.data_dir)
    with Database(settings.database_url) as db:
        if args.ulubione_command == "lista":
            rows = db.unified_favorites()
            if not rows:
                _print("Brak ulubionych.")
            for row in rows:
                _print(f"{row['eli']:<16} {row['source']:<7} od {row['added_at'][:10]}")
            return 0
        if args.ulubione_command == "usun" and args.zrodlo:
            with db.conn:
                removed = db.remove_unified_favorites_from(args.zrodlo)
            _print(f"Odznaczono {removed} (źródło: {args.zrodlo}).")
            return 0
        if not args.act:
            _print("!! Podaj akty albo --zrodlo.")
            return 1
        failed = 0
        for reference in args.act:
            try:
                eli = parse_act_id(reference).eli
            except Exception as exc:                   # noqa: BLE001 - an address nobody can read
                _print(f"!! {reference}: {exc}")
                failed = 1
                continue
            with db.conn:
                if args.ulubione_command == "dodaj":
                    changed = db.add_unified_favorite(eli)
                else:
                    changed = db.remove_unified_favorite(eli)
            _print(f"{eli}: {'zmieniono' if changed else 'bez zmian'}")
        return failed


def cmd_ujednolicone_historia(args: argparse.Namespace) -> int:
    """Every PDF the source has served for this act, and when it was seen."""
    settings = settings_from_args(args.data_dir)
    with Database(settings.database_url) as db:
        act = db.get_act(parse_act_id(args.act).eli)
        if act is None:
            _print(f"Nie ma w bazie aktu {args.act}.")
            return 1
        publications = db.unified_publications(act["id"])
        if not publications:
            _print("Brak zarejestrowanych publikacji (nic jeszcze nie sprawdzano).")
            return 0
        periods: dict[int, list] = {}
        for period in db.unified_sightings(act["id"]):
            periods.setdefault(int(period["publication_id"]), []).append(period)
        for pub in publications:
            note = " (data odczytu, nie publikacji)" if pub["seen_estimated"] else ""
            read = "odczytana" if pub["text_id"] else "czeka na odczyt"
            _print(f"wersja {pub['ordinal']}  {pub['sha256'][:12]}  "
                   f"{pub['byte_size'] or '?'} B  {read}{note}")
            for period in periods.get(int(pub["id"]), []):
                _print(f"    widziana {period['from_at']} → {period['to_at']} "
                       f"({period['checks']} sprawdzeń)")
            if pub["read_error"]:
                _print(f"    błąd odczytu: {pub['read_error']}")
    return 0


def cmd_ujednolicone_szukaj(args: argparse.Namespace) -> int:
    """Find an act with a tekst ujednolicony by its name; `--dodaj N` imports the Nth hit."""
    from polish_law_toolkit.cli.commands.imports import cmd_import
    from polish_law_toolkit.eli_client import EliError
    from polish_law_toolkit.modules.unified.find import search_unified

    settings = settings_from_args(args.data_dir)
    query = " ".join(args.fraza)
    try:
        hits = search_unified(EliClient(settings), query, limit=args.limit)
    except EliError as exc:
        _print(f"!! Nie udało się zapytać źródła: {exc}")
        return 1
    if not hits:
        _print("Nic nie znaleziono. Wpisz fragment tytułu, np. „konstytucja”, "
               "„kodeks cywilny”, „podatku dochodowym od osób prawnych”.")
        return 1
    with Database(settings.database_url) as db:
        held = {hit.eli: db.get_act(hit.eli) is not None for hit in hits}
    for number, hit in enumerate(hits, 1):
        _print(f"{number:>2}. {hit.address:<26} {hit.status:<28}"
               + ("  [już w bazie]" if held[hit.eli] else ""))
        _print(f"    {hit.title}")
    if args.dodaj is None:
        _print("\nDodaj wybrany akt: python -m polish_law_toolkit ujednolicone szukaj "
               f"\"{query}\" --dodaj NUMER")
        return 0
    if not 1 <= args.dodaj <= len(hits):
        _print(f"!! --dodaj {args.dodaj}: na liście jest {len(hits)} pozycji.")
        return 1
    chosen = hits[args.dodaj - 1]
    _print(f"\n=== {chosen.address}")
    return cmd_import(argparse.Namespace(
        act=[chosen.eli], text_type="U", tylko_tekst=True, max_pages=None,
        verbose=False, refresh=False, bez_ocr=False, data_dir=args.data_dir))


def register(sub) -> None:
    """Add this module's commands to the CLI (`Module.cli`)."""
    p = sub.add_parser(
        "ujednolicone",
        help="Teksty ujednolicone u źródła: sprawdzanie, archiwum publikacji, odczyt",
        description=(
            "Rejestr publikacji tekstu ujednoliconego. Źródło nie podaje ETag ani daty "
            "zmiany pliku, więc zmianę widać tylko po pobraniu PDF-u i porównaniu sumy; "
            "serwer robi to sam co POLISH_LAW_TOOLKIT_SPRAWDZAJ_U_CO_GODZIN godzin (domyślnie 12)."),
    )
    unified = p.add_subparsers(dest="ujednolicone_command", required=True)

    q = unified.add_parser(
        "sprawdz",
        help="Sprawdź u źródła, zarchiwizuj nowe PDF-y i odczytaj je (kod 2: przebieg już trwa)")
    q.add_argument("act", nargs="*", help="Akty; wszystkie zaimportowane, gdy brak")
    q.add_argument("--bez-odczytu", action="store_true",
                   help="Tylko sprawdź i zarchiwizuj; odczyt zostaje na później")
    q.set_defaults(func=cmd_ujednolicone_sprawdz)

    q = unified.add_parser(
        "odczytaj", help="Odczytaj zarchiwizowane publikacje, które czekają")
    q.add_argument("act", nargs="*", help="Akty; wszystkie, gdy brak")
    q.set_defaults(func=cmd_ujednolicone_odczytaj)

    q = unified.add_parser(
        "stan", help="Ostatnie sprawdzenie każdego aktu i zaległość harmonogramu")
    q.add_argument("act", nargs="*", help="Akty; wszystkie, gdy brak")
    q.set_defaults(func=cmd_ujednolicone_stan)

    q = unified.add_parser(
        "ulubione",
        help="Ulubione akty: sprawdzane częściej i przed resztą, na górze listy",
        description=(
            "Ulubiony akt można oznaczyć, zanim jego tekst został pobrany. "
            "'usun --zrodlo seed' cofa hurtowe oznaczenie z pierwszego masowego pobierania."))
    favorites = q.add_subparsers(dest="ulubione_command", required=True)
    for name, text in (("dodaj", "Oznacz akty jako ulubione"),
                       ("usun", "Zdejmij oznaczenie (akty albo --zrodlo)"),
                       ("lista", "Pokaż ulubione")):
        sub = favorites.add_parser(name, help=text)
        if name != "lista":
            sub.add_argument("act", nargs="*", help='np. "Dz.U. 1997 nr 78 poz. 483" albo DU/1997/483')
        if name == "usun":
            sub.add_argument("--zrodlo", choices=("reczne", "seed"),
                             help="Zdejmij wszystkie oznaczenia danego źródła")
        sub.set_defaults(func=cmd_ujednolicone_ulubione)

    q = unified.add_parser(
        "historia", help="Wersje PDF-u tekstu ujednoliconego i okresy, w których je widziano")
    q.add_argument("act", help='np. "Dz.U. 1997 nr 78 poz. 483" albo DU/1997/483')
    q.set_defaults(func=cmd_ujednolicone_historia)

    q = unified.add_parser(
        "szukaj",
        help="Znajdź akt z tekstem ujednoliconym po nazwie (--dodaj N dodaje N-ty wynik)")
    q.add_argument("fraza", nargs="+",
                   help='fragment tytułu, np. konstytucja, "od osób prawnych", kpc')
    q.add_argument("--dodaj", type=int, metavar="N",
                   help="Pobierz sam tekst ujednolicony N-tego wyniku")
    q.add_argument("--limit", type=int, default=10, help="Ile wyników pokazać (domyślnie 10)")
    q.set_defaults(func=cmd_ujednolicone_szukaj)
